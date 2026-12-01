#!/usr/bin/env python3
"""A 板块 Guard 验收脚本（在 Linux 上以 root 运行）。

覆盖：安装、热更新、模式切换、四资源裁决、read/write 双向、
      partial failure 不切换、O_TMPFILE / bind mount 边界。

用法：sudo PYTHONPATH=src python3 scripts/accept_guard.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from gateguard.contracts.install import seal_bundle
from gateguard.guard import Guard, GuardError

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def kernfs_id(path):
    import ctypes, struct
    libc = ctypes.CDLL("libc.so.6", use_errno=True)

    class FH(ctypes.Structure):
        _fields_ = [("handle_bytes", ctypes.c_uint), ("handle_type", ctypes.c_int),
                    ("f_handle", ctypes.c_ubyte * 64)]

    fh = FH(); fh.handle_bytes = 64; mid = ctypes.c_int()
    if libc.name_to_handle_at(-100, path.encode(), ctypes.byref(fh), ctypes.byref(mid), 0) != 0:
        return 0
    return struct.unpack_from("<I", bytes(fh.f_handle[:4]))[0]


def obj(p):
    st = os.stat(p)
    return {"mount_id": 1, "device_major": os.major(st.st_dev),
            "device_minor": os.minor(st.st_dev), "inode": st.st_ino}


def main():
    live = "/tmp/ggaccept"
    cgpath = "/sys/fs/cgroup/gg_accept"
    shutil.rmtree(live, ignore_errors=True)
    for r in ("config", "telemetry", "logs", "reports"):
        os.makedirs(os.path.join(live, r), exist_ok=True)
    open(f"{live}/config/device.json", "w").write('{"dev":1}')
    open(f"{live}/telemetry/readings.jsonl", "w").write("reading")
    open(f"{live}/logs/collector.log", "w").write("logline")
    open(f"{live}/reports/report.csv", "w").write("report")

    os.makedirs(cgpath, exist_ok=True)
    cgid = kernfs_id(cgpath)
    if cgid == 0:
        print("无法获取 cgroup kernfs id"); return 1

    g = Guard()
    caps = g.capabilities()
    caps["capability_id"] = "cap:accept"

    files = {"config": "device.json", "telemetry": "readings.jsonl",
             "logs": "collector.log", "reports": "report.csv"}
    resources = []
    for r, f in files.items():
        resources.append({
            "resource_id": r, "root_relative_path": r,
            "object": obj(os.path.join(live, r)),
            "files": [{"relative_path": f, "object": obj(os.path.join(live, r, f))}],
        })
    binds = {
        "schema_version": "3.1", "contract_version": "B-install-1", "evidence_kind": "real",
        "binding_id": "b:accept", "generation": 1,
        "registered_at": "2026-12-01T15:00:00Z", "registrar_id": "A",
        "host_boot_id": caps["host"]["boot_id"],
        "target": {"service_id": "collector", "instance_id": "i1",
                   "cgroup_path": cgpath, "cgroup_id": cgid, "pid": None,
                   "launch_info": {"launcher": "accept", "live_root": live,
                                   "evidence_kind": "real"}},
        "mount": {"live_root": live, "mount_id": 1, "fs_type": "btrfs",
                  "device_major": 8, "device_minor": 2, "btrfs_subvol_id": 256},
        "subject_catalog_ref": {"id": "s", "version": "1", "path": "specs/subject_catalog.json",
                                "sha256": hashlib.sha256(open("schemas/fixtures/install-v1/specs/subject_catalog.json", "rb").read()).hexdigest()},
        "resource_catalog_ref": {"id": "r", "version": "1", "path": "specs/resource_catalog.json",
                                 "sha256": hashlib.sha256(open("schemas/fixtures/install-v1/specs/resource_catalog.json", "rb").read()).hexdigest()},
        "subjects": [{"subject_id": "collector", "service_id": "collector",
                      "instance_id": "i1", "cgroup_id": cgid}],
        "resources": resources, "evidence_refs": [],
    }
    cb = json.dumps(caps, ensure_ascii=False, indent=1).encode()
    bb = json.dumps(binds, ensure_ascii=False, indent=1).encode()

    def mk(pv, rules):
        b = {
            "schema_version": "3.1", "contract_version": "B-install-1", "evidence_kind": "real",
            "bundle_id": "pending",
            "profile_ref": {"id": "p", "version": pv, "path": "profile.json",
                            "sha256": hashlib.sha256(open("schemas/fixtures/install-v1/profile.json", "rb").read()).hexdigest()},
            "policy_version": pv, "service_id": "collector", "instance_id": "i1",
            "capability_id": "cap:accept",
            "capabilities_ref": {"id": "cap:accept", "version": "B-install-1",
                                 "path": "c.json", "sha256": hashlib.sha256(cb).hexdigest()},
            "binding_id": "b:accept", "binding_generation": 1,
            "bindings_ref": {"id": "b:accept", "version": "1",
                             "path": "b.json", "sha256": hashlib.sha256(bb).hexdigest()},
            "backend": "bpf_lsm", "map_abi_version": 1,
            "scope": [{"subject_id": "collector", "resource_id": r} for r in files],
            "rules": rules, "diagnostics": [],
            "checksum": {"algorithm": "sha256",
                         "canonicalization": "gateguard-json-v1", "value": "0" * 64},
        }
        return seal_bundle(b)

    def probe(cmd):
        return subprocess.run(["bash", "-c", f"echo $$ > {cgpath}/cgroup.procs; {cmd}"],
                              capture_output=True).returncode

    epoch_before = g._load_state().get("install_epoch") or 0
    print(f"=== 1. 首次安装 p1（config 可读、logs 可写）；安装前 epoch={epoch_before} ===")
    p1 = g.prepare_install(mk("p1", [
        {"rule_id": "r1", "subject_id": "collector", "resource_id": "config",
         "action": 0, "relative_path": "device.json"},
        {"rule_id": "r4", "subject_id": "collector", "resource_id": "logs",
         "action": 1, "relative_path": "collector.log"}]), binds, caps)
    r1 = g.install(p1)
    check("install p1 installed", r1.installed, r1.reason)
    check("p1 install_epoch 递增", r1.install_epoch == epoch_before + 1,
          f"got {r1.install_epoch}, expect {epoch_before + 1}")
    check("p1 slot 已建立", g.status()["slot"] in (0, 1))

    print("=== 2. 模式切换（learning -> enforcing -> 核验） ===")
    m = g.set_mode("enforcing")
    check("set_mode enforcing verified", m["verified"] and m["enforced"])
    check("STATUS 显示 enforcing", g.status()["mode"] == "enforcing")

    print("=== 3. enforcing 下 p1 裁决（四资源） ===")
    check("读 config 允许", probe(f"cat {live}/config/device.json") == 0)
    check("写 config 拒绝（无 write 规则）", probe(f"echo x >> {live}/config/device.json") == 1)
    check("写 logs 允许", probe(f"echo x >> {live}/logs/collector.log") == 0)
    check("读 reports 拒绝（无 allow）", probe(f"cat {live}/reports/report.csv") == 1)
    check("读系统文件放行", probe("cat /etc/hostname") == 0)

    print("=== 4. 热更新 p2（去掉 config read，仍同实例） ===")
    slot_before = g.status()["slot"]
    p2 = g.prepare_install(mk("p2", [
        {"rule_id": "r4", "subject_id": "collector", "resource_id": "logs",
         "action": 1, "relative_path": "collector.log"}]),
        binds, caps, expected_version="p1")
    r2 = g.install(p2)
    check("install p2 installed", r2.installed, r2.reason)
    check("p2 install_epoch 再递增", r2.install_epoch == r1.install_epoch + 1,
          f"got {r2.install_epoch}, expect {r1.install_epoch + 1}")
    check("槽位已切换（热更新）", g.status()["slot"] != slot_before)
    check("读 config 变为拒绝（新代生效）", probe(f"cat {live}/config/device.json") == 1)
    check("binding_generation 仍为 1", r2.binding_generation == 1)

    print("=== 5. partial failure：坏 bundle 不应切换 ===")
    before = g.status()
    fd, bad = tempfile.mkstemp()
    os.write(fd, b"TARGET 1\nEPOCH 99\nRULE_COUNT 5\n")   # 缺 SCOPE_COUNT
    os.close(fd)
    line = g._daemon_cmd(g._daemon, f"INSTALL {bad} 99")
    os.unlink(bad)
    after = g.status()
    check("坏 bundle 回执为 failed", "status=failed" in line, line[:60])
    check("epoch 未变", before["install_epoch"] == after["install_epoch"])
    check("slot 未变", before["slot"] == after["slot"])

    print("=== 6. 边界：O_TMPFILE / bind mount（enforcing 下） ===")
    rc_tmp = probe(f'python3 -c "import os; os.open(\\"{live}/config\\", os.O_TMPFILE|os.O_RDWR, 0o600)"')
    print(f"  INFO O_TMPFILE 在 config 目录 rc={rc_tmp}（1=按目录路径拒绝，保守但安全）")
    check("O_TMPFILE 被拦截", rc_tmp == 1, f"rc={rc_tmp}")
    # bind mount：把空目录挂到 config 上，再写 config/x。路径前缀仍是 config 根，
    # 因此应被规则拒绝；这里的 rc 是「写入」本身的返回码。
    probe("mkdir -p /tmp/ggbind")
    rc_mount = probe(f"mount --bind /tmp/ggbind {live}/config")
    rc_write = probe(f"echo x > {live}/config/x")
    probe(f"umount {live}/config")
    print(f"  INFO bind mount 成功={rc_mount == 0}, 覆盖后写入 rc={rc_write}（1=已拦截）")
    check("bind mount 下写入仍被拦截", rc_write == 1, f"rc={rc_write}")

    print("=== 7. 切回 learning 后不拦截 ===")
    g.set_mode("learning")
    check("learning 下读 reports 放行", probe(f"cat {live}/reports/report.csv") == 0)

    g.shutdown()

    # 清理
    try:
        os.rmdir(cgpath)
    except OSError:
        pass
    shutil.rmtree(live, ignore_errors=True)

    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
