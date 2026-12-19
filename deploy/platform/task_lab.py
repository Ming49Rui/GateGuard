"""Isolated, task-specific workers. Only the parent installs policy generations."""
from contextlib import ExitStack
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

from gateguard.linuxlab import cgroup_id
from gateguard.platform.power_policy import catalog
from gateguard.power import Demand, Meter, simulator


def summary(rows):
    stats = dict(total=len(rows), quality=dict(Counter(r["quality"] for r in rows)))
    if rows[0]["source_type"] == "public_replay":
        demand = Demand()
        for row in rows:
            demand.update(row)
        stats["demand"] = demand.summary()
    for field in ("active_power_kw", "oil_temperature", "wind_speed_ms", "voltage_v"):
        values = [r[field] for r in rows if r["quality"]=="valid" and field in r]
        if values:
            stats[field] = dict(mean=round(sum(values)/len(values),4), peak=max(values))
    return stats


def restricted(path, mode="rb"):
    try:
        with path.open(mode):
            raise RuntimeError(f"unexpected access to {path}")
    except PermissionError:
        return "denied"


def files_at(root):
    return {r["resource_id"]:root/r["resource_id"]/r["relative_path"] for r in catalog()}


def worker(role, root):
    files = files_at(root)
    if role == "collector":
        config = json.loads(files["config"].read_bytes())
        def retry(index, attempt):
            with files["logs"].open("a") as log:
                print(json.dumps(dict(event="retry",index=index,attempt=attempt)), file=log)
        meter = Meter(config["port"], retry) if config["port"] else None
    print("ready", flush=True)
    for line in sys.stdin:
        rows = json.loads(line)
        if role == "collector":
            for row in rows:
                if config["refresh"]:
                    config = json.loads(files["config"].read_bytes())
                if meter:
                    row.update(meter.read(int(row["device_id"][-2:])))
                with files["telemetry"].open("a") as stream:
                    print(json.dumps(row),file=stream)
                with files["logs"].open("a") as log:
                    print(json.dumps(dict(event="sample",ts=row["source_time"])),file=log)
        elif role == "analyzer":
            data = [json.loads(v) for v in files["telemetry"].read_bytes().splitlines()]
            files["analysis"].write_text(json.dumps(summary(data)))
        elif role == "reporter":
            report = json.loads(files["analysis"].read_bytes())
            files["reports"].write_text(json.dumps(report,indent=2))
        elif role == "diagnostician":
            if rows == "check":
                restricted(files["telemetry"])
                restricted(files["slice"],"ab")
                held = files["slice"].open("rb", buffering=0)
                data = [json.loads(v) for v in held.read().splitlines()]
                files["diagnosis"].write_text(json.dumps(summary(data)))
            elif rows == "revoke":
                restricted(files["slice"])
                try:
                    os.pread(held.fileno(),1,0)
                    state = "allowed"
                except PermissionError:
                    state = "denied"
                held.close()
                print(state, flush=True)
                continue
        print("done",flush=True)


def window(data):
    # Only the source device of the review point, never the entire file.
    key = "oil_temperature" if "oil_temperature" in data[0] else "active_power_kw"
    center = next((i for i,r in enumerate(data) if r["quality"]!="valid"), None)
    if center is None:
        center = max(range(len(data)), key=lambda i:data[i][key])
    return [r for r in data[max(0,center-2):center+3] if r["device_id"]==data[center]["device_id"]]


