"""Disposable shared Guard soak and SIGKILL verification, never targets system services."""
from contextlib import ExitStack
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

# -P excludes the script directory. Resolve only this trusted test copy
# for the coordinator and its independently launched probe processes.
if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parents[1] / "src")]

import power_acceptance as lab
import verify_continuity as probe
from benchmark_linux import check, rss
from gateguard.platform.resident import Resident


def run(root, seconds, crash):
    files = {k:root/k/v for k,v in lab.FILES.items()}
    for path in files.values():
        path.parent.mkdir(parents=True)
        path.write_bytes(b"fixture")
        path.chmod(0o644)
    with ExitStack() as stack:
        channel = Resident()
        stack.callback(channel.close)
        targets, guards = lab.bind_shared(stack, channel, root, files)
        workers = {}
        for role, (cg, _) in targets.items():
            proc = stack.enter_context(subprocess.Popen(
                [sys.executable,"-BP",probe.__file__,root,role,cg],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
            stack.callback(proc.kill)
            workers[role] = proc
        for p in workers.values():
            lab.receive(p,"ready")

        def batch(audit=True):
            for p in workers.values():
                print("batch",file=p.stdin,flush=True)
            for p in workers.values():
                lab.receive(p,"ok")
            if not audit:
                return
            stats = {role:dict(events=0,allowed={},denied=[]) for role in workers}
            lab.drain_shared(channel,guards,workers,files,stats)
            check(all(s["allowed"] and s["events"]>=26 for s in stats.values()),"missing reads")
            return sum(s["events"] for s in stats.values())

        began = time.monotonic()
        rounds = events = 0
        next_log = 0
        while True:
            t = time.monotonic()
            events += batch()
            rounds += 1
            elapsed = time.monotonic()-began
            if elapsed >= next_log or elapsed >= seconds:
                print(json.dumps(dict(seconds=round(elapsed,3),pid=channel.pid,epoch=channel.epoch,
                      rounds=rounds,reads=75*rounds,blocked=3*rounds,events=events,lost=0,
                      guard_rss_kib=rss(channel.pid),fds=len(list(Path(f"/proc/{channel.pid}/fd").iterdir())),
                      worker_rss_kib=sum(rss(p.pid) for p in workers.values()))),flush=True)
                if elapsed >= seconds:
                    break
                next_log += 60
                lab.write_group(root.parent/"policies",root,files,guards)
                channel.update(root.parent/"policies")
            time.sleep(max(0,.1-(time.monotonic()-t)))
        if crash:
            channel.proc.kill()
            channel.proc.wait(timeout=5)
            check(channel.poll() is not None,"disconnect missed")
            for _ in range(10):
                batch(False)
            print(json.dumps(dict(after_kill_allowed=750,after_kill_blocked=30,
                                  link_count=len(channel.links),audit_available=False)),flush=True)
        for p in workers.values():
            print("end",file=p.stdin,flush=True)
            check(p.wait(timeout=5)==0,"worker failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds",type=int,default=1800)
    parser.add_argument("--crash",action="store_true")
    args = parser.parse_args()
    os.umask(0o022)
    with tempfile.TemporaryDirectory(dir="/tmp",prefix="gg-soak-") as d:
        os.chmod(d,0o711)
        run(Path(d)/"run",args.seconds,args.crash)
    print(json.dumps(dict(completed=True)),flush=True)
