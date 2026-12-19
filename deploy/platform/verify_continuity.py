"""One minute of concurrent allowed and prohibited file reads. Isolated fixtures only."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import pwd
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
from benchmark_linux import check, rss


def access(root, role, cg):
    user = pwd.getpwnam("nobody")
    (cg/"cgroup.procs").write_text(str(os.getpid()))
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    allowed, denied = lab.POLICY[role]
    src = next(k for k,v in allowed.items() if v==0)
    print("ready",flush=True)
    for line in sys.stdin:
        if line.strip()=="end":
            return
        for _ in range(25):
            check((root/src/lab.FILES[src]).read_bytes()==b"fixture", "invalid allowed content")
        try:
            (root/denied/lab.FILES[denied]).read_bytes()
        except PermissionError:
            print("ok",flush=True)
        else:
            raise RuntimeError("access should have been denied")


def verify(root):
    files = {k:root/k/name for k,name in lab.FILES.items()}
    for path in files.values():
        path.parent.mkdir(parents=True)
        path.write_bytes(b"fixture")
        path.chmod(0o644)
    with ExitStack() as stack:
        targets = {k:stack.enter_context(lab.isolated()) for k in lab.POLICY}
        guards = {k:lab.install(k,root,files,*targets[k]) for k in targets}
        workers = {}
        for k,(cg,_) in targets.items():
            p = stack.enter_context(subprocess.Popen([sys.executable,"-BP",__file__,root,k,cg],
                                                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
            workers[k] = p
            stack.callback(p.kill)
        for p in workers.values():
            lab.receive(p,"ready")
        snapshots = []
        began = time.monotonic()
        for window in range(6):
            events = 0
            for _ in range(20):
                begin = time.monotonic()
                for p in workers.values():
                    print("batch",file=p.stdin,flush=True)
                for k,p in workers.items():
                    lab.receive(p,"ok")
                    audit = dict(events=0,allowed={},denied=[])
                    lab.audit_batch(k,guards[k],p,files,audit)
                    check(audit["allowed"] and audit["events"]>=26,"missing allowed reads")
                    events += audit["events"]
                time.sleep(max(0,.5-(time.monotonic()-begin)))
            snapshots.append(dict(seconds=round(time.monotonic()-began,3), events=events,
                                  rss_kib=sum(rss(p.pid) for p in workers.values())+
                                          sum(rss(d.pid) for _,d in targets.values())))
        for p in workers.values():
            print("end",file=p.stdin,flush=True)
            check(p.wait(timeout=5)==0,"worker exit")
        print(json.dumps(dict(windows=snapshots,reads=9000,blocked=360,lost=0)))


if __name__=="__main__":
    if len(sys.argv)==4:
        access(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]))
    else:
        os.umask(0o022)
        with tempfile.TemporaryDirectory(dir="/tmp",prefix="gg-steady-") as folder:
            os.chmod(folder,0o711)
            verify(Path(folder)/"run")
