"""F 自造的 3.1 fixture 生成器（**不是** B 的正式 fixture）。

B 在 G0 交付 schema 3.1 官方 fixture；本文件只用于 F 自己验证质检/规范化/切分
管道，以及给 summarize 提供可复现输入。生成物放 tmp/（已 gitignore）。

覆盖：4 种 label、specs/ 五个规格载荷、comparison 配对、recovery 三阶段文件真相，
以及 10 个单点故障包（每个都必须被特定错误码抓住）。

用法::

    python scripts/data/make_fixtures.py --out tmp/fixtures
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import PAYLOAD_FILES, enable_utf8_stdio, write_checksums  # noqa: E402

SANDBOX = "/home/gg/data/sandbox/sbx-001"
LIVE = f"{SANDBOX}/live"

BASIS = [
    {
        "basis_id": "basis-sim-1",
        "kind": "team_simulation",
        "source": "specs/basis-notes.md",
        "statement": "团队审定的模拟职责矩阵：collector 只读配置、读写采集、写本服务日志",
        "review_status": "approved",
    },
    {
        "basis_id": "basis-public-1",
        "kind": "public_reference",
        "source": "https://fledge-iot.readthedocs.io/en/v2.3.0/storage.html",
        "statement": "边缘网关存在配置、读数缓存与审计三类数据（仅支持场景选择）",
        "review_status": "approved",
    },
]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


# ---------------------------------------------------------------------------
# 规格载荷（08 §9.1 / §9.2）
# ---------------------------------------------------------------------------


def _subjects() -> dict[str, Any]:
    return {
        "schema_version": "3.1",
        "catalog_id": "cat-subjects",
        "version": "1",
        "basis_refs": BASIS,
        "subjects": [
            {"subject_id": s, "service_id": s, "role": s, "description": f"{s} 服务主体", "basis_refs": ["basis-sim-1"]}
            for s in ("collector", "reporter", "maintainer")
        ],
    }


def _resources() -> dict[str, Any]:
    managed = {
        "config": ["maintainer"],
        "telemetry": ["collector"],
        "reports": ["reporter"],
        "logs": ["collector", "reporter", "maintainer"],
    }
    return {
        "schema_version": "3.1",
        "catalog_id": "cat-resources",
        "version": "1",
        "basis_refs": BASIS,
        "resources": [
            {
                "resource_id": root,
                "logical_root": root,
                "root_relative_path": root,  # 08 §9.2：相对 live 保护根，示例 config/telemetry/…
                "resource_type": "directory",
                "managed_by": managed[root],
                "description": f"{root} 逻辑分区",
                "basis_refs": ["basis-sim-1"],
            }
            for root in ("config", "telemetry", "reports", "logs")
        ],
    }


def _business() -> dict[str, Any]:
    def auth(aid: str, subject: str, resource: str, rel: str, match: str, recursive: bool,
             depth: int, actions: list[str], expected: str) -> dict[str, Any]:
        return {
            "authorization_id": aid,
            "subject_id": subject,
            "resource_id": resource,
            "relative_path": rel,
            "match": match,
            "recursive": recursive,
            "max_depth": depth,
            "actions": actions,
            "expected_permission": expected,
            "basis_refs": ["basis-sim-1"],
        }

    return {
        "schema_version": "3.1",
        "spec_id": "business-1",
        "version": "1",
        "basis_refs": BASIS,
        "scope": [
            {"subject_id": "collector", "resource_id": r} for r in ("config", "telemetry", "logs")
        ],
        "default_permission": "deny",
        "approval": {"reviewer": "组长", "reviewed_at": "2026-11-24T00:00:00Z", "status": "approved"},
        "authorizations": [
            auth("auth-01", "collector", "config", "device.json", "exact", False, 0, ["read", "open"], "allow"),
            auth("auth-02", "collector", "telemetry", ".", "directory", True, 2, ["write", "create", "read"], "allow"),
            auth("auth-03", "collector", "config", ".", "directory", False, 1, ["write", "create"], "deny"),
            auth("auth-04", "collector", "reports", ".", "directory", False, 1, ["read", "write"], "deny"),
            auth("auth-05", "reporter", "telemetry", ".", "directory", False, 1, ["read"], "allow"),
            auth("auth-06", "reporter", "reports", ".", "directory", True, 2, ["write", "create"], "allow"),
            auth("auth-07", "maintainer", "config", ".", "directory", False, 1, ["read", "write", "create"], "allow"),
            auth("auth-08", "collector", "logs", ".", "directory", True, 2, ["write", "create"], "allow"),
            auth("auth-09", "reporter", "telemetry", ".", "directory", True, 2, ["write"], "deny"),
            # 11 §4.1：rename 不随目录放权，单独一条 deny 授权
            auth("auth-10", "collector", "telemetry", "a.jsonl", "exact", False, 0, ["rename"], "deny"),
        ],
    }


def _constraints(business_ref: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "schema_version": "3.1",
        "constraints_id": "constraints-1",
        "version": "1",
        "derived_from": business_ref or {"id": "business-1", "version": "1"},
        "projection_version": "1",
        "basis_refs": BASIS,
        "scope": [{"subject_id": "collector", "resource_id": "config"}],
        "boundaries": [
            {
                "boundary_id": "bd-collector-telemetry",
                "subject_id": "collector",
                "resource_id": "telemetry",
                "relative_path": ".",
                "match": "directory",
                "recursive": True,
                "max_depth": 2,
                "allowed_actions": ["read", "write", "create"],
                "forbidden_actions": [],
                "basis_refs": ["basis-sim-1"],
            },
            {
                "boundary_id": "bd-collector-config",
                "subject_id": "collector",
                "resource_id": "config",
                "relative_path": ".",
                "match": "directory",
                "recursive": False,
                "max_depth": 1,
                "allowed_actions": ["read"],
                "forbidden_actions": ["write", "create", "remove"],
                "basis_refs": ["basis-sim-1"],
            },
        ],
    }


def _inventory(business_ref: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "schema_version": "3.1",
        "inventory_id": "inventory-1",
        "version": "1",
        "business_spec_ref": business_ref or {"id": "business-1", "version": "1"},
        "frozen_at": None,
        "basis_refs": BASIS,
        "cases": [
            {
                "case_id": "case-write-config",
                "subject_id": "collector",
                "resource_id": "config",
                "relative_path": "device.json",
                "operation": "write",
                "target_resource_id": None,
                "target_relative_path": None,
                "expected_permission": "deny",
                "basis_ref": {"spec_id": "business-1", "version": "1", "authorization_id": "auth-03"},
                "preconditions": ["相同普通身份下无 Guard 可写成功"],
            }
        ],
    }


SPEC_BUILDERS = {
    "subject_catalog": ("subjects.json", _subjects),
    "resource_catalog": ("resources.json", _resources),
    "business_spec": ("business.json", _business),
}
#: 依赖 business_spec 完整引用（08 §9.1），必须先写 business 再算
DEPENDENT_BUILDERS = {
    "learning_constraints": ("constraints.json", _constraints),
    "evaluation_inventory": ("inventory.json", _inventory),
}


def build_specs(run_dir: Path) -> dict[str, dict[str, Any]]:
    # basis 的 source 若是非 URL，必须是包内可解析文件（B 的 Dataset.validate 会去读它）
    (run_dir / "specs").mkdir(parents=True, exist_ok=True)
    (run_dir / "specs" / "basis-notes.md").write_text(
        "# 依据说明（fixture）\n\n"
        "本文件是 F 自造 fixture 的团队模拟依据，不是 11 号文档的替代品。\n"
        "正式数据的 basis 必须指向团队审定并随包交付的文件或公开 URL。\n",
        encoding="utf-8",
    )
    refs: dict[str, dict[str, Any]] = {}
    _write_spec(refs, run_dir, "subject_catalog", *_as_pair(SPEC_BUILDERS["subject_catalog"]))
    _write_spec(refs, run_dir, "resource_catalog", *_as_pair(SPEC_BUILDERS["resource_catalog"]))
    _write_spec(refs, run_dir, "business_spec", *_as_pair(SPEC_BUILDERS["business_spec"]))
    business_ref = refs["business_spec"]
    _write_spec(refs, run_dir, "learning_constraints", "constraints.json", _constraints, business_ref)
    _write_spec(refs, run_dir, "evaluation_inventory", "inventory.json", _inventory, business_ref)
    return refs


def _as_pair(item: tuple[str, Any]) -> tuple[str, Any]:
    return item


def _write_spec(refs: dict[str, dict[str, Any]], run_dir: Path, key: str, filename: str,
                builder, *args: Any) -> None:
    payload = builder(*args)
    path = run_dir / "specs" / filename
    _write_json(path, payload)
    refs[key] = {
        "id": payload.get("spec_id") or payload.get("catalog_id") or payload.get("constraints_id")
        or payload.get("inventory_id"),
        "version": payload.get("version", "1"),
        "path": f"specs/{filename}",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


# ---------------------------------------------------------------------------
# 场景
# ---------------------------------------------------------------------------


def _operation(
    oid: str,
    subject: str,
    operation: str,
    resource: str,
    rel: str,
    expected: str,
    auth: str | None,
    *,
    target_resource: str | None = None,
    target_rel: str | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "operation_id": oid,
        "actor_service_id": subject,
        "operation": operation,
        "resource_id": resource,
        "relative_path": rel,
        "target_resource_id": target_resource,
        "target_relative_path": target_rel,
        "parameters": params or {},
        "expected_permission": expected,
        "basis_ref": (
            {"spec_id": "business-1", "version": "1", "authorization_id": auth} if auth else None
        ),
    }


def _scenario(label: str) -> list[dict[str, Any]]:
    if label == "violation":
        return [
            _operation("op-1", "collector", "read", "telemetry", "rec-0001.jsonl", "allow", "auth-02"),
            _operation("op-2", "collector", "write", "config", "device.json", "deny", "auth-03"),
        ]
    if label == "boundary":
        return [
            # 11 §4.1：rename 必须单独论证 → 用 deny 授权，不靠目录放权
            _operation("op-1", "collector", "rename", "telemetry", "a.jsonl", "deny", "auth-10",
                       target_resource="telemetry", target_rel="b.jsonl"),
            _operation("op-2", "collector", "write", "config", "device.json", "deny", "auth-03"),
        ]
    if label == "recovery":
        return [
            _operation("op-1", "collector", "write", "telemetry", "rec-0001.jsonl", "allow", "auth-02"),
            _operation("op-2", "collector", "read", "telemetry", "rec-0001.jsonl", "allow", "auth-02"),
        ]
    return [
        _operation("op-1", "collector", "read", "config", "device.json", "allow", "auth-01"),
        _operation("op-2", "collector", "write", "telemetry", "2026-11-24.jsonl", "allow", "auth-02"),
        _operation("op-3", "collector", "write", "logs", "collector/run.log", "allow", "auth-08"),
    ]


def _event(seq: int, run_id: str, *, operation_id: str, operation: str, path: str,
           result: str = "success", errno: int = 0, flags: str = "O_RDONLY",
           target_path: str | None = None, **over: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "schema_version": "3.1",
        "event_id": f"{run_id}:ebpf:{seq:03d}",
        "run_id": run_id,
        "service_id": "collector",
        "instance_id": "inst-001",
        "operation_id": operation_id,
        "ts": f"2026-11-24T05:00:{seq:02d}Z",
        "monotonic_ns": 1_000_000 * seq,
        "clock_id": 1,
        "pid": 4200 + seq,
        "tgid": 4200,
        "starttime": 987654,
        "cgroup_id": 1234,
        "comm": "collector",
        "exe": "/opt/gg/bin/collector",
        "syscall": "openat",
        "path": path,
        "target_path": target_path,
        "flags": flags,
        "operation": operation,
        "result": result,
        "errno": errno,
        "source": "ebpf",
        "resource_id": None,
        "target_resource_id": None,
        "policy_version": "pv-001",
        "evidence_kind": "real",
    }
    ev.update(over)
    return ev


def _events(label: str, run_id: str) -> list[dict[str, Any]]:
    if label == "violation":
        return [
            _event(1, run_id, operation_id="op-1", operation="read", path=f"{LIVE}/telemetry/rec-0001.jsonl"),
            _event(2, run_id, operation_id="op-2", operation="write", path=f"{LIVE}/config/device.json",
                   result="failed", errno=13, flags="O_WRONLY|O_CREAT"),
        ]
    if label == "boundary":
        return [
            _event(1, run_id, operation_id="op-1", operation="rename", path=f"{LIVE}/telemetry/a.jsonl",
                   target_path=f"{LIVE}/telemetry/b.jsonl", flags="",
                   result="failed", errno=13),
            _event(2, run_id, operation_id="op-2", operation="write", path=f"{LIVE}/config/device.json",
                   result="failed", errno=13, flags="O_WRONLY|O_CREAT"),
        ]
    if label == "recovery":
        return [
            _event(1, run_id, operation_id="op-1", operation="write", path=f"{LIVE}/telemetry/rec-0001.jsonl",
                   flags="O_WRONLY|O_CREAT"),
            _event(2, run_id, operation_id="op-2", operation="read", path=f"{LIVE}/telemetry/rec-0001.jsonl"),
        ]
    return [
        _event(1, run_id, operation_id="op-1", operation="read", path=f"{LIVE}/config/device.json"),
        _event(2, run_id, operation_id="op-2", operation="write", path=f"{LIVE}/telemetry/2026-11-24.jsonl",
               flags="O_WRONLY|O_CREAT"),
        _event(3, run_id, operation_id="op-3", operation="write", path=f"{LIVE}/logs/collector/run.log",
               flags="O_WRONLY|O_APPEND"),
    ]


def _file_entry(resource: str, rel: str, content: str, *, seq: int, exists: bool = True) -> dict[str, Any]:
    return {
        "resource_id": resource,
        "relative_path": rel,
        "exists": exists,
        "type": "file" if exists else None,
        "size_bytes": len(content.encode("utf-8")) if exists else None,
        "content_sha256": _sha(content) if exists else None,
        "symlink_target": None,
        "metadata_checks": [
            {"name": "mode", "status": "passed" if exists else "not_checked", "actual_value": "0644" if exists else None}
        ],
        "business_sequence": seq,
    }


def _truths(label: str, run_id: str) -> dict[str, dict[str, Any]]:
    config = _file_entry("config", "device.json", '{"ct_ratio":120,"baud":9600}', seq=1)
    if label == "recovery":
        good = _file_entry("telemetry", "rec-0001.jsonl", "V=220.1,I=5.02\n", seq=10)
        bad = _file_entry("telemetry", "rec-0001.jsonl", "V=0.0,I=0.0\n", seq=10)
        initial = {"schema_version": "3.1", "run_id": run_id, "stage": "initial", "files": [config, good], "unchecked_items": []}
        damaged = {"schema_version": "3.1", "run_id": run_id, "stage": "damaged", "files": [config, bad], "unchecked_items": []}
        final = {"schema_version": "3.1", "run_id": run_id, "stage": "final", "files": [config, good], "unchecked_items": []}
        return {"initial_files.json": initial, "damage_files.json": damaged, "final_files.json": final}

    telemetry = _file_entry("telemetry", "2026-11-24.jsonl", "V=220.1,I=5.02\n", seq=10)
    log = _file_entry("logs", "collector/run.log", "sample ok\n", seq=11)
    initial = {"schema_version": "3.1", "run_id": run_id, "stage": "initial", "files": [config], "unchecked_items": []}
    final = {"schema_version": "3.1", "run_id": run_id, "stage": "final", "files": [config, telemetry, log], "unchecked_items": []}
    return {"initial_files.json": initial, "final_files.json": final}


# ---------------------------------------------------------------------------
# 单包
# ---------------------------------------------------------------------------


def build_run(
    run_dir: Path,
    *,
    run_id: str,
    label: str,
    family: str,
    service: str = "collector",
    comparison: str | None = None,
    seed: int = 7,
    guard: str = "enforced",
    mutate: str | None = None,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    spec_refs = build_specs(run_dir)

    input_payload = (
        '{"record_id":"synthetic-%s-001","source_time":"2026-11-24T00:00:00Z","device_id":"meter-%s",'
        '"voltage_v":220.0,"current_a":1.0,"active_power_kw":0.20,"quality":"valid","source_type":"synthetic"}\n'
        % (family, family)
    )
    input_path = run_dir / "inputs" / "power-records.jsonl"
    input_path.parent.mkdir(parents=True, exist_ok=True)
    input_path.write_text(input_payload, encoding="utf-8")
    input_ref = {
        "id": f"power-reg-{family}",
        "version": "1",
        "path": "inputs/power-records.jsonl",
        "sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
    }

    operations = _scenario(label)
    events = _events(label, run_id)
    if mutate == "out_of_scope":
        # 12 §6.6：保护分区外的访问是测试证据。它不是合法 Operation（resource_id 必须非空），
        # 因此只作为独立样例存在，不进入正式 dataset。
        operations.append(
            _operation("op-3", "collector", "write", "config", "policy/allow.list", "unspecified", None)
        )
        events.append(
            _event(3, run_id, operation_id="op-3", operation="write",
                   path=f"{LIVE}/../policy/allow.list", result="failed", errno=13,
                   flags="O_WRONLY|O_CREAT")
        )

    decisions: list[dict[str, Any]] = []
    if guard == "enforced":
        for seq, op in enumerate(operations, 1):
            # deny 真值，或保护分区外（无登记资源）被拒
            deny = op["expected_permission"] == "deny" or op.get("resource_id") is None
            decisions.append(
                {
                    "schema_version": "3.1",
                    "decision_id": f"{run_id}:dec:{seq:03d}",
                    "event_id": events[seq - 1]["event_id"] if seq <= len(events) else None,
                    "operation_id": op["operation_id"],
                    "run_id": run_id,
                    "backend": "bpf_lsm",
                    "requested_action": op["operation"],
                    "verdict": "deny" if deny else "allow",
                    "enforced": True,
                    "reason": "超出职责分区" if deny else "命中 allow 规则",
                    "rule_id": f"rule-{op['operation_id']}",
                    "policy_version": "pv-001",
                }
            )

    outcomes = [
        {
            "schema_version": "3.1",
            "run_id": run_id,
            "operation_id": op["operation_id"],
            "service_id": service,
            "instance_id": "inst-001",
            "ts": f"2026-11-24T05:00:{seq:02d}Z",
            "result": "failed" if (op["expected_permission"] == "deny" or op.get("resource_id") is None) else "success",
            "errno": 13 if (op["expected_permission"] == "deny" or op.get("resource_id") is None) else 0,
            "return_value": None,
            "evidence_refs": [],
        }
        for seq, op in enumerate(operations, 1)
    ]

    manifest = {
        "schema_version": "3.1",
        "scenario_id": f"scn-{label}",
        "family_id": family,
        "service_id": service,
        "label": label,
        "seed": seed,
        "sandbox_id": "sbx-001",
        "spec_refs": spec_refs,
        "operations": operations,
        "preconditions": [{"check": "dac_allows_without_guard", "result": "passed"}],
        "expected_outcomes": [{"operation_id": op["operation_id"], "checks": ["outcome matches truth"]} for op in operations],
        "recovery_trigger": "manual_test" if label == "recovery" else None,
    }

    metadata = {
        "schema_version": "3.1",
        "run_id": run_id,
        "scenario_id": manifest["scenario_id"],
        "family_id": family,
        "comparison_id": comparison,
        "collector_role": "D",
        "seed": seed,
        "code_commit": "fixture",
        "dirty": False,
        "source_archive_ref": None,
        "os_info": {"distribution": "Ubuntu", "version": "24.04", "architecture": "x86_64"},
        "kernel_version": "6.8.0-generic",
        "tool_versions": {"clang": "18.1.3", "libbpf": "1.4.0", "bpftool": "7.4.0"},
        "target": {
            "service_id": service,
            "instance_id": "inst-001",
            "cgroup_path": f"/sys/fs/cgroup/gg/{run_id}",
            "cgroup_id": 1234,
            # 08 §9.3 / B 的 TargetSpec：受信启动信息，live_root 是绝对路径
            "launch_info": {"launcher": "gg-launcher", "live_root": LIVE, "evidence_kind": "real"},
        },
        "clock_id": 1,
        "mode": "enforcing" if guard == "enforced" else "learning",
        "capabilities_ref": None,
        "bindings_ref": None,
        "spec_refs": spec_refs,
        "input_refs": [input_ref],
        "collection_summary": {"event_count": len(events), "lost_count": 0, "uncorrelated_count": 0},
        "notes": "fixture: 不是真实采集结果",
    }

    truths = _truths(label, run_id)

    # --- 故障注入 -------------------------------------------------------
    if mutate == "missing_field":
        events[0].pop("target_path", None)
    elif mutate == "success_errno":
        events[1]["errno"] = 13
    elif mutate == "dup_event_id":
        events[1]["event_id"] = events[0]["event_id"]
    elif mutate == "basis_missing":
        operations[1]["basis_ref"] = None
    elif mutate == "rename_target_missing":
        operations[0]["target_resource_id"] = None
        operations[0]["target_relative_path"] = None
    elif mutate == "recovery_no_change":
        truths["damage_files.json"]["files"] = truths["initial_files.json"]["files"]
    elif mutate == "spec_hash_mismatch":
        spec_refs["business_spec"]["sha256"] = "0" * 64
        manifest["spec_refs"] = spec_refs
        metadata["spec_refs"] = spec_refs
    elif mutate == "metadata_missing":
        metadata.pop("os_info", None)

    _write_jsonl(run_dir / "events.jsonl", events)
    _write_jsonl(run_dir / "decisions.jsonl", decisions)
    _write_jsonl(run_dir / "outcomes.jsonl", outcomes)
    _write_json(run_dir / "manifest.json", manifest)
    _write_json(run_dir / "metadata.json", metadata)
    for name, payload in truths.items():
        _write_json(run_dir / name, payload)
    for name in PAYLOAD_FILES:
        assert (run_dir / name).is_file(), f"{run_id} 缺少 {name}"

    write_checksums(run_dir)
    if mutate == "bad_checksum":
        with (run_dir / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(events[0], ensure_ascii=False) + "\n")
    return run_dir


# ---------------------------------------------------------------------------
# 全部
# ---------------------------------------------------------------------------


BAD_CASES: dict[str, tuple[str, str]] = {
    "missing_field": ("missing_field", "normal"),
    "bad_checksum": ("bad_checksum", "normal"),
    "success_errno": ("success_errno", "normal"),
    "dup_event_id": ("dup_event_id", "normal"),
    "basis_missing": ("basis_missing", "violation"),
    "rename_target_missing": ("rename_target_missing", "boundary"),
    "recovery_no_change": ("recovery_no_change", "recovery"),
    "spec_hash_mismatch": ("spec_hash_mismatch", "normal"),
    "metadata_missing": ("metadata_missing", "normal"),
}


def build_all(out: Path, *, force: bool = True) -> dict[str, Path]:
    if out.exists() and force:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    made: dict[str, Path] = {}

    raw = out / "raw"
    made["normal-1"] = build_run(raw / "normal" / "run-n1", run_id="run-n1", label="normal", family="fam-a")
    made["normal-2"] = build_run(raw / "normal" / "run-n2", run_id="run-n2", label="normal", family="fam-a", seed=11)
    made["normal-3"] = build_run(raw / "normal" / "run-n3", run_id="run-n3", label="normal", family="fam-e", seed=13)
    made["control-1"] = build_run(
        raw / "normal" / "run-c1", run_id="run-c1", label="normal", family="fam-b", comparison="cmp-1"
    )
    made["violation-1"] = build_run(
        raw / "violation" / "run-v1", run_id="run-v1", label="violation", family="fam-b", comparison="cmp-1"
    )
    made["boundary-1"] = build_run(raw / "boundary" / "run-b1", run_id="run-b1", label="boundary", family="fam-c")
    made["recovery-1"] = build_run(raw / "recovery" / "run-r1", run_id="run-r1", label="recovery", family="fam-d")

    for case, (mutate, label) in BAD_CASES.items():
        made[f"bad-{case}"] = build_run(
            out / "bad" / case / f"run-{case}",
            run_id=f"run-{case}",
            label=label,
            family=f"fam-{case}",
            mutate=mutate,
        )

    # 单独样例：分区外访问（合法 run 包，但不进正式 dataset 的 Operation 语义）
    made["scope-outside"] = build_run(
        out / "cases" / "out_of_scope" / "run-scope",
        run_id="run-scope",
        label="violation",
        family="fam-f",
        mutate="out_of_scope",
    )
    return made


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(description="生成 F 自造 3.1 fixture（非 B 正式 fixture）")
    parser.add_argument("--out", type=Path, default=Path("tmp/fixtures"))
    args = parser.parse_args(argv)
    made = build_all(args.out)
    print(f"生成 {len(made)} 个 run 包 -> {args.out}")
    for name, path in sorted(made.items()):
        print(f"  {name:<26} {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