def load_acceptance():
    """Do not depend on script directory injection or the current directory."""
    path = Path(__file__).resolve().with_name("power_acceptance.py")
    if path.is_symlink():
        raise ValueError("unexpected power_acceptance symlink")
    spec = importlib.util.spec_from_file_location("gg_deployed_acceptance", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def execute(data, rules, channel, progress=None, roles=None):
    import pwd
    acceptance = load_acceptance()
    shared_target, policy_lines = acceptance.shared_target, acceptance.policy_lines
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=os.getenv("GG_LAB_TMP","/tmp"), prefix="gg-task-")))
        temp.chmod(0o711)
        root = temp/"run"
        root.mkdir(mode=0o755)
        folder = temp/"policies"
        folder.mkdir(mode=0o700)
        files = files_at(root)
        uid = pwd.getpwnam("nobody").pw_uid
        for path in files.values():
            path.parent.mkdir(mode=0o755)
            path.touch(mode=0o600)
            os.chown(path,uid,-1)
        selected = window(data)
        files["slice"].write_text("".join(json.dumps(r)+"\n" for r in selected))
        refresh = any(r["stage"]=="collector" and r["resource_id"]=="config" for r in rules)
        metered = data[0]["source_type"] in ("synthetic","public_replay")
        port = stack.enter_context(simulator(data,12)) if metered else None
        files["config"].write_text(json.dumps(dict(port=port,refresh=refresh)))
        roles = list(roles) if roles is not None else list(dict.fromkeys(r["subject"] for r in rules))
        groups = {k:stack.enter_context(shared_target(channel,k))[0] for k in roles}
        ids = {k:cgroup_id(v) for k,v in groups.items()}
        workers, stats = {}, {}
        probes = dict(collector="reports",analyzer="config",reporter="telemetry",diagnostician="slice")
        counts = {r["rule_id"]:0 for r in rules}
        diagnostic = {}
        active = {}

        def install(stages):
            active.clear()
            for role in roles:
                grants = {}
                for r in rules:
                    if r["subject"] == role and r["stage"] in stages:
                        key, action = r["resource_id"], int(r["action"]=="write")
                        grants[key] = action
                        active[(role,key,action)] = r["rule_id"]
                lines = policy_lines(role,root,files,ids[role],grants)
                (folder/role).write_text("\n".join(lines)+"\n")
            channel.update(folder, roles)

        install({"init"})
        def clear_after_workers():
            if channel.poll() is None:
                # Failed workers may leave denied events. Consume them before CLEAR.
                trailing = channel.audit()
                if trailing:
                    (root.parent/"failure-audit.json").write_text(json.dumps(trailing))
                channel.clear()
        stack.callback(clear_after_workers)
        initial = channel.epoch
        for role in roles:
            args = [sys.executable,str(Path(__file__).with_name("power_acceptance.py")),"--child",
                    str(groups[role]),str(files[probes[role]]),str(Path(__file__).resolve()),role,str(root)]
            proc = stack.enter_context(subprocess.Popen(args,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE))
            stack.callback(proc.kill)
            workers[role] = proc
            stats[role] = dict(name=role, pid=proc.pid, events=0,denied=0,probe=files[probes[role]].name,
                               processed=0,total=len(selected) if role=="diagnostician" else len(data))

        def exchange(role, payload=None, expected="done"):
            proc = workers[role]
            if payload is not None:
                print(json.dumps(payload),file=proc.stdin,flush=True)
            if not select.select([proc.stdout],[],[],15)[0]:
                raise TimeoutError(role)
            reply = proc.stdout.readline().strip()
            if expected and reply != expected:
                if role=="collector" and expected=="ready":
                    raise RuntimeError("collector 初始化失败，请核对 config/device.json 的读取授权")
                raise RuntimeError(f"worker {role} failed: {reply}")
            return reply

        by_inode = {file.stat().st_ino:k for k,file in files.items()}
        by_cid = {cid:role for role,cid in ids.items()}

        def drain(expected=()):
            denied = set()
            for event in channel.audit():
                role = by_cid[event["cgroup_id"]]
                item = stats[role]
                if (not event["enforced"] or event["pid"]!=item["pid"]
                        or event["policy_version"]!="power-"+role):
                    raise RuntimeError("unexpected worker identity")
                ref = (role,by_inode[event["ino"]],event["action"])
                item["events"] += 1
                if event["denied"]:
                    denied.add(ref)
                    item["denied"] += 1
                else:
                    counts[active[ref]] += 1
            if denied != set(expected):
                raise RuntimeError(f"wrong denials {denied} expected {expected}")

        for role in roles:
            exchange(role,expected="ready")
        drain([(role,probes[role],0) for role in roles])
        install({"collector","analyzer","reporter"})
        telemetry = []
        for start in range(0,len(data),8):
            chunk = data[start:start+8]
            payload = [dict(device_id=r["device_id"],source_time=r["source_time"],
                            source_type=r["source_type"]) for r in chunk] if metered else chunk
            exchange("collector", payload)
            telemetry = [json.loads(v) for v in files["telemetry"].read_bytes().splitlines()]
            if any(
                    any(a.get(k)!=b.get(k) for k in b if k!="record_id")
                    for a,b in zip(telemetry,data[:start+len(chunk)],strict=True)):
                raise RuntimeError("source mismatch")
            for role in ("analyzer","reporter"):
                if role in workers:
                    exchange(role,[])
            drain()
            for role in roles:
                if role!="diagnostician":
                    stats[role]["processed"]=len(telemetry)
            if progress:
                progress(stats,telemetry,initial,diagnostic)
                time.sleep(.7)
        if len(telemetry)!=len(data):
            raise RuntimeError("truncated replay")
        if "reporter" in roles and json.loads(files["reports"].read_bytes())!=summary(telemetry):
            raise RuntimeError("invalid report")
        if "diagnostician" in workers:
            role = "diagnostician"
            install({role})
            exchange(role,"check")
            drain([(role,"telemetry",0),(role,"slice",1)])
            if json.loads(files["diagnosis"].read_bytes())!=summary(selected):
                raise RuntimeError("incorrect slice")
            stats[role]["processed"]=len(selected)
            install(set())
            held=exchange(role,"revoke",None)
            if held not in ("denied","allowed"):
                raise RuntimeError("no descriptor result")
            drain([(role,"slice",0)])
            diagnostic.update(before="denied", during="allowed", after="denied", held=held,
                              pid=workers[role].pid, device=selected[0]["device_id"],
                              start=selected[0]["source_time"], end=selected[-1]["source_time"])
        else:
            install(set())
        if progress:
            progress(stats,telemetry,initial,diagnostic)
        for proc in workers.values():
            proc.stdin.close()
            if proc.wait(timeout=5):
                raise RuntimeError("worker failed")
        return dict(counts=counts,diagnostic=diagnostic,stages=list(stats.values()),summary=summary(telemetry))


if __name__=="__main__":
    worker(sys.argv[1], Path(sys.argv[2]))
