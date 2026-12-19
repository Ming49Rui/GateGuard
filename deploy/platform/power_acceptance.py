"""Linux-only isolated three-role acceptance test. Run from a trusted root-owned tree."""
from contextlib import contextmanager, ExitStack
import json
import importlib.util
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
import uuid

from gateguard.contracts.install import fnv1a32
from gateguard.linuxlab import cgroup_id
from gateguard.power import PUBLIC_FILE, replay

DAEMON = "/opt/gateguard-platform/src/gateguard/bpf/guard_daemon"
from gateguard.platform.power_policy import FILES, POLICY, STANDARD, candidate, observations, resolve, valid_counts
from gateguard.live import atomic_json
from gateguard.gateway import utc_now
from gateguard.platform.resident import attached
import select
import time


def child():
    cg, probe, *args = sys.argv[2:]
    user = pwd.getpwnam("nobody")
    (Path(cg) / "cgroup.procs").write_text(str(os.getpid()))
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    try:
        with open(probe, "rb"):
            raise RuntimeError("forbidden read succeeded")
    except PermissionError:
        pass
    os.execv(sys.executable, [sys.executable, *args])


@contextmanager
def isolated():
    cg = Path("/sys/fs/cgroup") / ("gg-power-" + uuid.uuid4().hex)
    cg.mkdir()
    try:
        with subprocess.Popen([DAEMON], text=True, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE) as daemon:
            try:
                yield cg, daemon
            finally:
                daemon.stdin.close()
                try:
                    daemon.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    daemon.kill()
    finally:
        cg.rmdir()


def policy_lines(role, root, files, cid, allowed):
    lines = [f"TARGET {cid}", "EPOCH 1", f"POLICY_VERSION power-{role}",
             "GENERATION 1", f"LIVE_ROOT {root}", f"SCOPE_COUNT {len(files)}",
             f"RULE_COUNT {len(allowed)}"]
    for key, path in files.items():
        rh = fnv1a32(key)
        lines.extend([f"SCOPE {rh} {key}", f"FILE {rh} {path}"])
        if key in allowed:
            lines.append(f"RULE {fnv1a32(role)} {rh} {fnv1a32(str(path))} {allowed[key]} {path}")
    return lines


def install(role, root, files, cg, daemon):
    allowed, forbidden = POLICY[role]
    def request(message, expected):
        if message:
            print(message, file=daemon.stdin, flush=True)
        line = daemon.stdout.readline().strip()
        if not line.startswith(expected):
            raise RuntimeError(f"{role} expected {expected}, got {line}")
        return line

    request(None, "READY ")
    cid = cgroup_id(cg)
    lines = policy_lines(role, root, files, cid, allowed)
    bundle = root.parent / f"policy-{role}"
    bundle.write_text("\n".join(lines) + "\n")
    request(f"INSTALL {bundle} 1", "RECEIPT status=installed")
    request("MODE enforcing", "MODE_OK enforced=1")
    return request, cid, files[forbidden]


