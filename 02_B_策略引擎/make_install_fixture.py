"""Create a new, explicitly non-installable B-install-1 exchange fixture."""

import argparse
import hashlib
from pathlib import Path

from gateguard.contracts import Bindings, Capabilities, Profile
from gateguard.contracts.install import canonical_bundle_bytes, seal_bundle
from gateguard.contracts.io import digest, write_json

ROOT = Path(__file__).resolve().parents[1]


def create_fixture(out):
    out = Path(out)
    if out.exists():
        raise FileExistsError(f"output must be new: {out}")
    out.mkdir(parents=True)
    (out / ".gitattributes").write_bytes(b"* -text\n")
    release = ROOT / "schemas/specs/collector-v2"
    for relative in ("specs/subject_catalog.json", "specs/resource_catalog.json", "basis/collector-duty.md"):
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        # This is a derived fixture copy, not a replacement for the sealed release.
        target.write_bytes((release / relative).read_text(encoding="utf-8").encode("utf-8"))

    def reference(path, identifier, version):
        return {"id": identifier, "version": version, "path": path, "sha256": digest((out / path).read_bytes())}

    base = {"schema_version": "3.1", "contract_version": "B-install-1", "evidence_kind": "fixture"}
    probe = {"status": "unverified", "evidence_refs": [], "detail": "字段样例；没有执行 Linux 能力探测。"}
    cap = {**base, "capability_id": "fixture:capabilities:1", "observed_at": "2026-12-01T00:00:00Z",
        "host": {"boot_id": "fixture-boot", "distribution": "fixture-linux", "distribution_version": "example",
            "architecture": "x86_64", "kernel_release": "unverified", "lsm": [],
            "tool_versions": {k: None for k in ("python", "clang", "libbpf", "bpftool")}},
        "backend": "bpf_lsm", "map_abi_version": 1,
        "actions": {k: probe.copy() for k in ("read", "write")},
        "checks": {k: probe.copy() for k in ("btf", "bpf_lsm", "cgroup_v2", "object_resolution", "atomic_install")},
        "limits": {"max_rules": 4096, "max_scope_entries": 4096, "max_path_bytes": 239, "policy_version_bytes": 32},
        "unsupported_actions": ["open", "create", "remove", "rename", "truncate", "mmap_write", "exec", "connect"],
        "limitations": ["仅为字段和 checksum 联调样例；所有运行标识为虚构值，不能安装。",
                        "A 的 v1.1 原子切换布局尚待修订和 Linux 实测。"]}
    write_json(out / "capabilities.json", Capabilities(cap).to_dict())
    mount = {"live_root": "/srv/gateguard/live", "mount_id": 101, "fs_type": "btrfs",
             "device_major": 0, "device_minor": 42, "btrfs_subvol_id": 256}

    def object_id(inode):
        return {"mount_id": 101, "device_major": 0, "device_minor": 42, "inode": inode}

    binding = {**base, "binding_id": "fixture:bindings:1", "generation": 1,
        "registered_at": "2026-12-01T00:00:00Z", "registrar_id": "fixture-C-registrar", "host_boot_id": "fixture-boot",
        "target": {"service_id": "collector", "instance_id": "fixture-collector-1",
            "cgroup_path": "/gateguard/fixture-collector-1", "cgroup_id": 10001, "pid": None,
            "launch_info": {"launcher": "fixture-launcher", "live_root": mount["live_root"], "evidence_kind": "fixture"}},
        "mount": mount,
        "subject_catalog_ref": reference("specs/subject_catalog.json", "subjects-collector", "2"),
        "resource_catalog_ref": reference("specs/resource_catalog.json", "resources-collector", "2"),
        "subjects": [{"subject_id": "collector", "service_id": "collector", "instance_id": "fixture-collector-1", "cgroup_id": 10001}],
        "resources": [{"resource_id": rid, "root_relative_path": rid, "object": object_id(300 + i),
            "files": [{"relative_path": name, "object": object_id(400 + i)}]}
            for i, (rid, name) in enumerate((("config", "device.json"), ("telemetry", "readings.jsonl"),
                                           ("logs", "collector.log"), ("reports", "report.csv")))],
        "evidence_refs": []}
    write_json(out / "bindings.json", Bindings(binding).to_dict())
    version = "profile:" + hashlib.sha256(b"B-install-1 illustrative profile").hexdigest()[:20]
    profile = {"schema_version": "3.1", "profile_id": version, "version": version, "service_id": "collector",
        "scope": {"subjects": ["collector"], "resources": ["config", "telemetry", "logs", "reports"], "actions": ["read", "write"]},
        "rules": [{"rule_id": "exact:fixture:" + rid, "subject_id": "collector",
            "resource": {"resource_id": rid, "logical_root": rid, "relative_path": name,
                         "match": "exact", "recursive": False, "max_depth": 0},
            "actions": actions, "effect": "allow", "sources": [{"kind": "handwritten_contract_fixture"}],
            "support_count": 1, "validation": {"linux_tested": False, "fixture_only": True}, "review_status": "pending"}
            for rid, name, actions in (("config", "device.json", ["read"]),
                ("telemetry", "readings.jsonl", ["read", "write"]), ("logs", "collector.log", ["write"]))],
        "backend_requirements": {"backend": "offline", "fixture_only": True}, "validation_report": None,
        "approval": {"status": "pending", "reviewer": None, "reviewed_at": None}, "status": "candidate"}
    write_json(out / "profile.json", Profile(profile).to_dict())
    bundle = seal_bundle({**base, "profile_ref": reference("profile.json", version, version), "policy_version": version,
        "service_id": "collector", "instance_id": "fixture-collector-1", "capability_id": cap["capability_id"],
        "capabilities_ref": reference("capabilities.json", cap["capability_id"], "B-install-1"),
        "binding_id": binding["binding_id"], "binding_generation": 1,
        "bindings_ref": reference("bindings.json", binding["binding_id"], "1"),
        "backend": "bpf_lsm", "map_abi_version": 1,
        "scope": [{"subject_id": "collector", "resource_id": rid} for rid in profile["scope"]["resources"]],
        "rules": [{"rule_id": r["rule_id"], "subject_id": r["subject_id"], "resource_id": r["resource"]["resource_id"],
                   "relative_path": r["resource"]["relative_path"], "action": {"read": 0, "write": 1}[a]}
                  for r in profile["rules"] for a in r["actions"]],
        "diagnostics": [{"code": "FIXTURE_ONLY", "severity": "warning", "message": "仅验证交换格式；不代表可安装策略。", "rule_id": None}]})
    write_json(out / "bundle.json", bundle)
    canonical = canonical_bundle_bytes(bundle)
    (out / "bundle.canonical.json").write_bytes(canonical)
    write_json(out / "checksum-vector.json", {"canonical_file": "bundle.canonical.json", "byte_count": len(canonical),
        "sha256": digest(canonical), "bundle_id": bundle["bundle_id"], "runtime_verified": False, "policy_installed": False})
    (out / "README.txt").write_text(
        "B-install-1 字段/checksum 样例包。所有 cgroup、mount、inode、boot_id、时间为 fixture。\n"
        "业务目录派生自 collector-v2 并统一 LF；候选规则为手写格式样例，未执行学习、审批或 Linux 安装。\n"
        "能力项全部 unverified。Policy.compile 仍明确报不支持。禁止将本包用于真实安装或实验统计。\n",
        encoding="utf-8", newline="\n")
    (out / "checksums.sha256").write_text("".join(
        f"{digest(p.read_bytes())}  {p.relative_to(out).as_posix()}\n"
        for p in sorted(out.rglob("*")) if p.is_file()), encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(create_fixture(args.out))
