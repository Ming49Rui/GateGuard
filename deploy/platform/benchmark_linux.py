"""Linux-only paired measurement, outside the long-running platform.
Run in a trusted, root-owned test copy with PYTHONPATH=src:deploy/platform.
Use python -BP deploy/platform/benchmark_linux.py --pairs 10.
"""
import argparse
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import pwd
import resource
import subprocess
import sys
import tempfile
import time
import uuid

# -P excludes the script directory. Resolve only this trusted test copy
# for the coordinator and its independently launched probe processes.
if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parents[1] / "src")]

import power_acceptance as lab
from gateguard.power import PUBLIC_HASH, PUBLIC_FILE, VALUES, replay, worker

CLOCK = time.perf_counter_ns
SOURCE = Path(__file__).resolve().parents[2] / "data/public" / PUBLIC_FILE
READS = 100
resident = None


def daemon_ns():
    return int(Path(f"/proc/{resident.pid}/schedstat").read_text().split()[0]) if resident else 0


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


@contextmanager
def plain_group():
    path = Path("/sys/fs/cgroup") / ("gg-bench-" + uuid.uuid4().hex)
    path.mkdir()
    try:
        yield path, None
    finally:
        path.rmdir()


def child(role, root, cg, port, count, protected):
    user = pwd.getpwnam("nobody")
    (cg/"cgroup.procs").write_text(str(os.getpid()))
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    probe = lab.POLICY[role][1]
    try:
        with (root/probe/lab.FILES[probe]).open("rb"):
            blocked = False
    except PermissionError:
        blocked = True
    check(blocked == protected, "negative control or denial mismatch")
    worker(role, root, port, count, pipeline=True)
    if role == "collector":
        # Same path, same bytes. Exclude setup, IPC and JSON decoding.
        path = str(root/"config/device.json")
        times = []
        for _ in range(READS):
            start = CLOCK()
            fd = os.open(path, os.O_RDONLY)
            try:
                chunk = os.read(fd, 128)
            finally:
                os.close(fd)
            times.append(CLOCK()-start)
            check(len(chunk) == 128, "short config read")
        print(json.dumps(times), flush=True)


@contextmanager
def launch(role, root, cg, cmd, protected):
    port = cmd[cmd.index("--port")+1]
    count = cmd[cmd.index("--count")+1]
    args = [sys.executable, "-BP", __file__, "--child", role, str(root), str(cg),
            port, count, str(int(protected))]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def rss(pid):
    status = Path(f"/proc/{pid}/status").read_text().splitlines()
    return int(next(line for line in status if line.startswith("VmRSS:")).split()[1])


def cpu():
    usage = [resource.getrusage(who) for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)]
    return sum(r.ru_utime+r.ru_stime for r in usage)*1000


def measure(root, commands, count, protected, row):
    files = {k: root/k/v for k, v in lab.FILES.items()}
    for path in files.values():
        os.chown(path, pwd.getpwnam("nobody").pw_uid, -1)
        path.chmod(0o600)
    with ExitStack() as stack:
        start = CLOCK()
        shared = resident if protected else None
        if shared:
            targets, guards = lab.bind_shared(stack, shared, root, files)
            row["epoch"] = shared.epoch
        else:
            targets = {k: stack.enter_context(lab.isolated() if protected else plain_group()) for k in commands}
            guards = {k: lab.install(k, root, files, *targets[k]) for k in commands} if protected else {}
        daemons = {d.pid:d for _,d in targets.values() if d}
        installed = CLOCK()
        row["setup_ns"] = installed-start
        workers = {k: stack.enter_context(launch(k, root, targets[k][0], cmd, protected))
                   for k, cmd in commands.items()}
        stats = {k: dict(events=0, denied=[], allowed={}) for k in workers}
        for proc in workers.values():
            lab.receive(proc, "ready")

        def send(k, value):
            check(all(not daemon or daemon.poll() is None for _,daemon in targets.values()), "guard exited")
            print(value, file=workers[k].stdin, flush=True)

        def drain():
            if shared:
                return lab.drain_shared(shared, guards, workers, files, stats)
            for k in guards:
                lab.audit_batch(k, guards[k], workers[k], files, stats[k])

        drain()
        batch = []
        started = previous = CLOCK()
        row["workers_ready_ns"] = started-installed
        send("collector", 8)
        for end in range(8, count+1, 8):
            lab.receive(workers["collector"], end)
            if end < count:
                send("collector", end+8)
            elif shared:
                begin_swap = CLOCK()
                lab.seal_collection(shared, root, files, guards)
                row.update(seal_ns=CLOCK()-begin_swap, final_epoch=shared.epoch)
            for k in ("analyzer","reporter"):
                send(k, end)
                lab.receive(workers[k], end)
            drain()
            now = CLOCK()
            batch.append(now-previous)
            previous = now
        row.update(pipeline_ns=previous-started, batch_ns=batch,
                   worker_rss_kib=sum(rss(p.pid) for p in workers.values()),
                   guard_rss_kib=sum(rss(pid) for pid in daemons),
                   supervisor_rss_kib=rss(os.getpid()))
        for k in workers:
            send(k, "finish")
        for proc in workers.values():
            check(proc.wait(timeout=10)==0, "worker failure")
        row["read_ns"] = json.loads(workers["collector"].stdout.readline())
        check(len(row["read_ns"]) == READS, "missing microbenchmark")
        drain()
        if protected:
            for k, st in stats.items():
                check(set(st["allowed"]) == set(lab.POLICY[k][0]), "missing allowed operation")
            row.update(audit_events=sum(s["events"] for s in stats.values()),
                       blocked=sum(len(s["denied"]) for s in stats.values()), lost=0)
        row["worker_exit_ns"] = CLOCK()-previous
        daemon_cpu = {}
        for role, (_, daemon) in (() if shared else targets.items()):
            if daemon:
                stat = Path(f"/proc/{daemon.pid}/stat").read_text().split()
                daemon_cpu[role] = 1000*(int(stat[13])+int(stat[14]))/os.sysconf("SC_CLK_TCK")
        row["daemon_cpu_ms"] = daemon_cpu
        closing = CLOCK()
    row["cleanup_ns"] = CLOCK()-closing
    return {k:p.pid for k,p in workers.items()}


