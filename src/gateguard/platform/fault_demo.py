"""Real fault exercise in a disposable systemd unit. No user-supplied targets."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import pwd
import signal
import subprocess
import sys
import tempfile
import time
import uuid

from ..live import atomic_json, now
from .resident import Protection, group_path
from .runner import RunnerClient

KINDS = ("guard", "runner", "both")


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def wait(fn, timeout=35):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        time.sleep(.08)
    raise TimeoutError(fn.__name__)


class Web(RunnerClient):
    def _call(self, **request):
        user = pwd.getpwnam("gateguard-web")
        try:
            os.setegid(user.pw_gid)
            os.seteuid(user.pw_uid)
            return super()._call(**request)
        finally:
            os.seteuid(0)
            os.setegid(0)


def probe(root):
    user = pwd.getpwnam("nobody")
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    samples, report = root/"telemetry/readings.jsonl", root/"reports/summary.txt"
    # Verify both fixtures under the same UID outside the protected group.
    check(samples.read_bytes() and report.read_bytes(), "empty probe baseline")
    print("ready", flush=True)
    if sys.stdin.readline() != "read\n":
        return
    for _ in range(10):
        check(samples.read_bytes(), "empty telemetry")
        try:
            report.read_bytes()
        except PermissionError:
            continue
        raise RuntimeError("report unexpectedly readable")
    print("protected", flush=True)


def run(kind, output):
    check(kind in KINDS, "invalid case")
    record = dict(kind=kind, state="running", steps=[], started=now())
    began = time.monotonic()

    def step(message, **fields):
        record.update(fields)
        record["steps"].append(dict(message=message, seconds=round(time.monotonic()-began, 2)))
        atomic_json(output, record)

    try:
        step("正在启动独立测试服务")
        with tempfile.TemporaryDirectory(dir="/run", prefix="gg-drill-") as tmp:
            root = Path(tmp)
            root.chmod(0o711)
            with ExitStack() as stack:
                exercise(root, kind, stack, step)
        step("隔离实例已关闭，正式实验不受本次信号影响", state="passed")
    except BaseException:
        step("验证未完成，请检查运行服务日志", state="failed")
        raise


def exercise(root, kind, stack, step):
    unit = root.name + ".service"
    state = root/"state"
    sock = root/"ipc/runner.sock"
    client = Web(sock)
    source = Path(__file__).resolve().parents[2]
    module = "gateguard.platform"
    key = uuid.uuid4().hex
    subprocess.run(["systemd-run", "--quiet", "--unit="+unit, "--property=Restart=on-failure",
                    "--property=RestartSec=3", "--property=KillMode=mixed", "--property=TimeoutStopSec=8",
                    "--property=LimitMEMLOCK=infinity", "--property=NoNewPrivileges=yes",
                    "--property=RuntimeMaxSec=120", "--setenv=PYTHONPATH="+str(source),
                    "--setenv=GG_LAB_TMP="+str(root), "/usr/bin/python3", "-BPm", module+".runner",
                    "--state", state, "--socket", sock, "--web-user", "gateguard-web"], check=True)

    def cleanup():
        subprocess.run(["systemctl", "stop", unit], check=True)
        lease = Protection.pending(state)
        if lease:
            lease.finish()

    stack.callback(cleanup)

    def ready():
        try:
            return client.status(key)
        except OSError:
            return None

    def main_pid():
        return int(subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", unit]))

    def children(pid):
        return [int(x) for x in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]

    def handle(pid):
        fd = os.pidfd_open(pid)
        stack.callback(os.close, fd)
        return lambda sig: signal.pidfd_send_signal(fd, sig)

    wait(ready)
    runner = main_pid()
    check(runner > 1, "invalid runner")
    stop_runner = handle(runner)
    client.start_public(key)

    def phase(name):
        view = client.status(key)
        check(not view["finished"], view["phase"])
        return view if view["phase"] == name else None

    review = wait(lambda: phase("awaiting_review"))
    sha = review["candidate"]["sha256"]
    client.command(key, "approve", "gg-acceptance", sha)
    wait(lambda: phase("awaiting_publish"))
    client.command(key, "publish", "", sha)
    # The collector's configuration read is revoked after initialization.
    # Wait until the first completed batch has both telemetry and a report.
    def batch_ready():
        view = phase("testing")
        return view if view and view["counts"]["samples"] > 0 else None

    live = wait(batch_ready)
    lease = Protection.pending(state)
    check(lease and lease.run_id == key and len(list(lease.folder.iterdir())) == 2, "missing pins")
    pids = children(runner)
    guard, = [p for p in pids if Path(f"/proc/{p}/comm").read_text().strip() == "guard_shared"]
    coordinator, = [p for p in pids if p != guard]
    stop_guard, pause = handle(guard), handle(coordinator)
    workers = [s["pid"] for s in live["stages"]]
    check(len(workers) == 3, "workers not ready")
    step("三服务已启动，两处内核检查已固定", runner=runner, guard=guard, links=2)
    fixture, = root.glob("gg-power-*/run")
    reader = stack.enter_context(subprocess.Popen(
        [sys.executable, "-BPm", module+".fault_demo", "probe", fixture],
        text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE))
    stack.callback(reader.kill)
    check(reader.stdout.readline().strip() == "ready", "baseline failed")
    cg = group_path(lease.token, "analyzer")
    (cg/"cgroup.procs").write_text(str(reader.pid))
    # Hold the test coordinator at the failure boundary while measuring file access.
    pause(signal.SIGSTOP)
    start = time.monotonic()
    try:
        if kind in ("runner", "both"):
            stop_runner(signal.SIGSTOP)
        if kind in ("guard", "both"):
            stop_guard(signal.SIGKILL)
        if kind in ("runner", "both"):
            stop_runner(signal.SIGKILL)
        targets = [guard] if kind == "guard" else [runner] if kind == "runner" else [runner, guard]

        def exited(pid):
            try:
                return Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z"
            except FileNotFoundError:
                return True

        wait(lambda: all(exited(p) for p in targets), 2)
        step("已确认指定测试进程退出，正在复查文件权限", killed=targets)
        print("read", file=reader.stdin, flush=True)
        check(reader.wait(timeout=2) == 0 and reader.stdout.readline().strip()=="protected", "probe failed")
        step("正常读取成功 10 次，越权读取被拒绝 10 次", allowed=10, denied=10)
    finally:
        try:
            pause(signal.SIGCONT)
        except ProcessLookupError:
            pass

    def recovered():
        view = ready()
        if not view or not view["finished"] or not (state/key/"result.json").exists():
            return None
        pid = main_pid()
        if pid <= 1 or (kind != "guard" and pid == runner):
            return None
        for child in children(pid):
            if child != guard and Path(f"/proc/{child}/comm").read_text().strip() == "guard_shared":
                if sum("bpf_link" in os.readlink(f) for f in Path(f"/proc/{pid}/fd").iterdir()) == 2:
                    return view, pid, child

    result, replacement, new_guard = wait(recovered)
    check(result["phase"] == ("failed" if kind=="guard" else "interrupted")
          and result.get("guard_failure") and not result["allowed_actions"], "invalid history")
    check(not lease.marker.exists() and not lease.folder.exists(), "pins remained")
    check(all(not group_path(lease.token, r).exists() for r in ("collector","analyzer","reporter")),
          "groups remained")
    wait(lambda: all(exited(p) for p in workers), 4)
    step("旧进程和策略已清理，服务已恢复", ready_ms=round((time.monotonic()-start)*1000),
         new_runner=replacement, new_guard=new_guard, previous=result["phase"], removed=3)
    key = uuid.uuid4().hex
    client.start_public(key)
    check(not wait(lambda: phase("awaiting_review"))["review"], "approval reused")
    client.command(key, "stop")
    wait(lambda: client.status(key)["finished"])
    step("新实验回到待审核，未继承旧审批", review_reset=True)


if __name__ == "__main__":
    if sys.argv[1] == "probe":
        probe(Path(sys.argv[2]))
    else:
        run(sys.argv[1], Path(sys.argv[2]))
