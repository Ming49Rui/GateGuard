"""Isolated Linux acceptance. Run with PYTHONPATH=src after building guard_shared."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import uuid

from gateguard.contracts.install import fnv1a32
from gateguard.linuxlab import cgroup_id
from gateguard.platform.resident import attached, group_path

PROBE = """
import os, pwd, sys
from pathlib import Path
user = pwd.getpwnam('nobody')
(Path(sys.argv[1])/'cgroup.procs').write_text(str(os.getpid()))
os.setgroups([])
os.setgid(user.pw_gid)
os.setuid(user.pw_uid)
for line in sys.stdin:
    result = []
    for name in sys.argv[2:]:
        try:
            result.append('1' if Path(name).read_bytes() == b'x' else '?')
        except PermissionError:
            result.append('0')
    print(''.join(result), flush=True)
"""


def bundle(role, root, files, cid, grants):
    lines = [f"TARGET {cid}", "EPOCH 1", f"POLICY_VERSION power-{role}", "GENERATION 1",
             f"LIVE_ROOT {root}", f"SCOPE_COUNT {len(files)}", f"RULE_COUNT {len(grants)}"]
    for index, path in enumerate(files):
        key = path.parent.name
        rh = fnv1a32(key)
        lines.extend([f"SCOPE {rh} {key}", f"FILE {rh} {path}"])
        if index in grants:
            lines.append(f"RULE {fnv1a32(role)} {rh} {fnv1a32(str(path))} 0 {path}")
    return "\n".join(lines) + "\n"


def verify(base, count, channel):
    root, folder = base/"live", base/"policies"
    folder.mkdir()
    files = [root/f"asset{i}"/"reading" for i in range(65)]
    for p in files:
        p.parent.mkdir(parents=True)
        p.write_bytes(b"x")
    token = uuid.uuid4().hex
    with ExitStack() as stack:
        groups = {}
        for i in range(count):
            role = f"probe{i}"
            cg = group_path(token, role)
            cg.mkdir()
            stack.callback(cg.rmdir)
            groups[role] = cg

        def install(n, granted):
            for i,(role,cg) in enumerate(groups.items()):
                grants = set(range(i,n,count)) if granted else set()
                (folder/role).write_text(bundle(role,root,files[:n],cgroup_id(cg),grants))

        install(64, True)
        channel.update(folder, groups)
        stack.callback(channel.clear)
        workers = []
        for cg in groups.values():
            proc = stack.enter_context(subprocess.Popen([sys.executable,"-I","-c",PROBE,cg,*files[:64]],
                                       stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True))
            stack.callback(proc.kill)
            workers.append(proc)
        checks = 0
        for phase in ("allowed", "invalid", "revoked"):
            if phase == "invalid":
                install(65, True)
                before = channel.request("STATUS","STATUS ")
                channel.request("GROUP "+str(folder),"GROUP_FAILED ")
                if before != channel.request("STATUS","STATUS "):
                    raise RuntimeError("Rejected install changed active policy")
            elif phase == "revoked":
                install(64, False)
                channel.update(folder, groups)
            for i,proc in enumerate(workers):
                print("check",file=proc.stdin,flush=True)
                expected = "".join("1" if phase != "revoked" and j%count == i else "0" for j in range(64))
                if not select.select([proc.stdout],[],[],10)[0] or proc.stdout.readline().strip()!=expected:
                    raise RuntimeError(f"{count} roles / {phase} / {i}: wrong access decisions")
                events = channel.audit()
                if not events or any(e["pid"] != proc.pid or not e["enforced"] for e in events):
                    raise RuntimeError("missing or mismatched audit")
                checks += 64
        print(json.dumps(dict(roles=count,files=64,checks=checks,rejected_files=65,epoch=channel.epoch)))


if __name__ == "__main__":
    os.umask(0o022)
    with attached([]) as guard:
        for count in (1,3,4,8):
            with tempfile.TemporaryDirectory(dir="/tmp") as folder:
                os.chmod(folder,0o711)
                verify(Path(folder),count,guard)
