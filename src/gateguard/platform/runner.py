"""Local, single-workflow broker. Only the service owns the child and its stdin."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import struct
import subprocess
import sys
import time
import uuid

from .power_policy import candidate as power_candidate, resolve
from ..live import atomic_json, read_live


ACTIONS = {"approve", "reject", "publish", "recover", "sample", "attack_config", "stop"}
FINAL = {"completed", "failed", "stopped", "interrupted"}


def review_kind(username):
    # Reserved label for end-to-end checks. This grants no role or authorization.
    return "integration_test" if username.casefold() == "gg-acceptance" else "human"


def _send(sock, value):
    sock.sendall(json.dumps(value, ensure_ascii=False, allow_nan=False).encode() + b"\n")


def _receive(sock, limit):
    with sock.makefile("rb") as stream:
        line = stream.readline(limit + 1)
    if len(line) > limit or not line.endswith(b"\n"):
        raise ValueError("Invalid runner frame")
    value = json.loads(line.decode())
    if not isinstance(value, dict):
        raise ValueError("Expected runner object")
    return value


class RunnerClient:
    def __init__(self, socket_path):
        self.socket_path = str(socket_path)

    def _call(self, **request):
        if not hasattr(socket, "AF_UNIX"):
            raise OSError("本机不支持 Unix 域套接字，请在 Ubuntu 实验机上运行")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(self.socket_path)
            _send(sock, request)
            response = _receive(sock, 4 * 1024 * 1024)
        if "rejected" in response:
            raise ValueError(response["rejected"])
        return response

    def drill(self, kind=None):
        return self._call(op="drill", kind=kind)

    def start(self, run_id):
        return self._call(op="start", run_id=run_id)

    def start_task(self, run_id, dataset, task, standard):
        return self._call(op="start_task", run_id=run_id, dataset=dataset, task=task, standard=standard)

    def prepare_task(self, run_id, dataset, task, standard):
        return self._call(op="prepare_task", run_id=run_id, dataset=dataset, task=task, standard=standard)

    def execute_task(self, run_id, dataset, task, standard, rules, candidate_sha256, reviewer):
        return self._call(op="execute_task", run_id=run_id, dataset=dataset, task=task, standard=standard,
                          rules=rules, candidate_sha256=candidate_sha256, reviewer=reviewer)

    def start_public(self, run_id):
        return self._call(op="start_public", run_id=run_id)

    def start_power(self, run_id):
        return self._call(op="start_power", run_id=run_id)

    def status(self, run_id):
        return self._call(op="status", run_id=run_id)

    def command(self, run_id, action, reviewer="", candidate_sha256="", rules=None):
        return self._call(op="command", run_id=run_id, action=action,
                          reviewer=reviewer, candidate_sha256=candidate_sha256, **({"rules":rules} if rules is not None else {}))


def _snapshot(live, phase):
    workflow = live.get("workflow") or {}
    runtime = dict(live.get("runtime", {}))
    runtime.setdefault("state", phase)
    runtime.setdefault("mode", live.get("metadata", {}).get("mode", "unknown"))
    runtime.setdefault("fresh", False)
    finished = phase in FINAL
    limit = 96 if "basis" in workflow or workflow.get("demand") else 60
    if finished:
        runtime.update(state=phase, active=False, fresh=False)
    allowed = workflow.get("allowed_actions", ["stop"])
    return {
        **workflow, "phase": phase, "finished": finished,
        "allowed_actions": [] if finished else [a for a in allowed if a in ACTIONS],
        "session_id": workflow.get("session_id"), "candidate": workflow.get("candidate"),
        "receipts": workflow.get("receipts", [])[-20:], "review": workflow.get("review"),
        "runtime": runtime, "gateway_health": live.get("gateway_health"),
        "events": live.get("events", [])[-150:], "telemetry": live.get("telemetry", [])[-limit:],
        "counts": {"events": runtime.get("event_count", 0), "operations": runtime.get("operation_count", 0),
                   "blocked": runtime.get("blocked_count", 0), "samples": runtime.get("sample_count", 0),
                   "audit_lost": runtime.get("audit_lost", 0)},
    }


class Runner:
    """All calls are serialized by the socket accept loop."""

    def __init__(self, state, uid, gid):
        if uid <= 0 or gid <= 0:
            raise ValueError("Collector must have a non-root UID and GID")
        self.state, self.uid, self.gid = Path(state), uid, gid
        self.active = self.child = self.pending = self.stopping = None

        self.resident = None
        self.uses_guard = False
        self.guard_fault = None
        self.retry_at = self.failures = 0
        self.ready_at = None
        self.drill_proc = None
        self.lease = None

    def recover_power(self):
        """Run under runner.lock before accepting requests, after systemd stopped the old unit."""
        from .resident import Protection
        lease = Protection.pending(self.state)
        if not lease:
            return
        lease.drain()
        directory = self.state / lease.run_id
        path = directory / "result.json"
        if not path.exists() or json.loads(path.read_bytes()).get("phase") == "prepared":
            try:
                folder = "execution" if (directory/"execution").exists() else "experiment"
                live = read_live(directory / folder / "live.json")
            except (FileNotFoundError, ValueError):
                live = {}
            result = _snapshot(live, "interrupted")
            reason = "Runner 异常中断，旧业务已清理，审计可能不完整。请新建实验并重新审批、发布。"
            result.update(guard_failure=True, runner_interrupted=True, error=reason)
            result["runtime"].update(mode="idle", message=reason, audit_lost=None)
            result["counts"]["audit_lost"] = None
            atomic_json(path, result)
        lease.finish()
        print(f"power_recovered run={lease.run_id}", file=sys.stderr, flush=True)

    def _observe(self):
        if not self.resident or self.resident.poll() is None:
            return
        if self.uses_guard and self.guard_fault is None:
            self.guard_fault = self.resident.pid
            print(f"guard_exit pid={self.guard_fault} run={self.active}", file=sys.stderr, flush=True)
        # The workflow closes workers before exiting. Keep both LSM links until then.
        if not self.uses_guard:
            print(f"guard_exit pid={self.resident.pid} idle", file=sys.stderr, flush=True)
            if self.ready_at is not None and time.monotonic() - self.ready_at < 5:
                self._backoff()
            self.release()

    def _backoff(self):
        self.failures = min(self.failures + 1, 5)
        delay = min(2 ** self.failures, 30)
        self.retry_at = time.monotonic() + delay
        print(f"guard_retry delay={delay}s", file=sys.stderr, flush=True)

    def warm(self):
        from .resident import Resident
        self._observe()
        if self.guard_fault is not None or time.monotonic() < self.retry_at:
            raise RuntimeError("Guard 正在恢复，请稍后重试")
        if not self.resident:
            try:
                self.resident = Resident()
            except (OSError, RuntimeError):
                self._backoff()
                raise
            self.ready_at = time.monotonic()
            print(f"guard_ready pid={self.resident.pid}", file=sys.stderr, flush=True)
        return self.resident

    def maintain(self):
        self.reap()
        if self.drill_proc:
            self.drill_proc.poll()
        if self.resident:
            if self.ready_at is not None and time.monotonic() - self.ready_at >= 5:
                self.failures = 0
        elif time.monotonic() >= self.retry_at:
            try:
                self.warm()
            except (OSError, RuntimeError) as exc:
                print(f"guard_unavailable: {exc}", file=sys.stderr, flush=True)

    def release(self):
        if self.resident:
            self.resident.close()
            self.resident = None

    def _launch(self, output):
        # Lab.prepare() itself must create --out. Publisher atomically replaces
        # live.json, so do not request a second copy on a blocking stdout pipe.
        return subprocess.Popen(
            [sys.executable, "-m", "gateguard", "workflow", "run", "--out", str(output),
             "--uid", str(self.uid), "--gid", str(self.gid), "--approve-lab", "platform-runner"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, umask=0o022,
        )

    def _start(self, run_id, power=False, spec=None, job=None):
        if self.active or (self.drill_proc and self.drill_proc.poll() is None):
            raise ValueError("已有实验或演示正在运行")
        directory = self.state / run_id
        if power:
            channel = self.warm()
        if not job or job["kind"] != "execute":
            try:
                directory.mkdir(mode=0o710)
            except FileExistsError:
                raise ValueError("实验编号已使用") from None
        elif not directory.is_dir() or directory.is_symlink():
            raise ValueError("试跑目录不存在")
        self.output_name = "execution" if job and job["kind"] == "execute" else "experiment"
        self.job = job
        # The worker drops privileges before accessing the mounted sandbox.
        # Its group needs directory traversal, never write access to the parent.
        if sys.platform == "linux":
            os.chown(directory, -1, self.gid)
            directory.chmod(0o710)
        if power:
            script = Path(__file__).resolve().parents[3] / "deploy/platform/power_acceptance.py"
            fds = (channel.write_fd, channel.read_fd)
            from .resident import Protection
            self.lease = Protection.begin(self.state, run_id, channel.links)
            try:
                self.child = subprocess.Popen(
                    [sys.executable, str(script), "--public" if power == "public" else "--platform",
                     str(directory / self.output_name), str(channel.pid), *map(str, fds)],
                    env=dict(os.environ, GG_POWER_TOKEN=self.lease.token, GG_TASK=json.dumps(spec, ensure_ascii=False), GG_JOB=json.dumps(job, ensure_ascii=False)),
                    pass_fds=fds, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, umask=0o022)
            except OSError:
                self.lease.finish()
                self.lease = None
                raise
        else:
            self.child = self._launch(directory / "experiment")
        self.task_spec = spec
        self.uses_guard = bool(power)
        self.active = run_id
        return _snapshot({}, "starting")

    def _live(self):
        path = self.state / self.active / getattr(self, "output_name", "experiment") / "live.json"
        return read_live(path) if path.is_file() else {}

    def reap(self):
        self._observe()
        if self.child is None or (code := self.child.poll()) is None:
            return
        self.child.stdin.close()
        self._observe()
        if self.uses_guard and (code or self.guard_fault is not None):
            # A failed client may leave unread replies or a partially staged bank.
            self.release()
        directory = self.state / self.active
        try:
            live = self._live()
            phase = live.get("runtime", {}).get("state")
            if self.guard_fault is not None or code or phase not in {"completed", "stopped", "prepared"}:
                phase = "failed"
            result = _snapshot(live, phase)
            if phase == "prepared":
                if not getattr(self, "job", None) or self.job["kind"] != "prepare":
                    raise ValueError("unexpected prepared result")
                atomic_json(directory / "prepared.json", dict(spec=self.task_spec, result=result))
                result.update(finished=True, allowed_actions=[])
            if phase == "failed":
                failure = directory / "experiment/run/failure.json"
                result["error"] = result["runtime"].get("message") if code == 0 else f"实验进程退出（{code}），请检查运行服务日志"
                if failure.is_file():
                    result["error"] = json.loads(failure.read_text(encoding="utf-8"))["message"][:500]
            if self.guard_fault is not None:
                result.update(guard_failure=True, guard_pid=self.guard_fault,
                              error="常驻 Guard 异常退出，本次实验已停止，审计可能不完整。请新建实验并重新审批、发布。")
                result["runtime"].update(message=result["error"], mode="idle", audit_lost=None)
                result["counts"]["audit_lost"] = None
            atomic_json(directory / "result.json", result)
            if self.lease:
                self.lease.finish()
                self.lease = None
        finally:
            self.active = self.child = self.pending = self.stopping = None
            self.uses_guard = False
            self.guard_fault = None

    def _status(self, run_id):
        if run_id != self.active:
            result = self.state / run_id / "result.json"
            if result.is_file():
                return json.loads(result.read_text(encoding="utf-8"))
            # A previous broker's live.json cannot attest to a running child.
            return _snapshot({}, "interrupted")
        live = self._live()
        phase = (live.get("workflow") or {}).get("phase", "starting")
        if phase in FINAL:
            # Wait for the exit code before claiming a successful completion.
            phase = "finishing"
        status = _snapshot(live, phase)
        if self.guard_fault is not None:
            status.update(allowed_actions=[], guard_failure=True, phase="finishing")
            status["counts"]["audit_lost"] = None
            status["runtime"].update(active=False, fresh=False, mode="idle",
                                     message="常驻 Guard 异常退出，正在停止实验并清理进程。")
            return status
        if self.pending and any(r.get("request_id") == self.pending for r in status["receipts"]):
            self.pending = None
        if self.stopping or phase == "finishing":
            status["allowed_actions"] = []
        elif self.pending or status["runtime"].get("state") == "disconnected":
            status["allowed_actions"] = ["stop"]
        return status

    def _command(self, status, action, reviewer, candidate_sha256, rules=None):
        if not isinstance(action, str) or action not in status["allowed_actions"]:
            raise ValueError("当前阶段不允许此操作")
        cmd = {"request_id": uuid.uuid4().hex, "action": action}
        if action in {"approve", "publish"}:
            if action == "approve" and getattr(self, "task_spec", None):
                from .power_policy import selected_candidate
                selected = selected_candidate(**self.task_spec, rules=rules)
                if selected["sha256"] != candidate_sha256:
                    raise ValueError("审核摘要不一致")
                cmd["rules"] = selected["rules"]
            elif (action == "approve" and self.uses_guard and status.get("candidate") == power_candidate()):
                resolve(candidate_sha256)
            elif (not isinstance(candidate_sha256, str) or not re.fullmatch("[a-f0-9]{64}", candidate_sha256)
                    or candidate_sha256 != (status["candidate"] or {}).get("sha256")):
                raise ValueError("候选规则摘要不匹配")
            cmd["candidate_sha256"] = candidate_sha256
        if action == "approve":
            if (not isinstance(reviewer, str) or not reviewer.strip()
                    or not reviewer.isprintable() or len(reviewer) > 100):
                raise ValueError("审核人无效")
            cmd["reviewer"] = reviewer.strip()
            if review_kind(cmd["reviewer"]) == "integration_test":
                cmd["review_kind"] = "integration_test"
        if action == "recover":
            cmd.update(incident_id=status["incident_id"], point_id=status["recovery_point_id"])
        self.child.stdin.write(b"COMMAND " + json.dumps(cmd).encode() + b"\n")
        self.child.stdin.flush()
        self.pending = cmd["request_id"]
        self.stopping = action in {"reject", "stop"}
        return {**status, "request_id": self.pending, "allowed_actions": [] if self.stopping else ["stop"]}

    def _drill(self, kind):
        path = self.state / "drill.json"
        busy = self.drill_proc is not None and self.drill_proc.poll() is None
        if kind is not None:
            if kind not in ("guard", "runner", "both") or busy or self.active:
                raise ValueError("演示类型无效或已有实验在运行")
            atomic_json(path, dict(state="running", kind=kind, steps=[]))
            self.drill_proc = subprocess.Popen(
                [sys.executable, "-BPm", "gateguard.platform.fault_demo", kind, str(path)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
            busy = True
        data = json.loads(path.read_bytes()) if path.exists() else dict(state="idle", steps=[])
        if not busy and data["state"] == "running":
            data["state"] = "failed"
        return data

    def dispatch(self, request):
        if set(request) == {"op", "kind"} and request["op"] == "drill":
            return self._drill(request["kind"])
        op, run_id = request.get("op"), request.get("run_id")
        if not isinstance(run_id, str) or not re.fullmatch("[0-9a-f]{32}", run_id):
            raise ValueError("实验编号无效")
        expected = {"op", "run_id"}
        if op in ("prepare_task", "execute_task"):
            fields = {"dataset","task","standard"}
            if op == "execute_task":
                fields |= {"rules", "candidate_sha256", "reviewer"}
            if set(request) != expected | fields:
                raise ValueError("任务请求参数不匹配")
            from .power_policy import selected_candidate, task_candidate
            from .energy_data import samples
            self.reap()
            spec = {k:request[k] for k in ("dataset","task","standard")}
            if op == "execute_task":
                path = self.state / run_id
                saved = json.loads((path/"prepared.json").read_bytes())
                result = json.loads((path/"result.json").read_bytes())
                if saved["spec"] != spec or result["phase"] != "prepared" or (path/"execution").exists():
                    raise ValueError("任务与试跑不匹配或已经发布")
                selected = selected_candidate(**spec,rules=request["rules"])
                reviewer = request["reviewer"]
                if (selected["sha256"] != request["candidate_sha256"] or not isinstance(reviewer,str)
                        or not reviewer.strip() or len(reviewer)>100 or not reviewer.isprintable()):
                    raise ValueError("发布摘要或审核人不匹配")
                return self._start(run_id,power=True,spec=spec,job=dict(kind="execute",
                    basis=saved["result"]["basis"], candidate=selected, reviewer=reviewer))
            task_candidate(**spec)
            samples(spec["dataset"])
            return self._start(run_id,power=True,spec=spec,job=dict(kind="prepare"))
        if op == "start_task" and set(request) == expected | {"dataset","task","standard"}:
            from .power_policy import task_candidate
            from .energy_data import samples
            spec = {k:request[k] for k in ("dataset","task","standard")}
            task_candidate(**spec)
            samples(spec["dataset"])
            self.reap()
            return self._start(run_id, power=True, spec=spec)
        if op == "command" and request.get("action")=="approve" and "rules" in request:
            expected.add("rules")
        if op == "command":
            expected.update({"action", "reviewer", "candidate_sha256"})
        if set(request) != expected or op not in ("start", "start_power", "start_public", "status", "command"):
            raise ValueError("运行请求无效")
        self.reap()
        if op == "start_public":
            return self._start(run_id, power="public")
        if op == "start_power":
            return self._start(run_id, power=True)
        if op == "start":
            return self._start(run_id)
        status = self._status(run_id)
        if op == "status":
            return status
        return self._command(status, request["action"], request["reviewer"], request["candidate_sha256"], request.get("rules"))


def _handle(conn, web_uid, runner):
    conn.settimeout(2)
    _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != web_uid:
        return
    try:
        response = runner.dispatch(_receive(conn, 65536))
    except (ValueError, RecursionError) as exc:
        response = {"rejected": str(exc)}
    except (OSError, RuntimeError) as exc:
        print(exc, file=sys.stderr, flush=True)
        response = {"rejected": "运行服务或内核防护未就绪"}
    _send(conn, response)


def _prepare_directory(path, group):
    path.mkdir(exist_ok=True, mode=0o700)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise ValueError(f"Unsafe service directory: {path}")
    os.chown(path, 0, group)
    path.chmod(0o710)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--web-user", required=True)
    parser.add_argument("--collector-user", default="gateguard-collector")
    args = parser.parse_args()
    if sys.platform != "linux" or os.geteuid() != 0:
        parser.error("The runner requires Linux root")
    import fcntl
    import pwd

    web = pwd.getpwnam(args.web_user)
    worker = pwd.getpwnam(args.collector_user)
    if web.pw_uid in (0, worker.pw_uid) or web.pw_gid in (0, worker.pw_gid):
        parser.error("Use separate non-root web and collector accounts and groups")
    runner = Runner(args.state, worker.pw_uid, worker.pw_gid)
    _prepare_directory(args.state, worker.pw_gid)
    _prepare_directory(args.socket.parent, web.pw_gid)
    stopping = False

    def shutdown(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    with (args.state / "runner.lock").open("a") as lock, socket.socket(socket.AF_UNIX) as server:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        runner.recover_power()
        if args.socket.is_socket():
            args.socket.unlink()
        server.bind(str(args.socket))
        os.chown(args.socket, 0, web.pw_gid)
        args.socket.chmod(0o660)
        runner.maintain()
        server.listen(16)
        server.settimeout(.5)
        while not stopping:
            runner.maintain()
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            with conn:
                try:
                    _handle(conn, web.pw_uid, runner)
                except OSError as exc:
                    print(exc, file=sys.stderr, flush=True)
        args.socket.unlink()
        if runner.child:
            if not runner.stopping:
                try:
                    runner._command(runner._status(runner.active), "stop", "", "")
                except (ValueError, BrokenPipeError):
                    pass
            runner.child.wait()
            runner.reap()
        runner.release()


if __name__ == "__main__":
    main()
