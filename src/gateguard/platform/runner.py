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
import uuid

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

    def start(self, run_id):
        return self._call(op="start", run_id=run_id)

    def start_public(self, run_id):
        return self._call(op="start_public", run_id=run_id)

    def start_power(self, run_id):
        return self._call(op="start_power", run_id=run_id)

    def status(self, run_id):
        return self._call(op="status", run_id=run_id)

    def command(self, run_id, action, reviewer="", candidate_sha256=""):
        return self._call(op="command", run_id=run_id, action=action,
                          reviewer=reviewer, candidate_sha256=candidate_sha256)


def _snapshot(live, phase):
    workflow = live.get("workflow") or {}
    runtime = dict(live.get("runtime", {}))
    runtime.setdefault("state", phase)
    runtime.setdefault("mode", live.get("metadata", {}).get("mode", "unknown"))
    runtime.setdefault("fresh", False)
    finished = phase in FINAL
    limit = 96 if workflow.get("demand") else 60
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

    def warm(self):
        from .resident import Resident
        if self.resident and self.resident.poll() is not None:
            self.release()
        if not self.resident:
            self.resident = Resident()
        return self.resident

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

    def _start(self, run_id, power=False):
        if self.active:
            raise ValueError("已有实验正在运行")
        directory = self.state / run_id
        try:
            directory.mkdir(mode=0o710)
        except FileExistsError:
            raise ValueError("实验编号已使用") from None
        # The worker drops privileges before accessing the mounted sandbox.
        # Its group needs directory traversal, never write access to the parent.
        if sys.platform == "linux":
            os.chown(directory, -1, self.gid)
            directory.chmod(0o710)
        if power:
            script = Path(__file__).resolve().parents[3] / "deploy/platform/power_acceptance.py"
            channel = self.warm()
            fds = (channel.write_fd, channel.read_fd)
            self.child = subprocess.Popen(
                [sys.executable, str(script), "--public" if power == "public" else "--platform",
                 str(directory / "experiment"), str(channel.pid), *map(str, fds)],
                pass_fds=fds, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, umask=0o022)
        else:
            self.child = self._launch(directory / "experiment")
        self.active = run_id
        return _snapshot({}, "starting")

    def _live(self):
        path = self.state / self.active / "experiment" / "live.json"
        return read_live(path) if path.is_file() else {}

    def reap(self):
        if self.child is None or (code := self.child.poll()) is None:
            return
        self.child.stdin.close()
        if self.resident and code:
            # A failed client may leave unread replies or a partially staged bank.
            self.release()
        directory = self.state / self.active
        try:
            live = self._live()
            phase = live.get("runtime", {}).get("state")
            if code or phase not in {"completed", "stopped"}:
                phase = "failed"
            result = _snapshot(live, phase)
            if phase == "failed":
                failure = directory / "experiment/run/failure.json"
                result["error"] = f"实验进程退出（{code}），请检查运行服务日志"
                if failure.is_file():
                    result["error"] = json.loads(failure.read_text(encoding="utf-8"))["message"][:500]
            atomic_json(directory / "result.json", result)
        finally:
            self.active = self.child = self.pending = self.stopping = None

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
        if self.pending and any(r.get("request_id") == self.pending for r in status["receipts"]):
            self.pending = None
        if self.stopping or phase == "finishing":
            status["allowed_actions"] = []
        elif self.pending or status["runtime"].get("state") == "disconnected":
            status["allowed_actions"] = ["stop"]
        return status

    def _command(self, status, action, reviewer, candidate_sha256):
        if not isinstance(action, str) or action not in status["allowed_actions"]:
            raise ValueError("当前阶段不允许此操作")
        cmd = {"request_id": uuid.uuid4().hex, "action": action}
        if action in {"approve", "publish"}:
            if (not isinstance(candidate_sha256, str) or not re.fullmatch("[a-f0-9]{64}", candidate_sha256)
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

    def dispatch(self, request):
        op, run_id = request.get("op"), request.get("run_id")
        if not isinstance(run_id, str) or not re.fullmatch("[0-9a-f]{32}", run_id):
            raise ValueError("实验编号无效")
        expected = {"op", "run_id"}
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
        return self._command(status, request["action"], request["reviewer"], request["candidate_sha256"])


def _handle(conn, web_uid, runner):
    conn.settimeout(2)
    _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != web_uid:
        return
    try:
        response = runner.dispatch(_receive(conn, 4096))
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
        if args.socket.is_socket():
            args.socket.unlink()
        server.bind(str(args.socket))
        os.chown(args.socket, 0, web.pw_gid)
        args.socket.chmod(0o660)
        runner.warm()
        server.listen(16)
        server.settimeout(.5)
        while not stopping:
            runner.reap()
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