def trial(protected, pair, order, source, fault=None):
    row = dict(pair=pair, order=order, protected=protected, disconnect_at=fault)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="gg-perf-") as work:
        os.chmod(work,0o711)
        root = Path(work)/"run"
        guard_start = daemon_ns()
        initial_cpu, t0 = cpu(), CLOCK()
        result = replay(SOURCE, root, fault, run_pipeline=lambda *args: measure(*args, protected, row))
        row.update(wall_ns=CLOCK()-t0, cpu_ms=round(cpu()-initial_cpu,3))
        if resident and protected:
            resident_ms = (daemon_ns()-guard_start)/1e6
            row["daemon_cpu_ms"] = {"shared":resident_ms}
            row["cpu_ms"] += resident_ms
        actual = [json.loads(line) for line in (root/"telemetry/readings.jsonl").read_bytes().splitlines()]
        check(len(actual)==len(source)==96 and len({r["record_id"] for r in actual})==96, "missing or duplicate")
        check(all(a[k]==b[k] for a,b in zip(source,actual,strict=True)
                  for k in ("device_id","source_time","source_type","quality",*VALUES)), "replay changed")
        check(result["demand"] == dict(energy_kwh=56.5076, peak_kw=5.1257, peak_at="10:30",
                                      high_periods=5, longest_minutes=180, high_now=False), "summary mismatch")
        report = (root/"reports/summary.txt").read_bytes()
        check(b"56.5076 kWh" in report and b"5.1257 kW" in report, "report mismatch")
        retries = [r["index"] for r in map(json.loads,(root/"logs/collector.log").read_bytes().splitlines())
                   if r["event"]=="retry"]
        check(retries == ([] if fault is None else [fault]), "unexpected retry")
        row.update(samples=len(actual), retries=len(retries), report_sha256=hashlib.sha256(report).hexdigest())
    return row


def main(pairs, cold=None):
    check(os.geteuid()==0 and sys.platform=="linux", "Linux test VM root required")
    check(2<=pairs<=50 and pairs%2==0, "choose an even number of pairs between 2 and 50")
    os.environ.pop("GG_POWER_PACED",None)
    os.umask(0o022)
    raw = SOURCE.read_bytes()
    check(hashlib.sha256(raw).hexdigest()==PUBLIC_HASH, "source hash mismatch")
    rows = list(map(json.loads,raw.splitlines()))
    print(json.dumps(dict(cold=cold, kernel=platform.release(), python=platform.python_version(), cpus=os.cpu_count(),
                          mem_kib=int(Path("/proc/meminfo").read_text().split()[1]), pairs=pairs,
                          source_sha256=PUBLIC_HASH, utc=time.strftime("%FT%TZ",time.gmtime()))),flush=True)
    # Pair 0 warms both paths. Fault runs are separate from timing samples.
    for pair in range(pairs+1):
        for order, protected in enumerate((False,True) if pair%2 else (True,False)):
            print(json.dumps(trial(protected,pair,order,rows)),flush=True)
    for fault in (0,12,47,95):
        print(json.dumps(trial(True,-1,0,rows,fault)),flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        role, root, cg, port, count, flag = sys.argv[2:]
        child(role, Path(root), Path(cg), int(port), int(count), bool(int(flag)))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--pairs",type=int,default=10)
        parser.add_argument("--shared", action="store_true")
        args = parser.parse_args()
        if args.shared:
            start = CLOCK()
            with lab.attached([]) as resident:
                cold = dict(wall_ms=(CLOCK()-start)/1e6, daemon_ms=daemon_ns()/1e6, pid=resident.pid)
                main(args.pairs, cold)
        else:
            main(args.pairs)
