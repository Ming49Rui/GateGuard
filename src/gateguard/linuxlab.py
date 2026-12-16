"""Isolated Linux acceptance run: real LSM checks and a fresh Btrfs image.

The supervisor remains alive while its ordinary-user worker is protected.
This is an integration experiment with synthetic electrical input, not a
production service installer or automatic permission/snapshot approval.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import select
import shutil
import stat
import subprocess
import sys
import time
import uuid

from .contracts import checked, Incident
from .contracts.io import digest, write_json, write_jsonl
from .contracts.recovery import validate_recovery_context
from .gateway import Gateway, utc_now
from .guard import Guard
from .policy import Policy

FILES = {"config": "device.json", "telemetry": "readings.jsonl",
         "logs": "collector.log", "reports": "prebuilt_test.txt"}


def command(*args):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True,
                          text=True, timeout=40).stdout.strip()


def cgroup_id(path):
    import ctypes
    class Handle(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("kind", ctypes.c_int),
                    ("data", ctypes.c_ubyte * 128)]
    h = Handle(); h.size = 128; mount = ctypes.c_int()
    libc = ctypes.CDLL(None, use_errno=True)
    rc = libc.name_to_handle_at(-100, os.fsencode(path), ctypes.byref(h), ctypes.byref(mount), 0)
    if rc or h.size < 8:
        raise RuntimeError("Cannot read full 64-bit kernfs cgroup ID")
    return int.from_bytes(bytes(h.data[:8]), sys.byteorder)


def subvol_id(path):
    return int(command("btrfs", "inspect-internal", "rootid", path))


def mount_info(path):
    # findmnt queries the kernel mount table, never invents a Btrfs identity.
    data = json.loads(command("findmnt", "-J", "-T", path, "-o", "ID,FSTYPE,TARGET"))["filesystems"][0]
    if data["fstype"] != "btrfs":
        raise RuntimeError("Acceptance requires a real Btrfs mount")
    return int(data["id"])


def files_truth(live):
    facts = {}
    for rid, filename in FILES.items():
        p = live / rid / filename; st = p.stat()
        facts[f"{rid}/{filename}"] = {"sha256": digest(p.read_bytes()), "size": st.st_size,
            "mode": stat.S_IMODE(st.st_mode), "uid": st.st_uid, "gid": st.st_gid,
            "inode": st.st_ino}
    return facts


def records(live):
    return [json.loads(line) for line in (live / "telemetry/readings.jsonl").read_text().splitlines() if line]


class SamplingJournal:
    """Keep confirmed readings outside the worker's writable tree for this session."""
    def __init__(self, root):
        self.file = root / "telemetry/readings.jsonl"
        self.raw = self.file.read_bytes()
        self.rows = records(root)
        self.ids = {r["record_id"] for r in self.rows}
        if not self.rows or len(self.ids) != len(self.rows) or not self.raw.endswith(b"\n"):
            raise ValueError("invalid initial sampling journal")

    def fault(self):
        if not stat.S_ISREG(self.file.lstat().st_mode):
            raise RuntimeError("refuse non-regular telemetry file")
        actual = self.file.read_bytes()
        if actual == self.raw:
            return None
        return {"expected": digest(self.raw), "actual": digest(actual),
                "confirmed": len(self.rows), "detected_at": utc_now()}

    def confirm(self, rows):
        ids = {r["record_id"] for r in rows}
        if not rows or len(ids) != len(rows) or ids & self.ids:
            raise ValueError("duplicate or empty sample")
        suffix = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()
        if self.file.read_bytes() != self.raw + suffix:
            return False
        self.raw += suffix
        self.rows.extend(rows)
        self.ids.update(ids)
        return True

    def replay(self):
        prefix = self.file.read_bytes()
        if not self.raw.startswith(prefix) or not prefix.endswith(b"\n"):
            raise RuntimeError("snapshot differs from confirmed sample prefix")
        with self.file.open("ab") as out:
            out.write(self.raw[len(prefix):])
            out.flush()
            os.fsync(out.fileno())
        if self.fault():
            raise RuntimeError("telemetry replay failed verification")


def choose_point(points, journal, run_id, manifest_root):
    rejected = []
    for path, snap, truth in sorted(points, key=lambda p: p[1]["business_sequence"], reverse=True):
        try:
            checked("Snapshot", snap)
            if (snap["run_id"] == run_id and snap["service_id"] == "collector"
                    and snap["kind"] in ("baseline", "periodic") and snap["trust_status"] == "approved"
                    and subvol_id(path) == snap["subvol_id"]
                    and command("btrfs", "property", "get", "-ts", path, "ro").strip() == "ro=true"
                    and digest((manifest_root / snap["manifest_ref"]["path"]).read_bytes()) == snap["manifest_hash"]
                    and files_truth(path) == truth
                    and records(path) == journal.rows[:snap["business_sequence"]]
                    and journal.raw.startswith((path/"telemetry/readings.jsonl").read_bytes())):
                return path, snap, truth, rejected
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
        rejected.append(snap["snapshot_id"])
    raise RuntimeError("no trustworthy recovery point; live tree not replaced")


