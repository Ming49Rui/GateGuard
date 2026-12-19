"""Real BPF policy swap verification in a disposable test tree."""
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
from benchmark_linux import check


def probe(cg, path):
    uid = pwd.getpwnam("nobody")
    (cg/"cgroup.procs").write_text(str(os.getpid()))
    os.setgroups([])
    os.setgid(uid.pw_gid)
    os.setuid(uid.pw_uid)
    fd = os.open(path, os.O_RDONLY)
    print("ready", flush=True)
    try:
        for line in sys.stdin:
            if line.strip() == "finish":
                break
            result = []
            for fn in (lambda: os.pread(fd, 1, 0), path.read_bytes):
                try:
                    check(fn()==b"x", "wrong fixture data")
                    result.append("allow")
                except PermissionError:
                    result.append("deny")
            print(" ".join(result), flush=True)
    finally:
        os.close(fd)


def verify(root, channel):
    files = {k:root/k/name for k,name in lab.FILES.items()}
    for p in files.values():
        p.parent.mkdir(parents=True)
        p.write_bytes(b"x")
        p.chmod(0o644)
    rows = []
    with ExitStack() as stack:
        targets, guards = lab.bind_shared(stack,channel,root,files)
        folder = root.parent/"policies"
        workers = {}
        for k,(cg,_) in targets.items():
            key = next(r for r,op in lab.POLICY[k][0].items() if not op)
            proc = stack.enter_context(subprocess.Popen([sys.executable,"-BP",__file__,cg,files[key]],
                                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
            stack.callback(proc.kill)
            workers[k] = proc
        for p in workers.values():
            lab.receive(p,"ready")
        channel.audit()

        def verify_access(restricted, operation, elapsed):
            for p in workers.values():
                print("probe",file=p.stdin,flush=True)
            for k,p in workers.items():
                lab.receive(p,"deny deny" if restricted and k=="collector" else "allow allow")
            events = channel.audit()
            for k,p in workers.items():
                matching = [e for e in events if e["pid"]==p.pid and e["cgroup_id"]==guards[k][1]]
                check(len(matching)>=2 and all(e["enforced"] and bool(e["denied"]) ==
                      (restricted and k=="collector") for e in matching), "unexpected decision")
            rows.append(dict(epoch=channel.epoch, restricted=restricted, operation=operation,
                             elapsed_us=elapsed, events=len(events)))

        verify_access(False,"initial",None)
        restricted = dict(lab.POLICY)
        restricted["collector"] = ({"telemetry":1,"logs":1},"reports")
        for i in range(20):
            revoke = i%2==0
            lab.write_group(folder,root,files,guards,restricted if revoke else lab.POLICY)
            before = time.perf_counter_ns()
            channel.update(folder)
            verify_access(revoke,"revoke" if revoke else "restore",(time.perf_counter_ns()-before)/1000)
            if i in (0,1):
                # Third bundle fails after the first two inactive slots were written.
                lab.write_group(folder,root,files,guards,lab.POLICY if revoke else restricted)
                (folder/"reporter").write_text("bad bundle")
                status = channel.request("STATUS","STATUS ")
                channel.request("GROUP "+str(folder),"GROUP_FAILED ")
                check(channel.request("STATUS","STATUS ")==status,"failed update changed generation")
                verify_access(revoke,"rejected",None)
        for p in workers.values():
            print("finish",file=p.stdin,flush=True)
            check(p.wait(timeout=5)==0,"worker exit")
    print(json.dumps(dict(daemon=channel.pid, workers={k:p.pid for k,p in workers.items()}, checks=rows)))


if __name__=="__main__":
    if len(sys.argv)==3:
        probe(Path(sys.argv[1]),Path(sys.argv[2]))
    else:
        os.umask(0o022)
        with tempfile.TemporaryDirectory(dir="/tmp") as d, lab.attached([]) as channel:
            os.chmod(d,0o711)
            verify(Path(d)/"run",channel)