@contextmanager
def service(cg, probe, cmd):
    args = [sys.executable, __file__, "--child", str(cg), str(probe), *cmd[1:], "--pipeline"]
    with subprocess.Popen(args, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def receive(proc, expected):
    if not select.select([proc.stdout], [], [], 15)[0]:
        raise TimeoutError(f"worker {proc.pid}")
    reply = proc.stdout.readline().strip()
    if reply != str(expected):
        raise RuntimeError(f"worker {proc.pid} expected {expected}, received {reply!r}")


def audit_batch(role, guard, proc, files, stats):
    request, cid, probe = guard
    line = request("AUDIT", "AUDIT")
    events = []
    while line.startswith("AUDIT "):
        events.append(json.loads(line[6:]))
        line = request(None, "AUDIT")
    if line != "AUDIT_DONE lost=0":
        raise RuntimeError("incomplete audit")
    verify_events(role, guard, proc, files, stats, events)


def verify_events(role, guard, proc, files, stats, events):
    _, cid, probe = guard
    for event in events:
        if (event["pid"] != proc.pid or event["cgroup_id"] != cid or not event["enforced"]
                or event["policy_version"] != f"power-{role}"):
            raise RuntimeError(f"unverified event for {role}")
        stats["events"] += 1
        if event["denied"]:
            if event["ino"] != probe.stat().st_ino or event["action"] != 0:
                raise RuntimeError(f"unexpected denial for {role}")
            stats["denied"].append(event)
        else:
            matches = [k for k, action in POLICY[role][0].items()
                       if action == event["action"] and files[k].stat().st_ino == event["ino"]]
            if len(matches) != 1:
                raise RuntimeError(f"unexpected permission for {role}")
            stage = "init" if matches[0] == "config" and not stats.get("ready") else role
            key = f"{role}-{stage}-{matches[0]}"
            access = stats.setdefault("access", {})
            access[key] = access.get(key, 0) + 1
            stats["allowed"][matches[0]] = event["ts_ns"]
            stats.setdefault("first_ns", event["ts_ns"])
            stats["last_ns"] = event["ts_ns"]
    if len(stats["denied"]) != 1:
        raise RuntimeError(f"{role} audit verification failed")


@contextmanager
def shared_target(channel, role):
    from gateguard.platform.resident import group_path
    token = getattr(channel, "token", None)
    cg = group_path(token, role) if token else Path("/sys/fs/cgroup") / ("gg-shared-" + uuid.uuid4().hex)
    cg.mkdir()
    try:
        yield cg, channel
    finally:
        cg.rmdir()


def write_group(folder, root, files, guards, policy=POLICY):
    if set(policy) != set(POLICY) or set(guards) != set(POLICY):
        raise ValueError("incomplete role group")
    for role, (rules, _) in policy.items():
        if not rules.items() <= POLICY[role][0].items():
            raise ValueError("permissions exceed approved role")
    folder.mkdir(exist_ok=True, mode=0o700)
    for role, (_, cid, _) in guards.items():
        lines = policy_lines(role, root, files, cid, policy[role][0])
        (folder/role).write_text("\n".join(lines)+"\n")


def bind_shared(stack, channel, root, files):
    targets = {k: stack.enter_context(shared_target(channel, k)) for k in POLICY}
    guards = {k:(None, cgroup_id(cg), files[POLICY[k][1]]) for k,(cg,_) in targets.items()}
    folder = root.parent/"policies"
    write_group(folder, root, files, guards)
    channel.update(folder)
    def clear_if_connected():
        if channel.poll() is None:
            channel.clear()
    stack.callback(clear_if_connected)
    return targets, guards


def seal_collection(channel, root, files, guards, *, retain_config=True):
    # Collector acknowledged its last write and is waiting on the control pipe.
    # Revoke both output permissions before the final downstream batch.
    policy = dict(POLICY)
    policy["collector"] = ({"config": 0} if retain_config else {}, POLICY["collector"][1])
    folder = root.parent/"policies"
    write_group(folder, root, files, guards, policy)
    channel.update(folder)


def drain_shared(channel, guards, workers, files, stats):
    groups = {g[1]:[] for g in guards.values()}
    for event in channel.audit():
        groups[event["cgroup_id"]].append(event)
    for k, g in guards.items():
        verify_events(k, g, workers[k], files, stats[k], groups[g[1]])


def pipeline(root, commands, count, progress, channel, reload_config=True):
    files = {k: root/k/v for k, v in FILES.items()}
    for path in files.values():
        os.chown(path, pwd.getpwnam("nobody").pw_uid, -1)
        path.chmod(0o600)
    with ExitStack() as stack:
        targets, guards = bind_shared(stack, channel, root, files)
        if len({g[1] for g in guards.values()}) != len(commands):
            raise RuntimeError("duplicate cgroup")
        workers = {k: stack.enter_context(service(targets[k][0], guards[k][2], cmd))
                   for k, cmd in commands.items()}
        for role, proc in workers.items():
            receive(proc, "ready")
            evidence[role] = dict(pid=proc.pid, cgroup_id=guards[role][1], events=0,
                                  denied=[], allowed={}, lost=0, processed=0)

        def send(role, value):
            if any(d.poll() is not None for _, d in targets.values()):
                raise RuntimeError("guard exited")
            print(value, file=workers[role].stdin, flush=True)

        def collect_audit():
            drain_shared(channel, guards, workers, files, evidence)

        collect_audit()
        evidence["collector"]["ready"] = True
        if not reload_config:
            policy = dict(POLICY)
            policy["collector"] = ({"telemetry": 1, "logs": 1}, POLICY["collector"][1])
            write_group(root.parent/"policies", root, files, guards, policy)
            channel.update(root.parent/"policies")
        if progress:
            progress(root)
        target = min(8, count)
        send("collector", target)
        while True:
            receive(workers["collector"], target)
            evidence["collector"]["processed"] = target
            following = min(target + 8, count)
            if following > target:
                send("collector", following)
            else:
                seal_collection(channel, root, files, guards, retain_config=False)
            for role in ("analyzer", "reporter"):
                send(role, target)
                receive(workers[role], target)
                evidence[role]["processed"] = target
            collect_audit()
            if progress:
                progress(root)
            if target == count:
                break
            target = following
        for role in workers:
            send(role, "finish")
        for proc in workers.values():
            if proc.wait(timeout=5):
                raise RuntimeError("worker exit failed")
        collect_audit()
        for role, stats in evidence.items():
            if set(stats["allowed"]) != set(POLICY[role][0]):
                raise RuntimeError(f"incomplete allowed operations for {role}")
        overlap = min(v["last_ns"] for v in evidence.values()) - max(v["first_ns"] for v in evidence.values())
        if overlap <= 0:
            raise RuntimeError("no overlapping kernel access windows")
        for stats in evidence.values():
            stats["overlap_ms"] = round(overlap / 1e6, 2)
        if progress:
            progress(root)
        return {k: proc.pid for k, proc in workers.items()}


def load_task_lab():
    """Load only the adjacent deployed module, including under python -P."""
    path = Path(__file__).resolve().with_name("task_lab.py")
    if path.is_symlink():
        raise ValueError("unexpected task_lab symlink")
    spec = importlib.util.spec_from_file_location("gg_deployed_task_lab", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def platform_run(out, channel, public=False):
    out.mkdir()
    source = Path(__file__).resolve().parents[2] / "data/inputs/pwr-n2-holdout-001/readings.jsonl"
    if public:
        source = Path(__file__).resolve().parents[2] / "data/public" / PUBLIC_FILE
    spec = json.loads(os.getenv("GG_TASK","null"))
    job = json.loads(os.getenv("GG_JOB","null"))
    if spec:
        from gateguard.platform.energy_data import samples
        from gateguard.platform.power_policy import task_candidate, selected_candidate
        lab = load_task_lab()
        task_execute, summary = lab.execute, lab.summary
        data = samples(spec["dataset"])
        draft = task_candidate(**spec)
        if job and job["kind"] == "execute":
            chosen = selected_candidate(**spec,rules=job["candidate"]["rules"])
            if chosen != job["candidate"]:
                raise ValueError("published candidate mismatch")
            draft = chosen
            basis = job["basis"]
        else:
            trial = task_execute(data,draft["rules"],channel)
            basis = dict(source="trial",counts=trial["counts"])
    else:
        execute(source, channel)
        basis = dict(source="trial", counts=observations(evidence))
        evidence.clear()
        draft = candidate()
    workflow = dict(basis=basis, candidate=draft, receipts=[], stages=[], session_id=out.parent.name)
    telemetry = []
    names = dict(collector="采集", analyzer="分析", reporter="报告")
    actions = ["approve", "reject", "stop"]
    phase = "awaiting_review"

    def emit(message, state="running", active=False):
        workflow.update(phase=phase if state == "running" else state, allowed_actions=actions)
        runtime = dict(state=state, updated_at=utc_now(), message=message, active=active,
                       mode="enforcing" if active else "idle", sample_count=len(telemetry),
                       event_count=sum(e["events"] for e in evidence.values()), blocked_count=len(evidence))
        if spec:
            runtime.update(event_count=sum(v["events"] for v in workflow["stages"]),
                           blocked_count=sum(v["denied"] for v in workflow["stages"]))
        atomic_json(out/"live.json", dict(view_kind="live", workflow=workflow,
                                          runtime=runtime, telemetry=telemetry))

    if job and job["kind"] == "prepare":
        actions = []
        phase = "prepared"
        emit("本次独立试跑完成，已释放执行资源", "prepared")
        return
    if job and job["kind"] == "execute":
        workflow["review"] = dict(reviewer=job["reviewer"], kind="human",
                                  candidate_sha256=draft["sha256"])
        receipt = dict(request_id="publish",status="completed",message="已批准的任务执行完成")
    while not (job and job["kind"] == "execute"):
        emit("行为依据已就绪，等待人工确认" if phase == "awaiting_review" else "审核通过，等待人工发布")
        if channel.poll() is not None:
            raise RuntimeError("shared guard disconnected during review")
        if not select.select([sys.stdin], [], [], .5)[0]:
            continue
        line = sys.stdin.readline()
        if not line:
            emit("控制连接关闭", "stopped")
            return
        cmd = json.loads(line.removeprefix("COMMAND "))
        action = cmd["action"]
        if action not in actions:
            raise ValueError(action)
        receipt = dict(request_id=cmd["request_id"], status="completed", message="操作完成")
        workflow["receipts"].append(receipt)
        if action in ("stop", "reject"):
            emit("实验已停止", "stopped")
            return
        if action == "approve":
            if spec:
                workflow["candidate"] = selected_candidate(**spec,rules=cmd["rules"])
            else:
                reload_config = resolve(cmd["candidate_sha256"])
                workflow["candidate"] = candidate(reload_config)
        if cmd["candidate_sha256"] != workflow["candidate"]["sha256"]:
            raise ValueError("candidate changed")
        if action == "approve":
            workflow["review"] = dict(reviewer=cmd["reviewer"], kind=cmd.get("review_kind", "human"),
                                      candidate_sha256=cmd["candidate_sha256"])
            phase, actions = "awaiting_publish", ["publish", "stop"]
        else:
            workflow["receipts"].pop()
            break

    phase, actions = "testing", []
    if spec:
        def on_task(stats, rows, initial, diagnostic):
            if receipt not in workflow["receipts"]:
                workflow["receipts"].append(receipt)
            workflow.update(initial_epoch=initial,guard_epoch=channel.epoch,diagnostic=diagnostic,
                            stages=[dict(v,name=names.get(k,"诊断")) for k,v in stats.items()])
            telemetry[:] = rows
            if spec["dataset"]=="uci235" and spec["task"]!="collect":
                workflow["demand"] = summary(rows)["demand"]
            emit("按已批准的任务策略执行，并核验内核访问记录",active=True)
        from gateguard.platform.power_policy import TASKS
        try:
            result = task_execute(data,workflow["candidate"]["rules"],channel,on_task,roles=TASKS[spec["task"]])
        except (RuntimeError,PermissionError,TimeoutError,KeyError) as error:
            atomic_json(out/"business-failure.json",dict(error=str(error)[:300],rules=workflow["candidate"]["rules"]))
            emit("业务执行失败，已按人工批准权限执行，请核对必要动作："+str(error)[:150],"failed")
            return
        atomic_json(out/"evidence.json", result)
        workflow["business_access"] = result["counts"]
        emit(f"已验证 {len(data)} 条回放记录，任务权限已回收","completed")
        return
    os.environ["GG_POWER_PACED"] = "1"

    def progress(root):
        workflow.setdefault("initial_epoch", channel.epoch)
        workflow["guard_epoch"] = channel.epoch
        if receipt not in workflow["receipts"]:
            receipt["message"] = "三个独立 cgroup 的策略均已安装并通过禁止读取测试"
            workflow["receipts"].append(receipt)
        lines = (root/"telemetry/readings.jsonl").read_bytes().splitlines(keepends=True)
        telemetry[:] = [json.loads(line) for line in lines[:evidence["collector"]["processed"]]]
        if public and telemetry:
            summary = json.loads((root/"analysis/summary.json").read_bytes())
            workflow["demand"] = summary["demand"]
        workflow["stages"] = [dict(name=names[k], events=v["events"], denied=len(v["denied"]),
                                   pid=v["pid"], processed=v["processed"], overlap_ms=v.get("overlap_ms"),
                                   probe=FILES[POLICY[k][1]]) for k, v in evidence.items()]
        emit("采集、分析与报告并发运行，每 8 条核对一次内核记录", active=True)

    result = execute(source, channel, progress, reload_config)
    workflow["business_access"] = observations(evidence)
    atomic_json(out/"evidence.json", result)
    emit("三服务验证完成，96 条样本一致，3 次越权读取均被拦截", "completed")


def execute(source, channel, progress=None, reload_config=True):
    with tempfile.TemporaryDirectory(dir=os.getenv("GG_LAB_TMP", "/tmp"), prefix="gg-power-") as work:
        os.chmod(work, 0o711)
        root = Path(work) / "run"
        evidence.clear()
        os.environ["GG_CACHE_CONFIG"] = "0" if reload_config else "1"
        result = replay(source, root, 12, run_pipeline=lambda *args: pipeline(*args, progress, channel, reload_config))
        def rows(path):
            return [json.loads(line) for line in path.read_text().splitlines()]
        keys = ("device_id", "quality", "voltage_v", "current_a", "active_power_kw")
        if not result["synthetic"]:
            keys += ("source_type", "source_time")
        for a, b in zip(rows(source), rows(root/"telemetry/readings.jsonl"), strict=True):
            if any(a[k] != b[k] for k in keys):
                raise RuntimeError("replay mismatch")
        if [e["index"] for e in rows(root/"logs/collector.log") if e["event"] == "retry"] != [12]:
            raise RuntimeError("retry mismatch")
        return dict(result, enforced=True, evidence=evidence, guard_pid=channel.pid, epoch=channel.epoch,
                    report=(root/"reports/summary.txt").read_text())


if __name__ == "__main__":
    if sys.argv[1] == "--child":
        child()
    evidence = {}
    os.umask(0o022)
    if sys.argv[1]=="--smoke":
        from gateguard.platform.energy_data import samples
        from gateguard.platform.power_policy import task_candidate
        task_execute = load_task_lab().execute
        dataset,task = sys.argv[2:]
        with attached([]) as channel:
            print(json.dumps(task_execute(samples(dataset),task_candidate(dataset,task)["rules"],channel)))
    elif sys.argv[1] in ("--platform", "--public"):
        with attached(sys.argv[3:]) as channel:
            channel.token = os.environ.get("GG_POWER_TOKEN")
            platform_run(Path(sys.argv[2]), channel, sys.argv[1] == "--public")
    else:
        with attached([]) as channel:
            print(json.dumps(execute(Path(sys.argv[1]), channel)))