def worker(live, cg, uid, gid):
    # Imports happen before dropping privileges; no shell or arbitrary code input.
    live, cg = Path(live), Path(cg)
    (cg / "cgroup.procs").write_text(str(os.getpid()))
    os.setgroups([]); os.setgid(int(gid)); os.setuid(int(uid))
    gateway = Gateway(live)
    # Hold descriptors opened before policy installation to exercise checks
    # that cannot be provided by file_open alone. A restarted generation may
    # already be protected, so unavailable pre-open probes remain explicit.
    held = {}
    for name, path, flags in (("held_write", gateway.config_path, os.O_WRONLY | os.O_APPEND),
                              ("held_read", live / "reports" / FILES["reports"], os.O_RDONLY)):
        try:
            held[name] = os.open(path, flags)
        except OSError:
            pass
    print(json.dumps({"ready": True, "pid": os.getpid(), "uid": os.getuid(),
        "comm": Path("/proc/self/comm").read_text().strip(), "exe": os.readlink("/proc/self/exe")}), flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        trace = None
        try:
            op = request["op"]
            if op == "sample":
                result = gateway.sample_once()
            elif op == "held_write":
                trace = {"path": os.readlink(f"/proc/self/fd/{held[op]}"), "operation": "write", "pid": os.getpid(), "uid": os.getuid(), "ts": utc_now(), "monotonic_ns": time.monotonic_ns(), "return_value": None}
                result = os.write(held[op], b" \n")
                trace["return_value"] = result
            elif op == "held_read":
                os.lseek(held[op], 0, 0)
                trace = {"path": os.readlink(f"/proc/self/fd/{held[op]}"), "operation": "read", "pid": os.getpid(), "uid": os.getuid(), "ts": utc_now(), "monotonic_ns": time.monotonic_ns(), "return_value": None}
                data = os.read(held[op], 32)
                trace["return_value"] = len(data)
                result = data.decode()
            elif op in ("read", "write"):
                rid = request["resource"]
                if rid not in FILES:
                    raise ValueError("unregistered resource")
                p = live / rid / FILES[rid]
                trace = {"path": str(p), "operation": op, "pid": os.getpid(), "uid": os.getuid(),
                    "ts": utc_now(), "monotonic_ns": time.monotonic_ns(), "return_value": None}
                if op == "read":
                    fd = os.open(p, os.O_RDONLY)
                    try:
                        data = os.read(fd, 65536)
                        trace["return_value"] = len(data)
                        result = data[:80].decode("utf-8", errors="replace")
                    finally:
                        os.close(fd)
                else:
                    payload = " \n"
                    if rid == "telemetry":
                        payload = json.dumps({"schema_version": "3.1", "record_id": "probe-" + uuid.uuid4().hex,
                            "source_time": utc_now(), "device_id": "meter-01", "voltage_v": 220.0,
                            "current_a": 1.0, "active_power_kw": .22, "quality": "valid", "source_type": "synthetic"}) + "\n"
                    elif rid == "logs":
                        payload = json.dumps({"ts": utc_now(), "event": "normal-driver-probe"}) + "\n"
                    fd = os.open(p, os.O_WRONLY | os.O_APPEND)
                    try:
                        result = os.write(fd, payload.encode())
                        trace["return_value"] = result
                    finally:
                        os.close(fd)
            else:
                raise ValueError("unsupported worker operation")
            print(json.dumps({"result": "success", "errno": 0, "value": result, "trace": trace}), flush=True)
        except Exception as exc:
            print(json.dumps({"result": "failed", "errno": getattr(exc, "errno", None),
                              "error": str(exc), "trace": trace}), flush=True)


class Worker:
    def __init__(self, live, cg, uid, gid):
        self.p = subprocess.Popen([sys.executable, "-m", __name__, "worker", str(live), str(cg), str(uid), str(gid)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.ready = self.read()
        if not self.ready.get("ready") or self.ready.get("uid") != uid:
            raise RuntimeError("ordinary worker did not start")

    def read(self):
        if not select.select([self.p.stdout], [], [], 15)[0]:
            raise TimeoutError("worker response timeout")
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("worker exited unexpectedly")
        return json.loads(line)

    def call(self, op, resource=None):
        self.p.stdin.write(json.dumps({"op": op, "resource": resource}) + "\n")
        self.p.stdin.flush()
        return self.read()

    def stop(self):
        if self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.p.kill(); self.p.wait(timeout=5)
        self.p.stdin.close(); self.p.stdout.close()


class Lab:
    def __init__(self, output, uid, gid, reviewer, *, live_seconds=0, pace=0, stream=False):
        self.root = Path(output).expanduser().resolve()
        if self.root.exists():
            raise FileExistsError("Use a new directory; existing runs are never overwritten")
        if uid <= 0 or gid < 0 or not reviewer.strip():
            raise ValueError("Specify a non-root worker UID and the lab operator name")
        self.uid, self.gid, self.reviewer = uid, gid, reviewer
        self.run_id = "linux-" + uuid.uuid4().hex[:12]
        self.mount = self.root / "sandbox"
        self.live = self.mount / "live"
        self.run = self.root / "run"
        self.cg = Path("/sys/fs/cgroup") / ("gg-" + uuid.uuid4().hex[:10])
        self.guard = Guard(); self.process = None; self.mounted = False
        self.events, self.decisions, self.outcomes, self.audit_rows = [], [], [], []
        self.lost = 0
        self._cases = None
        self.session_state = "completed"
        if not 0 <= live_seconds <= 3600 or not 0 <= pace <= 2:
            raise ValueError("live_seconds must be 0..3600; pace must be 0..2")
        self.live_seconds = live_seconds
        from .live import Publisher
        self.publisher = Publisher(self, pace, stream) if live_seconds else None

    def publish(self, phase, message, **kwargs):
        if self.publisher:
            if getattr(self, "recovery_summary", {}).get("state") == "detected":
                kwargs["delay"] = False
            self.publisher.emit(phase, message, **kwargs)

    def save(self, name, data):
        path = self.run / name
        write_json(path, data)
        return {"id": name, "version": "1", "path": name, "sha256": digest(path.read_bytes())}

    def prepare(self):
        if platform.system() != "Linux" or os.geteuid() != 0:
            raise RuntimeError("linux acceptance requires Linux root (sudo)")
        for tool in ("btrfs", "mkfs.btrfs", "mount", "umount", "findmnt"):
            if not shutil.which(tool):
                raise RuntimeError("missing tool: " + tool)
        self.root.mkdir(parents=True, mode=0o755); self.run.mkdir()
        self.mount.mkdir()
        image = self.root / "sandbox.btrfs"
        with image.open("xb") as f:
            f.truncate(512 * 1024 * 1024)
        image.chmod(0o600)
        command("mkfs.btrfs", "-q", image)
        command("mount", "-o", "loop", image, self.mount); self.mounted = True
        command("btrfs", "subvolume", "create", self.live)
        Gateway(self.live).prepare_layout()
        for p in [self.live, *self.live.rglob("*")]:
            os.chown(p, self.uid, self.gid)
            p.chmod(0o755 if p.is_dir() else 0o644)
        self.cg.mkdir()  # always a unique leaf, never a user/system cgroup
        self.boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        self.cid = cgroup_id(self.cg)
        self.caps = self.guard.capabilities()
        self.save("capabilities.json", self.caps)
        source = Path(__file__).resolve().parents[2] / "schemas/specs/collector-v2"
        if not source.is_dir():
            raise RuntimeError("run from the source distribution with schemas/")
        for folder in ("specs", "basis"):
            shutil.copytree(source / folder, self.run / folder)
        self.refs = json.loads((source / "spec_refs.json").read_text())
        shutil.copytree(Path(__file__).resolve().parent, self.run / "source/gateguard",
            ignore=shutil.ignore_patterns("__pycache__", "*.o", "*.skel.h", "vmlinux.h", ".install_state*", "guard_daemon", "guard_loader", "guard_loader_bundle", "collector_loader"))

    def bind_install(self, generation):
        self.process = Worker(self.live, self.cg, self.uid, self.gid)
        self.instance = f"{self.run_id}:instance:{generation}"
        self.target = {"service_id": "collector", "instance_id": self.instance,
            "cgroup_path": str(self.cg), "cgroup_id": self.cid, "pid": self.process.p.pid,
            "launch_info": {"launcher": "gateguard-linux-lab", "live_root": str(self.live), "evidence_kind": "real"}}
        checked("TargetSpec", self.target)
        mid = mount_info(self.live); st = self.live.stat()
        def obj(path):
            s = path.stat()
            return {"mount_id": mid, "device_major": os.major(s.st_dev), "device_minor": os.minor(s.st_dev), "inode": s.st_ino}
        bindings = {"schema_version": "3.1", "contract_version": "B-install-1", "evidence_kind": "real",
            "binding_id": f"{self.run_id}:binding:{generation}", "generation": generation,
            "registered_at": utc_now(), "registrar_id": "linux-lab-supervisor", "host_boot_id": self.boot_id,
            "target": self.target, "mount": {"live_root": str(self.live), "mount_id": mid, "fs_type": "btrfs",
                "device_major": os.major(st.st_dev), "device_minor": os.minor(st.st_dev), "btrfs_subvol_id": subvol_id(self.live)},
            "subject_catalog_ref": self.refs["subject_catalog"], "resource_catalog_ref": self.refs["resource_catalog"],
            "subjects": [{"subject_id": "collector", "service_id": "collector", "instance_id": self.instance, "cgroup_id": self.cid}],
            "resources": [{"resource_id": r, "root_relative_path": r, "object": obj(self.live / r),
                "files": [{"relative_path": f, "object": obj(self.live / r / f)}]} for r, f in FILES.items()], "evidence_refs": []}
        if generation == 1:
            self.profile = {"schema_version": "3.1", "profile_id": self.run_id + ":lab-policy", "version": "lab-policy-1",
                "service_id": "collector", "status": "approved", "approval": {"status": "approved", "reviewer": self.reviewer,
                    "reviewed_at": utc_now()}, "backend_requirements": {"backend": "bpf_lsm", "fixture_only": False,
                    "map_abi_version": 1, "subject_catalog_ref": self.refs["subject_catalog"], "resource_catalog_ref": self.refs["resource_catalog"]},
                "scope": {"subjects": ["collector"], "resources": list(FILES), "actions": ["read", "write"]},
                "rules": [], "validation_report": {"notes": "Explicit operator-approved isolated acceptance policy, not a learned production policy."}}
            for r, actions in (("config", ["read"]), ("telemetry", ["read", "write"]), ("logs", ["write"])):
                self.profile["rules"].append({"rule_id": "lab:" + r, "subject_id": "collector", "resource": {"resource_id": r,
                    "logical_root": r, "relative_path": FILES[r], "match": "exact", "recursive": False, "max_depth": 0},
                    "actions": actions, "effect": "allow", "review_status": "approved", "sources": [{"kind": "operator_lab_policy"}],
                    "support_count": 1, "validation": {"fixture_only": False, "support_kind": "one explicit manual lab authorization, not learned event count"}})
            self.save("profile.json", self.profile)
        bundle = Policy.compile(self.profile, self.caps, bindings).to_dict()
        receipt = self.guard.install(self.guard.prepare_install(bundle, bindings, self.caps)).to_dict()
        if not receipt["installed"] or not receipt["runtime_verified"]:
            raise RuntimeError("kernel installation failed: " + json.dumps(receipt))
        self.save(f"bindings-{generation}.json", bindings)
        self.save(f"bundle-{generation}.json", bundle)
        self.save(f"install-{generation}.json", receipt)
        self.save(f"target-{generation}.json", self.target)
        self.bindings, self.bundle = bindings, bundle
        self.publish("installed", f"第 {generation} 代规则已安装；业务命令尚未开始")
        return receipt

    def operation(self, op, resource=None, label="case"):
        operation_id = f"{self.run_id}:op:{len(self.outcomes)}"
        began_ns = time.monotonic_ns()
        result = self.process.call(op, resource)
        rows, lost = self.guard.audit(); self.lost = max(self.lost, lost)
        self.outcomes.append({"schema_version": "3.1", "run_id": self.run_id, "operation_id": operation_id,
            "service_id": "collector", "instance_id": self.instance, "ts": utc_now(), "result": result["result"],
            "errno": result["errno"], "return_value": None, "evidence_refs": []})
        for row in rows:
            correlated_id = operation_id if row["ts_ns"] >= began_ns else None
            row.update(operation_id=correlated_id, label=label if correlated_id else "uncorrelated-before-operation", instance_id=self.instance)
            self.audit_rows.append(row)
            rid = next((r for r in FILES if row["path"].startswith(str(self.live / r) + "/")), None)
            path = row["path"] or None
            if not path:
                for r, f in FILES.items():
                    s = (self.live / r / f).stat()
                    # Kernel dev_t uses 20 minor bits, unlike userspace st_dev.
                    if s.st_ino == row["ino"] and (os.major(s.st_dev) << 20 | os.minor(s.st_dev)) == row["dev"]:
                        rid, path = r, str(self.live / r / f); break
            event_id = f"{self.run_id}:event:{len(self.events)}"
            action = "write" if row["action"] else "read"
            event = {"schema_version": "3.1", "event_id": event_id, "run_id": self.run_id,
                "service_id": "collector", "instance_id": self.instance, "operation_id": correlated_id,
                "ts": utc_now(), "monotonic_ns": row["ts_ns"], "clock_id": "CLOCK_MONOTONIC",
                "pid": row["tid"], "tgid": row["pid"], "starttime": None, "cgroup_id": row["cgroup_id"],
                "comm": self.process.ready.get("comm"), "exe": self.process.ready.get("exe"), "syscall": None, "path": path, "target_path": None,
                "flags": None, "operation": action, "result": "unknown", "errno": None, "source": "bpf_lsm",
                "resource_id": rid, "target_resource_id": None, "policy_version": row["policy_version"], "evidence_kind": "real"}
            self.events.append(checked("Event", event))
            verdict = "deny" if row["denied"] and row["enforced"] else "would_deny" if row["denied"] else "allow"
            self.decisions.append(checked("Decision", {"schema_version": "3.1", "decision_id": event_id + ":decision",
                "event_id": event_id, "operation_id": correlated_id, "run_id": self.run_id, "backend": "bpf_lsm",
                "requested_action": action, "verdict": verdict, "enforced": bool(row["enforced"]),
                "reason": "Kernel file_open" if row["hook"] == 0 else "Kernel file_permission; trusted path checked at each read/write",
                "rule_id": None, "policy_version": row["policy_version"]}))
        if self.publisher:
            if op == "sample" and result["result"] == "success":
                self.publisher.telemetry.extend(result["value"])
                self.publisher.sampling_total += len(result["value"])
                self.publisher.health = Gateway(self.live).health().as_dict()
            descriptions = {"sample": "产生新的采集记录", "write": "尝试写入", "read": "尝试读取",
                "held_write": "尝试通过已打开文件写入", "held_read": "尝试通过已打开文件读取"}
            denied = any(a["enforced"] and a["denied"] for a in rows)
            message = descriptions.get(op, op) + (f" {resource}" if resource else "")
            message += "：已被内核拦截" if denied else "：" + ("成功" if result["result"] == "success" else "失败")
            self.publish("sampling" if op == "sample" else "access", message)
        return result, rows

    def freeze(self, value):
        (self.cg / "cgroup.freeze").write_text(str(int(value)))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if f"frozen {int(value)}" in (self.cg / "cgroup.events").read_text():
                return
            time.sleep(.01)
        raise TimeoutError("cgroup freeze state not confirmed")

    def execute(self):
        self.prepare()
        self.publish("prepared", "独立 Btrfs 实验区已建立，准备登记采集进程")
        print("[1/5] fresh Btrfs sandbox ready", flush=True)
        self.bind_install(1)
        original_config = (self.live / "config/device.json").read_bytes()
        original_report = (self.live / "reports/prebuilt_test.txt").read_bytes()
        cases = []
        tests = [("read", "config", True), ("write", "config", False), ("read", "telemetry", True),
                 ("write", "logs", True), ("read", "logs", False), ("read", "reports", False), ("write", "reports", False),
                 ("held_write", "config", False), ("held_read", "reports", False)]
        for mode in ("permissive", "enforcing"):
            self.before_cases(mode)
            self.guard.set_mode(mode)
            self.publish(mode, "控制组：记录但不阻断" if mode == "permissive" else "已启用真实内核限权")
            for op, rid, allowed in tests:
                before = (self.live / rid / FILES[rid]).read_bytes()
                result, audit = self.operation(op, rid, mode)
                expect_success = mode == "permissive" or allowed
                matching = [a for a in audit if a["action"] == (op in ("write", "held_write")) and a["pid"] == self.process.p.pid]
                verdict_ok = any(bool(a["denied"]) != allowed and bool(a["enforced"]) == (mode == "enforcing") for a in matching)
                unchanged = before == (self.live / rid / FILES[rid]).read_bytes()
                ok = (result["result"] == "success") == expect_success and verdict_ok
                if not expect_success:
                    ok = ok and result["errno"] == 1 and unchanged
                cases.append({"mode": mode, "operation": op, "resource": rid, "expected_allow": allowed,
                    "passed": ok, "outcome": result, "kernel_audit_records": len(matching), "unchanged": unchanged})
                self.on_case(op, rid, result, audit)
            self.after_cases(mode)
            (self.live / "config/device.json").write_bytes(original_config)
            (self.live / "reports/prebuilt_test.txt").write_bytes(original_report)
        print(f"[2/5] real control/enforcing cases: {sum(c['passed'] for c in cases)}/{len(cases)}", flush=True)
        for _ in range(2):
            if self.operation("sample", label="normal-sampling")[0]["result"] != "success":
                raise RuntimeError("protected normal sampling failed")
        self.freeze(True)
        baseline = self.mount / "baseline"
        try:
            command("btrfs", "subvolume", "snapshot", "-r", self.live, baseline)
            baseline_truth = files_truth(baseline)
            baseline_records = records(baseline)
            snap_time = utc_now()
            manifest_ref = self.save("evidence/snapshot-manifest.json", baseline_truth)
            readonly = "ro=true" in command("btrfs", "property", "get", "-ts", baseline, "ro")
            self.snapshot = {"schema_version": "3.1", "contract_version": "B-recovery-1", "evidence_kind": "real",
                "snapshot_id": self.run_id + ":baseline", "run_id": self.run_id, "service_id": "collector", "kind": "baseline",
                "created_at": snap_time, "subvol_id": subvol_id(baseline), "readonly": readonly, "trust_status": "approved",
                "approval": {"status": "approved", "reviewer": self.reviewer, "reviewed_at": utc_now()},
                "manifest_hash": manifest_ref["sha256"], "manifest_ref": manifest_ref, "business_sequence": len(baseline_records)}
            self.save("snapshot.json", checked("Snapshot", self.snapshot))
        finally:
            self.freeze(False)
        self.save("initial_files.json", baseline_truth)
        self.publish("baseline", "已建立并检查只读恢复快照")
        self.journal = SamplingJournal(self.live)
        points = [(baseline, self.snapshot, baseline_truth)]
        if self.journal.rows != baseline_records or not self.confirm_sample():
            raise RuntimeError("unexpected data before periodic snapshot")
        self.freeze(True)
        try:
            periodic = self.mount / "periodic"
            command("btrfs", "subvolume", "snapshot", "-r", self.live, periodic)
            truth = files_truth(periodic)
            if any(truth[k] != baseline_truth[k] for k in ("config/device.json", "reports/prebuilt_test.txt")):
                raise RuntimeError("protected files changed before periodic checkpoint")
            if records(periodic) != self.journal.rows:
                raise RuntimeError("checkpoint includes unconfirmed readings")
            ref = self.save("evidence/periodic-manifest.json", truth)
            now = utc_now()
            self.snapshot = dict(self.snapshot, kind="periodic", snapshot_id=self.run_id+":periodic",
                                 subvol_id=subvol_id(periodic), created_at=now,
                                 approval=dict(self.snapshot["approval"], reviewed_at=now),
                                 readonly=command("btrfs", "property", "get", "-ts", periodic, "ro").strip()=="ro=true",
                                 manifest_hash=ref["sha256"], manifest_ref=ref,
                                 business_sequence=len(self.journal.rows))
            self.save("snapshot.json", checked("Snapshot", self.snapshot))
            points.append((periodic, self.snapshot, truth))
            self.save("evidence/points.json", [s for _, s, _ in points])
        finally:
            self.freeze(False)
        self.recovery_summary = {"state": "watching", "points": 2}
        if self.confirm_sample() and self.before_recovery() is not False:
            # The button only injects an independent lab fault. Detection decides recovery.
            if not self.journal.fault():
                self.journal.file.write_text("invalid sample data\n")
        fault = self.journal.fault()
        if not fault:
            raise RuntimeError("no confirmed integrity failure, refusing rollback")
        start, started_at = time.monotonic_ns(), utc_now()
        self.save("evidence/integrity-failure.json", fault)
        before_records = self.journal.rows
        before_ref = self.save("evidence/legitimate-before.json", before_records)
        self.save("damage_files.json", files_truth(self.live))
        baseline, self.snapshot, baseline_truth, rejected = choose_point(points, self.journal, self.run_id, self.run)
        baseline_records = records(baseline)
        self.save("snapshot.json", self.snapshot)
        self.recovery_summary.update(state="detected", point=self.snapshot["kind"], rejected=len(rejected),
                                     confirmed=len(before_records), replayed=len(before_records)-len(baseline_records))
        self.publish("damaged", "采样文件与已确认记录不一致，已选择校验通过的只读快照", delay=False)
        incident = Incident({"schema_version": "3.1", "contract_version": "B-recovery-1", "evidence_kind": "real",
            "incident_id": self.run_id + ":incident", "run_id": self.run_id, "trigger_type": "health_failure", "trigger_event_id": None,
            "service_id": "collector", "instance_id": self.instance, "state": "detected", "created_at": started_at,
            "updated_at": started_at, "evidence_refs": [before_ref], "recovery_point_id": self.snapshot["snapshot_id"], "error": None, "history": []})
        def step(state, note):
            nonlocal incident
            incident = incident.transition(state, at=utc_now(), note=note)
            self.save("incident.json", incident.to_dict())
            self.publish(state, note, delay=False)
        step("isolating", "freeze dedicated worker cgroup")
        self.freeze(True); step("isolated", "kernel confirmed frozen=1")
        self.save("evidence/damaged.json", files_truth(self.live)); step("evidence_saved", "damage preserved")
        step("stopping", "stop all workers before switching subvolume")
        (self.cg / "cgroup.kill").write_text("1")
        self.freeze(False); self.process.stop()
        deadline = time.monotonic() + 5
        while "populated 0" not in (self.cg / "cgroup.events").read_text():
            if time.monotonic() > deadline:
                raise TimeoutError("old cgroup remains populated; recovery refused")
            time.sleep(.01)
        process_ref = self.save("evidence/process-stop.json", {"cgroup": str(self.cg), "events": (self.cg / "cgroup.events").read_text(),
            "old_pid": self.process.p.pid, "returncode": self.process.p.returncode, "supervisor_holds_no_worker_fds": True})
        step("stopped", "populated=0, old process reaped, pipes closed")
        old_binding, old_instance = self.bindings, self.instance
        step("recovering", "restore only this newly-created lab live tree")
        from .contracts.recovery import validate_recovery_point
        validate_recovery_point(self.snapshot, incident)
        self.live.rename(self.mount / "damaged")
        command("btrfs", "subvolume", "snapshot", baseline, self.live)
        restored_truth = files_truth(self.live)
        content_ok = all(restored_truth[p]["sha256"] == value["sha256"] for p, value in baseline_truth.items())
        metadata_ok = all(all(restored_truth[p][k] == value[k] for k in ("mode", "uid", "gid")) for p, value in baseline_truth.items())
        file_ref = self.save("evidence/restored-before-start.json", restored_truth)
        if not content_ok or not metadata_ok:
            raise RuntimeError("restored file or metadata check failed")
        self.journal.replay()
        self.save("evidence/replayed.json", files_truth(self.live))
        new_generation = old_binding["generation"] + 1
        self.bind_install(new_generation); self.guard.set_mode("enforcing")
        install_name = f"install-{new_generation}.json"
        install_ref = {"id": install_name, "version": "1", "path": install_name, "sha256": digest((self.run / install_name).read_bytes())}
        step("verifying", "new binding installed before issuing worker sample command")
        sample_result, _ = self.operation("sample", label="recovered-sampling")
        health = Gateway(self.live).health().as_dict()
        sample = sample_result.get("value", [None])[0] if sample_result["result"] == "success" else None
        if not sample or health["status"] != "healthy":
            raise RuntimeError("recovered worker did not produce a healthy new sample")
        healthy, observed = time.monotonic_ns(), utc_now()
        sample_ref = self.save("evidence/new-sample.json", sample)
        self.save("gateway-health.json", health)
        after_records = records(self.live); after_ref = self.save("evidence/legitimate-after.json", after_records)
        before_ids = {r["record_id"] for r in before_records}; after_ids = {r["record_id"] for r in after_records}
        if after_records[:len(before_records)] != before_records or len(after_ids) != len(after_records):
            raise RuntimeError("confirmed records changed during recovery")
        step("restored", "new instance produced a new sampling record under protection")
        def verification(detail, refs):
            return {"status": "passed", "detail": detail, "evidence_refs": refs}
        from datetime import datetime
        last_at, point_at = before_records[-1]["source_time"], baseline_records[-1]["source_time"]
        delta = datetime.fromisoformat(last_at.replace("Z", "+00:00")) - datetime.fromisoformat(point_at.replace("Z", "+00:00"))
        finish = time.monotonic_ns()
        report = {"schema_version": "3.1", "contract_version": "B-recovery-1", "evidence_kind": "real",
            "report_id": self.run_id + ":recovery", "run_id": self.run_id, "incident_id": incident["incident_id"],
            "recovery_point_id": self.snapshot["snapshot_id"], "service_id": "collector", "instance_id": old_instance,
            "recovered_instance_id": self.instance, "started_at": started_at, "finished_at": utc_now(),
            "file_checks": verification("All registered file hashes match readonly baseline before new sample", [manifest_ref, file_ref]),
            "metadata_checks": verification("Mode/uid/gid match baseline; xattrs and ACLs not measured", [manifest_ref, file_ref]),
            "process_checks": {"verification": verification("Old dedicated cgroup populated=0; worker reaped", [process_ref]), "populated": 0, "references_released": True},
            "protection_checks": {"verification": verification("New generation installed on real kernel before sampling", [install_ref]),
                "old_binding_id": old_binding["binding_id"], "new_binding_id": self.bindings["binding_id"], "old_generation": old_binding["generation"],
                "new_generation": new_generation, "policy_version": self.bundle["policy_version"], "install_receipt_ref": install_ref},
            "health_checks": {"verification": verification("New process produced a new synthetic-input sample", [sample_ref]),
                "instance_id": self.instance, "new_sample_ref": sample_ref, "new_sample_sequence": len(after_records), "observed_at": observed},
            "timing": {"clock_id": "CLOCK_MONOTONIC", "start_monotonic_ns": start, "finish_monotonic_ns": finish, "healthy_monotonic_ns": healthy},
            "loss_measurement": {"status": "measured", "method": "set difference of legitimate record_id before fault and after restore",
                "before_ref": before_ref, "after_ref": after_ref, "last_legitimate_at": last_at, "recovery_point_last_record_at": point_at},
            "rto_ms": (healthy-start)//1000000, "rpo_ms": delta.days*86400000 + delta.seconds*1000 + delta.microseconds//1000,
            "lost_legitimate_records": len(before_ids-after_ids), "lost_legitimate_bytes": None,
            "outcome": "restored", "runtime_verified": True, "unchecked_items": ["Legitimate byte loss, xattrs and ACLs not measured; electrical inputs are synthetic; lab approval only.", "RTO starts at detection and excludes UI pacing. RPO measures the snapshot gap before journal replay."], "error": None}
        checked("RecoveryReport", report)
        raw_incident = incident.to_dict()
        raw_incident["updated_at"] = report["finished_at"]
        incident = Incident(raw_incident)
        self.save("incident.json", incident.to_dict())
        validate_recovery_context(incident, self.snapshot, report)
        self.save("recovery_report.json", report)
        self.publish("recovered", "恢复通过核验，新进程已重新采样；即将验证恢复后的阻断")
        print(f"[4/5] restored, binding generation={new_generation}, lost records={report['lost_legitimate_records']}", flush=True)
        # Verify protection survives the restore, rather than only trusting receipt.
        check, audit = self.operation("write", "config", "post-recovery-deny")
        cases.append({"mode": "enforcing-after-recovery", "operation": "write", "resource": "config",
            "passed": check["errno"] == 1 and any(a["enforced"] and a["denied"] for a in audit), "outcome": check})
        if not cases[-1]["passed"]:
            raise RuntimeError("post-recovery protection check failed")
        self.recovery_summary.update(state="restored", rto_ms=report["rto_ms"],
                                     lost=report["lost_legitimate_records"], generation=new_generation)
        self.save("evidence/recovery-summary.json", self.recovery_summary)
        self._cases = cases
        deadline = time.monotonic() + self.live_seconds
        tick = 0
        while self.publisher and time.monotonic() < deadline:
            self.monitor_commands()
            result, _ = self.operation("sample", label="live-sampling")
            if result["result"] != "success":
                raise RuntimeError("live protected sampling failed")
            tick += 1
            if tick % 6 == 0 and self.guard.status()["mode"] == "enforcing":
                result, audit = self.operation("write", "config", "live-config-deny")
                if result.get("errno") != 1 or not any(a["enforced"] and a["denied"] for a in audit):
                    raise RuntimeError("live config write was not blocked")
            time.sleep(.8)
        if self.publisher:
            self.publish("finishing", "演示结束，正在停止业务和卸载实验保护", delay=False)
            after_records = records(self.live)
        return self.save_acceptance(cases, after_records)

    def save_acceptance(self, cases, after_records):
        self.save("cases.json", cases)
        self.save("final_files.json", files_truth(self.live)); self.save("telemetry-preview.json", after_records)
        write_jsonl(self.run / "events.jsonl", self.events); write_jsonl(self.run / "decisions.jsonl", self.decisions)
        write_jsonl(self.run / "outcomes.jsonl", self.outcomes); write_jsonl(self.run / "kernel-audit.jsonl", self.audit_rows)
        self.save("metadata.json", {"run_id": self.run_id, "target": self.target, "scenario_id": "real-linux-acceptance",
            "mode": "enforcing", "evidence_kind": "real", "input_kind": "synthetic", "clock_id": "CLOCK_MONOTONIC",
            "notes": "Acceptance evidence package for dashboard, not a train/test Dataset. Operator approval limited to this lab.",
            "collection_summary": {"event_count": len(self.events), "lost_count": self.lost, "uncorrelated_count": 0}})
        passed = all(c["passed"] for c in cases) and self.lost == 0
        self.save("acceptance.json", {"passed": passed, "cases_passed": sum(c["passed"] for c in cases), "cases_total": len(cases),
            "audit_lost": self.lost, "recovery": "restored", "runtime_scope": "isolated experiment, guard unloads when command exits"})
        print(f"[5/5] acceptance passed={passed}; evidence: {self.run}", flush=True)
        return passed

    def before_cases(self, mode):
        pass

    def on_case(self, op, resource, result, audit):
        pass

    def after_cases(self, mode):
        pass

    def confirm_sample(self):
        if self.journal.fault():
            return False
        result, _ = self.operation("sample", label="protected-journal-sampling")
        if result["result"] != "success":
            raise RuntimeError("protected journal sample failed")
        return self.journal.confirm(result["value"])

    def before_recovery(self):
        """Workflow subclasses can require an explicit operator recovery request."""

    def monitor_commands(self):
        """Workflow subclasses process fixed commands in the supervisor thread."""

    def close(self):
        # Only stop resources created by this Lab instance. Keep all disk images
        # and damaged subvolumes as evidence; never recursively delete a path.
        if self.cg.is_dir():
            try:
                (self.cg / "cgroup.freeze").write_text("0")
                (self.cg / "cgroup.kill").write_text("1")
            except OSError:
                pass
        if self.process:
            self.process.stop()
        self.guard.shutdown()
        if self.cg.is_dir():
            self.cg.rmdir()
        if self.mounted:
            command("umount", self.mount); self.mounted = False
        if self.run.is_dir():
            (self.run / "checksums.sha256").write_text("".join(
                f"{digest(p.read_bytes())}  {p.relative_to(self.run).as_posix()}\n"
                for p in sorted(self.run.rglob("*")) if p.is_file() and p.name != "checksums.sha256"), encoding="utf-8")
            self.publish("closed", "业务进程已停止，实验保护已卸载；保留本次记录", state=self.session_state, delay=False)


def run_lab(output, uid, gid, reviewer, **options):
    lab = Lab(output, uid, gid, reviewer, **options)
    try:
        return 0 if lab.execute() else 1
    except Exception as exc:
        lab.session_state = "failed"
        if lab.run.is_dir():
            lab.save("failure.json", {"error": type(exc).__name__, "message": str(exc), "runtime_verified": False})
        raise
    except KeyboardInterrupt:
        lab.session_state = "stopped"
        raise
    finally:
        lab.close()


if __name__ == "__main__":
    if len(sys.argv) == 6 and sys.argv[1] == "worker":
        worker(*sys.argv[2:])
    else:
        raise SystemExit("Use python -m gateguard lab run --help")
