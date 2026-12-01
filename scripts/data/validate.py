"""GateGuard run / dataset 包质检与 G1 准入（任务 F，契约 3.1）。

用法::

    python scripts/data/validate.py --run     data/raw/normal/<run_id>
    python scripts/data/validate.py --dataset data/processed/<dataset_id>
    python scripts/data/validate.py --gate    data/processed/<dataset_id>
    python scripts/data/validate.py --run <dir> --out tmp/report.json --strict

退出码遵循 08 §7：0 通过；2 参数或数据错误。

职责边界：结构与枚举由 08 契约约束，B 会另有 Dataset.validate 实现；本工具做
F 负责的业务语义质检 + 12 §7 的 G1 准入清单。两侧结论并列写入
quality_report.json，互不替代（schema_validation 仍标 not_checked）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import (  # noqa: E402
    CHECKSUMS_FILE,
    DAMAGE_FILES,
    DATASET_FIELDS,
    DECISION_FIELDS,
    EVIDENCE_KINDS,
    EVALUATION_VIEW_FIELDS,
    EVENT_FIELDS,
    EVENT_REQUIRED_NON_NULL,
    EXIT_DATA_INVALID,
    EXIT_OK,
    EXPECTED_PERMISSIONS,
    FILE_ENTRY_FIELDS,
    FILE_TRUTH_FIELDS,
    LABELS,
    LEARNING_VIEW_FIELDS,
    MANIFEST_FIELDS,
    MANIFEST_OPERATION_FIELDS,
    METADATA_FIELDS,
    NORMALIZATION_STATUS,
    NORMALIZED_EVENT_FIELDS,
    OPERATIONS,
    OUTCOME_FIELDS,
    PAYLOAD_FILES,
    QUALITY_REPORT_FIELDS,
    RECOVERY_REPORT,
    RESULTS,
    RUN_REF_FIELDS,
    SCHEMA_VERSION,
    SINGLE_PATH_OPERATIONS,
    SPLITS_FIELDS,
    VERDICTS,
    Report,
    enable_utf8_stdio,
    index_file_entries,
    is_hex64,
    is_int,
    is_valid_ts,
    iter_jsonl,
    iter_package_files,
    parse_checksums_file,
    partition_problem,
    read_json_file,
    relative_path_problem,
    sha256_file,
    spec_items,
    validate_ref,
    validate_spec_refs,
    verify_checksums,
)


def _require_fields(rep: Report, obj: dict[str, Any], fields: tuple[str, ...], locator: str, what: str) -> None:
    for name in fields:
        if name not in obj:
            rep.error("FIELD_MISSING", f"{locator}.{name}", f"{what} 缺少字段 {name}")


def _enum(rep: Report, value: Any, allowed: set[str], locator: str, what: str) -> None:
    if value is not None and value not in allowed:
        rep.error("ENUM_INVALID", locator, f"{what}={value!r} 不在契约枚举 {sorted(allowed)} 内")


# ---------------------------------------------------------------------------
# run 包
# ---------------------------------------------------------------------------


def validate_run(run_dir: Path, report: Report | None = None) -> Report:
    rep = report or Report(str(run_dir), "run")
    if not run_dir.is_dir():
        rep.error("RUN_DIR_MISSING", str(run_dir), "run 目录不存在")
        return rep

    # --- 1 载荷文件 -----------------------------------------------------
    present = [name for name in PAYLOAD_FILES if (run_dir / name).is_file()]
    for name in PAYLOAD_FILES:
        if name not in present:
            rep.error("FILE_MISSING", name, f"缺少载荷文件 {name}")
    if not (run_dir / "specs").is_dir():
        rep.error("FILE_MISSING", "specs/", "缺少 specs/ 目录（08 §4 要求规格载荷随包交付）")
    rep.check("payload_files", "passed" if len(present) == len(PAYLOAD_FILES) else "failed", f"{len(present)}/{len(PAYLOAD_FILES)}")

    # --- 2 checksums ----------------------------------------------------
    if (run_dir / CHECKSUMS_FILE).is_file():
        for finding in verify_checksums(run_dir):
            if finding.code == "CHECKSUM_NOT_COVERED":
                continue  # 下面统一报告，避免重复
            rep.findings.append(finding)
        entries, _ = parse_checksums_file(run_dir / CHECKSUMS_FILE)
        for rel in sorted(set(iter_package_files(run_dir)) - set(entries)):
            rep.error("CHECKSUM_NOT_COVERED", rel, f"载荷 {rel} 未被校验和覆盖")
        rep.check("checksums", "passed" if not rep.has_code("CHECKSUM_") else "failed")
    else:
        rep.check("checksums", "failed", "缺少 checksums.sha256")

    # --- 3 事件 ---------------------------------------------------------
    events: list[dict[str, Any]] = []
    event_ids: set[str] = set()
    clock_ids: set[Any] = set()
    event_run_ids: set[Any] = set()
    event_services: set[Any] = set()
    outside = 0
    for lineno, ev in iter_jsonl(run_dir / "events.jsonl", rep, "events.jsonl"):
        loc = f"events.jsonl:{lineno}"
        events.append(ev)
        _require_fields(rep, ev, EVENT_FIELDS, loc, "Event")
        for name in EVENT_REQUIRED_NON_NULL:
            if ev.get(name) is None:
                rep.error("FIELD_NULL_REQUIRED", f"{loc}.{name}", f"Event.{name} 不允许为 null")
        if ev.get("schema_version") not in (None, SCHEMA_VERSION):
            rep.error("SCHEMA_VERSION_UNSUPPORTED", f"{loc}.schema_version", f"schema_version={ev.get('schema_version')!r}")
        eid = ev.get("event_id")
        if isinstance(eid, str):
            if eid in event_ids:
                rep.error("EVENT_ID_DUP", f"{loc}.event_id", f"event_id 重复：{eid}")
            event_ids.add(eid)
        if ev.get("ts") is not None and not is_valid_ts(ev.get("ts")):
            rep.error("TS_INVALID", f"{loc}.ts", f"ts 必须是 UTC ISO 8601 且以 Z 结尾：{ev.get('ts')!r}")
        mns = ev.get("monotonic_ns")
        if mns is not None and (not is_int(mns) or mns < 0):
            rep.error("MONOTONIC_INVALID", f"{loc}.monotonic_ns", f"monotonic_ns 非法：{mns!r}")
        if ev.get("clock_id") is not None:
            clock_ids.add(ev.get("clock_id"))
        _enum(rep, ev.get("operation"), OPERATIONS, f"{loc}.operation", "operation")
        _enum(rep, ev.get("result"), RESULTS, f"{loc}.result", "result")
        _enum(rep, ev.get("evidence_kind"), EVIDENCE_KINDS, f"{loc}.evidence_kind", "evidence_kind")
        _check_result_errno(rep, loc, ev)
        _check_event_targets(rep, loc, ev)
        if ev.get("evidence_kind") and ev.get("evidence_kind") != "real":
            rep.warn("EVIDENCE_NOT_REAL", f"{loc}.evidence_kind", "主机访问证据应为 real")
        problem = partition_problem(ev.get("path"))
        if problem:
            # 12 §6.6：职责外访问本身可能是测试证据，不能仅因越界路径就判为坏数据
            rep.warn(
                "PATH_OUTSIDE_SCOPE",
                f"{loc}.path",
                f"{problem}；作为职责外访问证据保留，规范化标 unresolved/SCOPE_OUTSIDE，不进学习准入",
            )
            outside += 1
        if ev.get("run_id") is not None:
            event_run_ids.add(ev.get("run_id"))
        if ev.get("service_id") is not None:
            event_services.add(ev.get("service_id"))

    if len(event_run_ids) > 1:
        rep.error("RUN_ID_MIXED", "events.jsonl", f"同一 run 出现多个 run_id：{sorted(map(str, event_run_ids))}")
    if event_run_ids and run_dir.name not in event_run_ids:
        rep.error("RUN_ID_DIR_MISMATCH", "events.jsonl", f"事件 run_id 与目录名 {run_dir.name} 不一致")
    if len(clock_ids) > 1:
        rep.warn("CLOCK_ID_MIXED", "events.jsonl", f"混用多个 clock_id：{sorted(map(str, clock_ids))}")
    if outside:
        rep.info(
            "SCOPE_OUTSIDE_EVIDENCE",
            "events.jsonl",
            f"{outside} 条事件位于保护分区外：作为职责外访问证据保留，规范化标 unresolved，不进入学习准入",
        )
    rep.check(
        "events",
        "passed" if events and not rep.has_code(("FIELD_", "EVENT_ID_DUP", "TS_INVALID", "ENUM_INVALID")) else "failed",
        f"{len(events)} 条",
    )

    # --- 4 manifest + 规格 ----------------------------------------------
    manifest = read_json_file(run_dir / "manifest.json", rep, "manifest.json")
    label: str | None = None
    operation_ids: set[str] = set()
    specs: dict[str, dict[str, Any]] = {}
    if isinstance(manifest, dict):
        _require_fields(rep, manifest, MANIFEST_FIELDS, "manifest.json", "ScenarioManifest")
        label = manifest.get("label")
        _enum(rep, label, LABELS, "manifest.json.label", "label")
        if manifest.get("schema_version") not in (None, SCHEMA_VERSION):
            rep.error("SCHEMA_VERSION_UNSUPPORTED", "manifest.json.schema_version", f"{manifest.get('schema_version')!r}")
        refs = validate_spec_refs(manifest.get("spec_refs"), run_dir, "manifest.json.spec_refs", rep)
        for key, ref in refs.items():
            payload = _load_spec(ref, run_dir)
            if payload is None:
                rep.error("SPEC_PAYLOAD_INVALID", f"manifest.json.spec_refs.{key}", "引用文件无法解析为 JSON 对象")
            else:
                specs[key] = payload
        operation_ids = _check_manifest_operations(rep, manifest, specs)
        _check_basis_sources(rep, run_dir, specs)
        if label == "recovery" and not manifest.get("recovery_trigger"):
            rep.error("RECOVERY_TRIGGER_MISSING", "manifest.json.recovery_trigger", "recovery 场景必须声明触发方式")
        msid = manifest.get("service_id")
        if msid is not None and event_services and msid not in event_services:
            rep.error("SERVICE_ID_MISMATCH", "manifest.json.service_id", f"{msid!r} 与事件 {sorted(map(str, event_services))} 不一致")
        declared_without_event = sorted(
            operation_ids - {ev.get("operation_id") for ev in events if ev.get("operation_id")}
        )
        if declared_without_event:
            rep.warn("OPERATION_WITHOUT_EVENT", "manifest.json.operations", f"声明的操作没有事件证明被执行：{declared_without_event}")
    rep.check(
        "manifest",
        "passed" if isinstance(manifest, dict) and not rep.has_code(("MANIFEST_", "SPEC_", "OPERATION_ID")) else "failed",
    )

    # --- 5 metadata -----------------------------------------------------
    metadata = read_json_file(run_dir / "metadata.json", rep, "metadata.json")
    if isinstance(metadata, dict):
        _require_fields(rep, metadata, METADATA_FIELDS, "metadata.json", "metadata")
        _check_metadata(rep, metadata, run_dir.name, manifest)
        if isinstance(metadata, dict) and not metadata.get("input_refs"):
            rep.warn(
                "INPUT_REFS_EMPTY",
                "metadata.json.input_refs",
                "未登记电力输入：分组会退化为 family/comparison，且无法回溯到输入来源（规范 §6.3 的 inputs/）",
            )
    rep.check("metadata", "passed" if isinstance(metadata, dict) and not rep.has_code("METADATA_") else "failed")

    # --- 6 outcomes -----------------------------------------------------
    outcomes: list[dict[str, Any]] = []
    seen_ops: set[str] = set()
    for lineno, item in iter_jsonl(run_dir / "outcomes.jsonl", rep, "outcomes.jsonl"):
        loc = f"outcomes.jsonl:{lineno}"
        outcomes.append(item)
        _require_fields(rep, item, OUTCOME_FIELDS, loc, "Outcome")
        oid = item.get("operation_id")
        if not isinstance(oid, str) or not oid:
            rep.error("OUTCOME_FIELD_MISSING", f"{loc}.operation_id", "outcome 缺少 operation_id")
        elif oid in seen_ops:
            rep.error("OUTCOME_DUP", f"{loc}.operation_id", f"operation_id 重复统计：{oid}")
        else:
            seen_ops.add(oid)
        _enum(rep, item.get("result"), RESULTS, f"{loc}.result", "result")
        if item.get("errno") is not None and not is_int(item.get("errno")):
            rep.error("TYPE_INVALID", f"{loc}.errno", "errno 必须是整数或 null")
        if item.get("evidence_refs") is not None and not isinstance(item.get("evidence_refs"), list):
            rep.error("TYPE_INVALID", f"{loc}.evidence_refs", "evidence_refs 必须是数组")
        if label in ("violation", "boundary", "recovery") and not item.get("result"):
            rep.error("OUTCOME_FIELD_MISSING", f"{loc}.result", "违规/边界/恢复场景必须记录实测结果")
    if not outcomes:
        if label in ("violation", "boundary"):
            rep.error("OUTCOME_EMPTY", "outcomes.jsonl", "违规/边界场景没有实测结果，无法证明前置条件")
        elif label == "normal":
            rep.warn("OUTCOME_EMPTY", "outcomes.jsonl", "normal 场景没有记录业务结果")
    rep.check("outcomes", "passed" if outcomes else "not_checked", f"{len(outcomes)} 条")

    # --- 7 decisions ----------------------------------------------------
    decisions = 0
    for lineno, item in iter_jsonl(run_dir / "decisions.jsonl", rep, "decisions.jsonl"):
        decisions += 1
        loc = f"decisions.jsonl:{lineno}"
        _require_fields(rep, item, DECISION_FIELDS, loc, "Decision")
        _enum(rep, item.get("verdict"), VERDICTS, f"{loc}.verdict", "verdict")
        if "enforced" in item and not isinstance(item.get("enforced"), bool):
            rep.error("TYPE_INVALID", f"{loc}.enforced", "enforced 必须是布尔值")
        if item.get("verdict") in ("allow", "deny") and item.get("policy_version") is None:
            rep.warn("POLICY_VERSION_MISSING", f"{loc}.policy_version", "已生效裁决缺少 policy_version")
    rep.check(
        "decisions",
        "passed" if decisions else "not_checked",
        f"{decisions} 条" if decisions else "未启用 Guard（空文件，契约允许）",
    )

    # --- 8 文件真值 -----------------------------------------------------
    truths: dict[str, dict[str, dict[str, Any]]] = {}
    for name, stage in (("initial_files.json", "initial"), ("final_files.json", "final"), (DAMAGE_FILES, "damaged")):
        path = run_dir / name
        if not path.is_file():
            if name == DAMAGE_FILES and label == "recovery":
                rep.error("DAMAGE_FILES_MISSING", name, "恢复场景必须保留损坏后事实 damage_files.json")
            continue
        payload = read_json_file(path, rep, name)
        if not isinstance(payload, dict):
            continue
        _require_fields(rep, payload, FILE_TRUTH_FIELDS, name, "文件真值")
        _enum(rep, payload.get("stage"), {"initial", "final", "damaged"}, f"{name}.stage", "stage")
        if payload.get("stage") != stage:
            rep.error("FILE_TRUTH_STAGE_MISMATCH", f"{name}.stage", f"应为 {stage!r}，实际 {payload.get('stage')!r}")
        entries = payload.get("files")
        if not isinstance(entries, list):
            rep.error("TYPE_INVALID", f"{name}.files", "files 必须是数组")
            continue
        for idx, entry in enumerate(entries):
            loc = f"{name}.files[{idx}]"
            if not isinstance(entry, dict):
                rep.error("TYPE_INVALID", loc, "条目必须是对象")
                continue
            _require_fields(rep, entry, FILE_ENTRY_FIELDS, loc, "文件条目")
            if relative_path_problem(entry.get("relative_path"), f"{loc}.relative_path", rep):
                pass
            _check_resource_id(rep, entry.get("resource_id"), f"{loc}.resource_id", specs)
            _check_metadata_checks(rep, entry, loc)
        truths[stage] = index_file_entries(payload)

    initial, final, damaged = truths.get("initial", {}), truths.get("final", {}), truths.get("damaged", {})
    if label == "recovery":
        if damaged and initial and not _differs(initial, damaged):
            rep.error("RECOVERY_NO_CHANGE", DAMAGE_FILES, "损坏后事实与初始完全一致：不能作为恢复证据")
        if damaged and final and not _differs(final, damaged):
            rep.warn("RECOVERY_NO_RESTORE", "final_files.json", "恢复后与损坏后完全一致，无法证明已切回恢复点")
        if not (run_dir / RECOVERY_REPORT).is_file():
            rep.unverified_item(
                "RECOVERY_REPORT_ABSENT",
                "该 run 未生成 recovery_report.json；恢复指标只能记 not_checked",
                owner="C",
            )
    rep.check("file_truth", "passed" if truths else "not_checked", f"initial={len(initial)} damaged={len(damaged)} final={len(final)}")

    # --- 9 未接入项 -----------------------------------------------------
    rep.unverified_item(
        "SCHEMA_CHECK_AT_DATASET_LEVEL",
        "单包报告只做 F 的业务语义检查；结构/引用校验由 B 的 Dataset.validate 在 dataset 级执行",
        owner="B",
    )
    if specs.get("business_spec") is not None and not _spec_approved(specs.get("business_spec")):
        rep.unverified_item(
            "BUSINESS_SPEC_NOT_APPROVED",
            "BusinessSpec 未标记 approved；该 run 的授权预期不能当作已批准真值用于最终评测",
            owner="B/组长",
        )
    return rep


# ---------------------------------------------------------------------------
# run 内部检查
# ---------------------------------------------------------------------------


def _load_spec(ref: dict[str, Any], root: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads((root / ref["path"]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, KeyError):
        return None
    return payload if isinstance(payload, dict) else None


def _check_result_errno(rep: Report, loc: str, ev: dict[str, Any]) -> None:
    result, errno = ev.get("result"), ev.get("errno")
    if result == "success" and is_int(errno) and errno != 0:
        rep.error("RESULT_ERRNO_CONFLICT", f"{loc}.errno", f"result=success 却带 errno={errno}")
    if result == "failed" and (errno is None or errno == 0):
        rep.warn("FAILED_WITHOUT_ERRNO", f"{loc}.errno", "result=failed 但没有非零 errno")


def _check_event_targets(rep: Report, loc: str, ev: dict[str, Any]) -> None:
    operation = ev.get("operation")
    if operation == "rename":
        if not ev.get("target_path"):
            rep.error("TARGET_PATH_MISSING", f"{loc}.target_path", "rename 必须记录目标路径")
    elif operation in SINGLE_PATH_OPERATIONS:
        if ev.get("target_path") is not None or ev.get("target_resource_id") is not None:
            rep.error("TARGET_PATH_UNEXPECTED", f"{loc}.target_path", f"{operation} 是单路径动作，target_* 必须为 null")


def _check_manifest_operations(rep: Report, manifest: dict[str, Any], specs: dict[str, Any]) -> set[str]:
    operations = manifest.get("operations")
    ids: set[str] = set()
    if not isinstance(operations, list):
        rep.error("TYPE_INVALID", "manifest.json.operations", "operations 必须是列表")
        return ids
    authorized = _authorization_map(specs.get("business_spec"))
    has_catalog = specs.get("business_spec") is not None
    for idx, item in enumerate(operations):
        loc = f"manifest.json.operations[{idx}]"
        if not isinstance(item, dict):
            rep.error("TYPE_INVALID", loc, "操作项必须是对象")
            continue
        _require_fields(rep, item, MANIFEST_OPERATION_FIELDS, loc, "操作项")
        oid = item.get("operation_id")
        if not isinstance(oid, str) or not oid:
            rep.error("FIELD_MISSING", f"{loc}.operation_id", "缺少 operation_id")
            continue
        if oid in ids:
            rep.error("OPERATION_ID_DUP", f"{loc}.operation_id", f"operation_id 重复：{oid}")
        ids.add(oid)
        operation = item.get("operation")
        _enum(rep, operation, OPERATIONS, f"{loc}.operation", "operation")
        expected = item.get("expected_permission")
        _enum(rep, expected, EXPECTED_PERMISSIONS, f"{loc}.expected_permission", "expected_permission")
        relative_path_problem(item.get("relative_path"), f"{loc}.relative_path", rep)
        if operation == "rename":
            if not item.get("target_resource_id") or not item.get("target_relative_path"):
                rep.error("TARGET_PATH_MISSING", loc, "rename 必须给出目标资源与目标相对路径")
            else:
                relative_path_problem(item.get("target_relative_path"), f"{loc}.target_relative_path", rep)
        elif operation in SINGLE_PATH_OPERATIONS:
            if item.get("target_resource_id") is not None or item.get("target_relative_path") is not None:
                rep.error("TARGET_PATH_UNEXPECTED", loc, f"{operation} 单路径动作的 target_* 必须为 null")
        if operation == "create" and isinstance(item.get("parameters"), dict) and not item["parameters"].get("parent_dir"):
            rep.warn("CREATE_PARENT_UNRECORDED", loc, "create 场景未在 parameters 登记父目录（08 §9.2）")
        if expected in ("allow", "deny"):
            _check_basis_ref(rep, item.get("basis_ref"), f"{loc}.basis_ref", authorized, has_catalog)
        elif expected == "unspecified" and item.get("basis_ref") not in (None, {}, []):
            rep.warn("UNSPECIFIED_WITH_BASIS", loc, "expected_permission=unspecified 不应编造已批准依据")
    if not ids:
        rep.error("OPERATIONS_EMPTY", "manifest.json.operations", "场景未声明任何操作")
    return ids


def _check_basis_ref(rep: Report, basis: Any, locator: str, authorized: dict[str, str], has_catalog: bool = True) -> None:
    if not isinstance(basis, dict):
        rep.error("BASIS_REF_MISSING", locator, "expected_permission 为 allow/deny 时必须给出 basis_ref")
        return
    for key in ("spec_id", "version"):
        if not isinstance(basis.get(key), str) or not basis.get(key):
            rep.error("BASIS_REF_INVALID", f"{locator}.{key}", f"basis_ref 缺少 {key}")
            return
    auth_id = basis.get("authorization_id")
    if auth_id is None:
        rep.warn("BASIS_AUTH_NULL", locator, "authorization_id 为 null 时应说明使用的是 scope/default_permission")
        return
    if not has_catalog:
        return  # BusinessSpec 未加载时上面已报错，不重复报未知授权
    if auth_id not in authorized:
        rep.error("BASIS_AUTH_UNKNOWN", f"{locator}.authorization_id", f"BusinessSpec 中不存在授权条目 {auth_id!r}")


def _check_basis_sources(rep: Report, run_dir: Path, specs: dict[str, Any]) -> None:
    """basis.source 非 URL 时必须是包内可解析文件（规范 §4.4 / §6.3 的 basis/）。

    B 的 Dataset.validate 也会读这个文件；在 run 级先查出来，避免到 dataset 阶段
    才报一个难定位的 "cannot read package file"。
    """
    for key, spec in specs.items():
        for idx, basis in enumerate(spec.get("basis_refs") or []):
            if not isinstance(basis, dict):
                continue
            source = basis.get("source")
            if not isinstance(source, str) or not source:
                continue
            if source.startswith(("https://", "http://")):
                continue
            rel = source.split("#", 1)[0]
            if not (run_dir / rel).is_file():
                rep.error(
                    "BASIS_SOURCE_MISSING",
                    f"specs.{key}.basis_refs[{idx}].source",
                    f"依据文件未随包交付：{rel}（规范 §6.3 要求放 basis/ 并纳入 checksum）",
                )


def _authorization_map(business_spec: dict[str, Any] | None) -> dict[str, str]:
    return {
        item["authorization_id"]: str(item.get("expected_permission"))
        for item in spec_items(business_spec, "business_spec")
        if isinstance(item.get("authorization_id"), str)
    }


def _spec_approved(business_spec: dict[str, Any] | None) -> bool:
    approval = (business_spec or {}).get("approval")
    return isinstance(approval, dict) and approval.get("status") == "approved"


def _check_metadata(rep: Report, metadata: dict[str, Any], run_dir_name: str, manifest: Any) -> None:
    if metadata.get("run_id") != run_dir_name:
        rep.error("METADATA_RUN_ID_MISMATCH", "metadata.json.run_id", f"{metadata.get('run_id')!r} != {run_dir_name!r}")
    if not isinstance(metadata.get("dirty"), bool):
        rep.error("METADATA_DIRTY_INVALID", "metadata.json.dirty", "dirty 必须是布尔值")
    if metadata.get("code_commit") is None and metadata.get("source_archive_ref") is None:
        rep.error(
            "METADATA_PROVENANCE_MISSING",
            "metadata.json",
            "code_commit 为 null 时 source_archive_ref 必须引用可校验源码归档（08 §9.3）",
        )
    os_info = metadata.get("os_info")
    if not isinstance(os_info, dict):
        rep.error("METADATA_OS_INFO_INVALID", "metadata.json.os_info", "os_info 必须是对象")
    summary = metadata.get("collection_summary")
    if not isinstance(summary, dict):
        rep.error("METADATA_COLLECTION_INVALID", "metadata.json.collection_summary", "collection_summary 必须是对象")
    else:
        for key in ("event_count", "lost_count", "uncorrelated_count"):
            value = summary.get(key)
            if value is not None and (not is_int(value) or value < 0):
                rep.error("METADATA_COLLECTION_INVALID", f"metadata.json.collection_summary.{key}", "必须是非负整数或 null")
    target = metadata.get("target")
    if not isinstance(target, dict):
        rep.error("METADATA_TARGET_INVALID", "metadata.json.target", "target 必须是 TargetSpec 对象")
    if isinstance(manifest, dict) and metadata.get("spec_refs") != manifest.get("spec_refs"):
        rep.error("SPEC_REFS_INCONSISTENT", "metadata.json.spec_refs", "metadata 与 manifest 的 spec_refs 必须一致")


def _check_resource_id(rep: Report, resource_id: Any, locator: str, specs: dict[str, Any]) -> None:
    ids = {
        str(item.get("resource_id"))
        for item in spec_items(specs.get("resource_catalog"), "resource_catalog")
        if item.get("resource_id")
    }
    if ids and resource_id not in ids:
        rep.error("RESOURCE_UNKNOWN", locator, f"{resource_id!r} 不在 ResourceCatalog {sorted(ids)} 内")


def _check_metadata_checks(rep: Report, entry: dict[str, Any], locator: str) -> None:
    checks = entry.get("metadata_checks")
    if checks is None:
        return
    if not isinstance(checks, list):
        rep.error("TYPE_INVALID", f"{locator}.metadata_checks", "metadata_checks 必须是数组")
        return
    for idx, item in enumerate(checks):
        loc = f"{locator}.metadata_checks[{idx}]"
        if not isinstance(item, dict):
            rep.error("TYPE_INVALID", loc, "条目必须是对象")
            continue
        for key in ("name", "status", "actual_value"):
            if key not in item:
                rep.error("FIELD_MISSING", f"{loc}.{key}", f"metadata_check 缺少 {key}")
        _enum(rep, item.get("status"), {"passed", "failed", "not_checked"}, f"{loc}.status", "status")


def _differs(left: dict[str, dict[str, Any]], right: dict[str, dict[str, Any]]) -> bool:
    if set(left) != set(right):
        return True
    for path in left:
        a, b = left[path], right[path]
        for key in ("exists", "content_sha256", "type"):
            if a.get(key) != b.get(key):
                return True
    return False


# ---------------------------------------------------------------------------
# dataset
# ---------------------------------------------------------------------------


def validate_dataset(dataset_dir: Path, report: Report | None = None, deep: bool = True) -> Report:
    rep = report or Report(str(dataset_dir), "dataset")
    if not dataset_dir.is_dir():
        rep.error("DATASET_DIR_MISSING", str(dataset_dir), "dataset 目录不存在")
        return rep

    for name in ("dataset.json", "splits.json", "quality_report.json", "learning-view.json", "evaluation-view.json"):
        if not (dataset_dir / name).is_file():
            rep.error("FILE_MISSING", name, f"缺少 {name}")
    for name in ("runs", "specs", "normalized"):
        if not (dataset_dir / name).is_dir():
            rep.error("FILE_MISSING", f"{name}/", f"缺少 {name}/ 目录")

    if (dataset_dir / CHECKSUMS_FILE).is_file():
        for finding in verify_checksums(dataset_dir):
            if finding.code == "CHECKSUM_NOT_COVERED":
                continue
            rep.findings.append(finding)
        entries, _ = parse_checksums_file(dataset_dir / CHECKSUMS_FILE)
        for rel in sorted(set(iter_package_files(dataset_dir)) - set(entries)):
            rep.error("CHECKSUM_NOT_COVERED", rel, f"载荷 {rel} 未被校验和覆盖")
        rep.check("checksums", "passed" if not rep.has_code("CHECKSUM_") else "failed")
    else:
        rep.check("checksums", "failed", "缺少 checksums.sha256")

    dataset = read_json_file(dataset_dir / "dataset.json", rep, "dataset.json")
    splits = read_json_file(dataset_dir / "splits.json", rep, "splits.json")
    learning = read_json_file(dataset_dir / "learning-view.json", rep, "learning-view.json")
    evaluation = read_json_file(dataset_dir / "evaluation-view.json", rep, "evaluation-view.json")
    quality = read_json_file(dataset_dir / "quality_report.json", rep, "quality_report.json")

    run_refs: dict[str, dict[str, Any]] = {}
    if isinstance(dataset, dict):
        _require_fields(rep, dataset, DATASET_FIELDS, "dataset.json", "dataset")
        if dataset.get("schema_version") not in (None, SCHEMA_VERSION):
            rep.error("SCHEMA_VERSION_UNSUPPORTED", "dataset.json.schema_version", f"{dataset.get('schema_version')!r}")
        _check_local_ref(rep, dataset.get("quality_report_ref"), dataset_dir, "dataset.json.quality_report_ref")
        _check_local_ref(rep, dataset.get("split_ref"), dataset_dir, "dataset.json.split_ref")
        refs = dataset.get("run_refs")
        if not isinstance(refs, list):
            rep.error("TYPE_INVALID", "dataset.json.run_refs", "run_refs 必须是数组")
            refs = []
        for idx, ref in enumerate(refs):
            loc = f"dataset.json.run_refs[{idx}]"
            if not isinstance(ref, dict):
                rep.error("TYPE_INVALID", loc, "run_ref 必须是对象")
                continue
            _require_fields(rep, ref, RUN_REF_FIELDS, loc, "run_ref")
            run_id = ref.get("run_id")
            if not isinstance(run_id, str) or not run_id:
                rep.error("RUN_REF_INVALID", f"{loc}.run_id", "run_id 必须是非空字符串")
                continue
            run_refs[run_id] = ref
            _enum(rep, ref.get("label"), LABELS, f"{loc}.label", "label")
            if ref.get("path") != f"runs/{run_id}":
                rep.warn("RUN_REF_PATH_UNEXPECTED", f"{loc}.path", f"约定为 runs/<run_id>，实际 {ref.get('path')!r}")
            sums = dataset_dir / "runs" / run_id / CHECKSUMS_FILE
            if not sums.is_file():
                rep.error("RUN_PAYLOAD_MISSING", f"runs/{run_id}", "dataset 声明了该 run 但未交付载荷")
            elif is_hex64(ref.get("sha256")) and sha256_file(sums) != ref.get("sha256"):
                rep.error("RUN_REF_HASH_MISMATCH", f"{loc}.sha256", "run 载荷 checksums 字节与 run_ref.sha256 不一致")
            if deep:
                sub = validate_run(dataset_dir / "runs" / run_id)
                if sub.errors:
                    codes = sorted({f.code for f in sub.errors})
                    rep.error("RUN_PACKAGE_INVALID", f"runs/{run_id}", f"载荷自身质检未通过：{codes}")
                for gap in sub.contract_gaps:
                    rep.gap(gap["code"], gap["message"], gap.get("owner", ""), gap.get("needs", ""))
                for item in sub.unverified:
                    rep.unverified_item(item["code"], item["message"], item.get("owner", ""))
    rep.check("dataset_json", "passed" if isinstance(dataset, dict) and not rep.has_code(("DATASET_", "RUN_REF")) else "failed")

    if isinstance(splits, dict):
        _require_fields(rep, splits, SPLITS_FIELDS, "splits.json", "splits")
        occurrences: dict[str, list[str]] = {}
        for split_name in ("train", "validation", "test", "development"):
            ids = splits.get(split_name)
            if not isinstance(ids, list):
                rep.error("TYPE_INVALID", f"splits.json.{split_name}", "必须是 run_id 数组")
                continue
            for run_id in ids:
                if not isinstance(run_id, str):
                    rep.error("TYPE_INVALID", f"splits.json.{split_name}", f"非法 run_id：{run_id!r}")
                    continue
                occurrences.setdefault(run_id, []).append(split_name)
                if run_id not in run_refs:
                    rep.error("SPLIT_UNKNOWN_RUN", f"splits.json.{split_name}", f"{run_id} 未在 dataset.json 登记")
        for run_id, names in sorted(occurrences.items()):
            if len(names) > 1:
                rep.error("SPLIT_OVERLAP", f"splits.json:{run_id}", f"{run_id} 同时出现在 {names}")
        for finding in _grouping_leaks(dataset_dir, run_refs, occurrences):
            rep.findings.append(finding)
        for run_id, names in occurrences.items():
            ref = run_refs.get(run_id, {})
            if "train" in names and ref.get("label") != "normal":
                rep.error("SPLIT_TRAIN_NOT_NORMAL", f"splits.json.train:{run_id}", f"train 只允许 normal，label={ref.get('label')!r}")
        rep.check("splits", "passed" if not rep.has_code(("SPLIT_", "GROUP_")) else "failed", f"{len(occurrences)} 个 run")
    else:
        rep.check("splits", "failed")

    _check_learning_view(rep, dataset_dir, learning, splits, run_refs)
    _check_evaluation_view(rep, dataset_dir, evaluation, splits, run_refs)
    _check_quality_report(rep, quality)
    _check_normalized(rep, dataset_dir, run_refs)

    # --- B 的正式结构校验（可选接入，不替代 F 的业务质检） ----------------
    b_report = _b_dataset_validate(dataset_dir)
    rep.external["dataset_validate"] = b_report
    status = b_report.get("status")
    if status == "passed":
        rep.check(
            "schema_validation",
            "passed",
            "B Dataset.validate: " + ", ".join(b_report.get("checks") or []),
        )
        for item in b_report.get("unchecked_items") or []:
            rep.unverified_item("B_UNCHECKED", str(item), owner="B")
    elif status == "failed":
        for err in b_report.get("errors") or []:
            location = (err.get("context") or {}).get("location", "")
            rep.error(
                "SCHEMA_VALIDATION_FAILED",
                str(location),
                f"{err.get('code')}: {err.get('message')}",
            )
        rep.check("schema_validation", "failed", "B Dataset.validate 未通过")
    else:
        rep.check("schema_validation", "not_checked", str(b_report.get("error", "模块不可导入")))
        rep.unverified_item(
            "SCHEMA_VALIDATOR_NOT_AVAILABLE",
            f"B 的 Dataset.validate 不可用：{b_report.get('error')}",
            owner="B",
        )
    return rep


def _b_dataset_validate(dataset_dir: Path) -> dict[str, Any]:
    """调用 B 的 `gateguard.contracts.Dataset.validate`；不可用或异常时如实记录。"""
    root = Path(__file__).resolve().parents[2]
    src = root / "src"
    try:
        if str(src) not in sys.path:
            sys.path.insert(0, str(src))
        from gateguard.contracts import Dataset  # type: ignore
    except Exception as exc:  # noqa: BLE001 - 任何导入问题都要可见
        return {"status": "not_available", "error": f"{type(exc).__name__}: {exc}"}
    try:
        report = Dataset.validate(dataset_dir)
        payload = report.to_dict() if hasattr(report, "to_dict") else dict(report)
        payload.setdefault("status", "unknown")
        return payload
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "errors": [{"code": "EXCEPTION", "message": f"{type(exc).__name__}: {exc}"}]}


def _check_local_ref(rep: Report, ref: Any, root: Path, locator: str) -> None:
    if not isinstance(ref, dict):
        rep.error("LOCAL_REF_INVALID", locator, "必须是 {id,version,path,sha256} 引用")
        return
    validate_ref(ref, root, locator, rep)


def _grouping_leaks(dataset_dir: Path, run_refs: dict[str, dict[str, Any]], occurrences: dict[str, list[str]]) -> list[Any]:
    from _common import Finding

    findings: list[Any] = []
    groups: dict[str, set[str]] = {}
    for run_id, names in occurrences.items():
        ref = run_refs.get(run_id, {})
        for split_name in names:
            family = ref.get("family_id")
            comparison = ref.get("comparison_id")
            if isinstance(family, str) and family:
                groups.setdefault(f"family:{family}", set()).add(split_name)
            if isinstance(comparison, str) and comparison:
                groups.setdefault(f"comparison:{comparison}", set()).add(split_name)
            metadata = dataset_dir / "runs" / run_id / "metadata.json"
            if metadata.is_file():
                try:
                    payload = json.loads(metadata.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    payload = {}
                for item in payload.get("input_refs") or []:
                    if isinstance(item, dict) and isinstance(item.get("id"), str):
                        groups.setdefault(f"input:{item['id']}", set()).add(split_name)
    for key, names in sorted(groups.items()):
        if len(names) > 1:
            findings.append(
                Finding(
                    "GROUP_SPLIT_LEAK",
                    "error",
                    f"splits.json:{key}",
                    f"{key} 同时出现在 {sorted(names)}；同源/配对/派生 run 必须整组同 split",
                )
            )
    return findings


def _check_learning_view(rep: Report, dataset_dir: Path, view: Any, splits: Any, run_refs: dict[str, dict[str, Any]]) -> None:
    if not isinstance(view, dict):
        rep.check("learning_view", "failed")
        return
    _require_fields(rep, view, LEARNING_VIEW_FIELDS, "learning-view.json", "learning view")
    if view.get("view_kind") != "learning":
        rep.error("VIEW_KIND_INVALID", "learning-view.json.view_kind", f"{view.get('view_kind')!r} != 'learning'")
    for key in ("subject_catalog_ref", "resource_catalog_ref", "constraints_ref", "split_ref"):
        _check_local_ref(rep, view.get(key), dataset_dir, f"learning-view.json.{key}")
    train_ids = set(view.get("train_runs") or [])
    validation_ids = set(view.get("validation_runs") or [])
    test_ids = set((splits or {}).get("test") or [])
    leaked = sorted((train_ids | validation_ids) & test_ids)
    if leaked:
        rep.error("LEARNING_VIEW_LEAK", "learning-view.json", f"学习视图包含 test run：{leaked}")
    allowed = set((splits or {}).get("train") or []) | set((splits or {}).get("validation") or [])
    for run_id in sorted(train_ids | validation_ids):
        if run_id not in run_refs:
            rep.error("VIEW_UNKNOWN_RUN", "learning-view.json", f"{run_id} 未登记")
        elif run_id not in allowed:
            rep.error("VIEW_SPLIT_MISMATCH", "learning-view.json", f"{run_id} 不在 splits 的 train/validation 内")
    normalized = view.get("normalized_refs")
    if not isinstance(normalized, list) or not normalized:
        rep.error("VIEW_NORMALIZED_MISSING", "learning-view.json.normalized_refs", "必须引用规范化载荷")
    else:
        for idx, ref in enumerate(normalized):
            _check_local_ref(rep, ref, dataset_dir, f"learning-view.json.normalized_refs[{idx}]")
    rep.check("learning_view", "passed" if not rep.has_code(("VIEW_", "LEARNING_VIEW")) else "failed")


def _check_evaluation_view(rep: Report, dataset_dir: Path, view: Any, splits: Any, run_refs: dict[str, dict[str, Any]]) -> None:
    if not isinstance(view, dict):
        rep.check("evaluation_view", "failed")
        return
    _require_fields(rep, view, EVALUATION_VIEW_FIELDS, "evaluation-view.json", "evaluation view")
    if view.get("view_kind") != "evaluation":
        rep.error("VIEW_KIND_INVALID", "evaluation-view.json.view_kind", f"{view.get('view_kind')!r} != 'evaluation'")
    for key in ("inventory_ref", "business_spec_ref", "split_ref"):
        _check_local_ref(rep, view.get(key), dataset_dir, f"evaluation-view.json.{key}")
    test_ids = set(view.get("test_runs") or [])
    dev_ids = set(view.get("development_runs") or [])
    if test_ids & dev_ids:
        rep.error("VIEW_RUN_CONFLICT", "evaluation-view.json", "test_runs 与 development_runs 不能重叠")
    train_ids = set((splits or {}).get("train") or [])
    if (test_ids | dev_ids) & train_ids:
        rep.error("LEARNING_VIEW_LEAK", "evaluation-view.json", "评测视图包含 train run")
    for run_id in sorted(test_ids | dev_ids):
        if run_id not in run_refs:
            rep.error("VIEW_UNKNOWN_RUN", "evaluation-view.json", f"{run_id} 未登记")
    rep.check("evaluation_view", "passed" if not rep.has_code(("VIEW_", "LEARNING_VIEW")) else "failed")


def _check_quality_report(rep: Report, quality: Any) -> None:
    if not isinstance(quality, dict):
        rep.check("quality_report", "failed")
        return
    _require_fields(rep, quality, QUALITY_REPORT_FIELDS, "quality_report.json", "quality report")
    checks = quality.get("checks")
    if not isinstance(checks, list):
        rep.error("TYPE_INVALID", "quality_report.json.checks", "checks 必须是数组")
    else:
        for idx, item in enumerate(checks):
            loc = f"quality_report.json.checks[{idx}]"
            if not isinstance(item, dict):
                rep.error("TYPE_INVALID", loc, "必须是对象")
                continue
            for key in ("check_id", "status", "details"):
                if key not in item:
                    rep.error("FIELD_MISSING", f"{loc}.{key}", f"缺少 {key}")
            _enum(rep, item.get("status"), {"passed", "failed", "not_checked"}, f"{loc}.status", "status")
    if not isinstance(quality.get("run_admission"), list):
        rep.error("TYPE_INVALID", "quality_report.json.run_admission", "run_admission 必须是数组")
    rep.check("quality_report", "passed" if not rep.has_code("QUALITY_") else "failed")


def _check_normalized(rep: Report, dataset_dir: Path, run_refs: dict[str, dict[str, Any]]) -> None:
    total = 0
    for run_id in sorted(run_refs):
        path = dataset_dir / "normalized" / run_id / "events.jsonl"
        if not path.is_file():
            rep.error("NORMALIZED_MISSING", f"normalized/{run_id}/events.jsonl", "缺少派生视图")
            continue
        for lineno, item in iter_jsonl(path, rep, f"normalized/{run_id}/events.jsonl"):
            total += 1
            loc = f"normalized/{run_id}/events.jsonl:{lineno}"
            _require_fields(rep, item, NORMALIZED_EVENT_FIELDS, loc, "NormalizedEvent")
            _enum(rep, item.get("normalization_status"), NORMALIZATION_STATUS, f"{loc}.normalization_status", "normalization_status")
            refs = item.get("source_event_refs")
            if not isinstance(refs, list) or not refs:
                rep.error("SOURCE_REF_MISSING", f"{loc}.source_event_refs", "必须非空")
            else:
                for idx, ref in enumerate(refs):
                    for key in ("run_id", "event_id", "path", "line", "sha256"):
                        if key not in ref:
                            rep.error("SOURCE_REF_INVALID", f"{loc}.source_event_refs[{idx}].{key}", f"缺少 {key}")
            if item.get("learning_eligible") is True and item.get("normalization_status") != "usable":
                rep.error("LEARNING_ELIGIBLE_INCONSISTENT", loc, "learning_eligible=true 要求 usable")
    rep.check("normalized", "passed" if total and not rep.has_code(("NORMALIZED_", "SOURCE_REF")) else "failed", f"{total} 条")


# ---------------------------------------------------------------------------
# G1 准入（12 §7 九项）
# ---------------------------------------------------------------------------


GATE_ITEMS: tuple[tuple[str, str], ...] = (
    ("structure_version", "结构与版本"),
    ("integrity", "完整性"),
    ("subject_resource", "主体与资源"),
    ("operation_semantics", "操作语义"),
    ("authorization_truth", "授权真值"),
    ("learning_admission", "学习准入"),
    ("splits", "切分"),
    ("authenticity", "真实性"),
    ("recovery", "恢复"),
)

_GATE_CODES = {
    "structure_version": {"SCHEMA_VERSION_UNSUPPORTED", "FIELD_MISSING", "ENUM_INVALID", "TYPE_INVALID", "RUN_PACKAGE_INVALID", "METADATA_", "SCHEMA_VALIDATION_FAILED"},
    "integrity": {"CHECKSUM_MISMATCH", "CHECKSUM_NOT_COVERED", "CHECKSUM_ENTRY_MISSING_FILE", "SPEC_REF_HASH_MISMATCH", "SPEC_REF_FILE_MISSING"},
    "subject_resource": {"SPEC_REF_MISSING", "RESOURCE_UNKNOWN", "RELATIVE_PATH_INVALID", "RELATIVE_PATH_CROSS_ROOT", "METADATA_TARGET_INVALID"},
    "operation_semantics": {"TARGET_PATH_MISSING", "TARGET_PATH_UNEXPECTED", "RESULT_ERRNO_CONFLICT", "OUTCOME_DUP", "OUTCOME_EMPTY", "OUTCOME_FIELD_MISSING"},
    "authorization_truth": {"BASIS_REF_MISSING", "BASIS_AUTH_UNKNOWN", "BASIS_REF_INVALID"},
    "learning_admission": {"LEARNING_ELIGIBLE_INCONSISTENT", "NORMALIZED_MISSING", "SPLIT_TRAIN_NOT_NORMAL"},
    "splits": {"SPLIT_OVERLAP", "SPLIT_UNKNOWN_RUN", "GROUP_SPLIT_LEAK", "LEARNING_VIEW_LEAK", "VIEW_SPLIT_MISMATCH"},
    "recovery": {"RECOVERY_NO_CHANGE", "DAMAGE_FILES_MISSING"},
}


def gate(dataset_dir: Path, deep: bool = True) -> Report:
    """12 §7：九项准入做成一张表，任一 error 即不准入。"""
    rep = Report(str(dataset_dir), "gate")
    base = validate_dataset(dataset_dir, deep=deep)
    rep.findings.extend(base.findings)
    for gap in base.contract_gaps:
        rep.gap(gap["code"], gap["message"], gap.get("owner", ""), gap.get("needs", ""))
    for item in base.unverified:
        rep.unverified_item(item["code"], item["message"], item.get("owner", ""))

    codes = {f.code for f in rep.errors}

    def status_for(key: str) -> str:
        hit = {code for code in codes if any(code == want or (want.endswith("_") and code.startswith(want)) for want in _GATE_CODES[key])}
        if hit:
            return "failed"
        if key == "authenticity":
            return "failed" if _mixed_evidence(dataset_dir) else "passed"
        return "passed"

    # 未接入项只降级它真正影响的那一项，不整体降级
    downgrade = {
        "structure_version": {"SCHEMA_VALIDATOR_NOT_AVAILABLE"},
        "authorization_truth": {"BUSINESS_SPEC_NOT_APPROVED"},
        "recovery": {"RECOVERY_REPORT_ABSENT"},
    }
    unverified_codes = {u["code"] for u in rep.unverified}
    # 数据集不含 recovery run 时，"恢复"项没有可判定的对象，不能记 passed
    dataset_payload = read_json_file(dataset_dir / "dataset.json", Report(str(dataset_dir), "dataset"), "dataset.json")
    refs = (dataset_payload or {}).get("run_refs") or []
    has_recovery = any(isinstance(ref, dict) and ref.get("label") == "recovery" for ref in refs)
    for key, title in GATE_ITEMS:
        status = status_for(key)
        if key == "recovery" and not has_recovery:
            status = "not_checked"
        if status == "passed" and unverified_codes & downgrade.get(key, set()):
            status = "not_checked"
        rep.check(key, status, title)
    return rep


def _mixed_evidence(dataset_dir: Path) -> bool:
    kinds: set[str] = set()
    for rel in iter_package_files(dataset_dir):
        if not rel.endswith("/events.jsonl") or rel.startswith("normalized/"):
            continue
        try:
            with (dataset_dir / rel).open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(item.get("evidence_kind"), str):
                        kinds.add(item["evidence_kind"])
                    break
        except OSError:
            continue
    return len(kinds) > 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _print_summary(rep: Report, out: Path | None) -> None:
    counts = rep.to_dict()["counts"]
    print(f"[{rep.status.upper()}] {rep.kind}: {rep.target}")
    print(
        f"  error={counts['error']} warning={counts['warning']} "
        f"not_checked={counts['not_checked']} contract_gap={counts['contract_gap']}"
    )
    for check in rep.checks:
        print(f"  check    {check['status']:<11} {check['name']:<24} {check['detail']}")
    for finding in rep.findings[:20]:
        print(f"  - {finding.severity:<7} {finding.code:<28} {finding.locator}: {finding.message}")
    if len(rep.findings) > 20:
        print(f"  ... 其余 {len(rep.findings) - 20} 条见报告")
    for item in rep.unverified:
        print(f"  ~ unverified {item['code']}: {item['message']}")
    if out:
        print(f"  report -> {out}")


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(description="GateGuard 数据质检与 G1 准入（任务 F）")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", type=Path, help="单个 run 包目录")
    group.add_argument("--dataset", type=Path, help="processed dataset 目录")
    group.add_argument("--gate", type=Path, help="按 12 §7 九项给出 G1 准入结论")
    parser.add_argument("--out", type=Path, help="把 JSON 报告写到该路径")
    parser.add_argument("--strict", action="store_true", help="把 warning 也视为失败")
    parser.add_argument("--no-deep", action="store_true", help="dataset 模式不逐个校验载荷")
    args = parser.parse_args(argv)

    if args.run:
        rep = validate_run(args.run)
    elif args.dataset:
        rep = validate_dataset(args.dataset, deep=not args.no_deep)
    else:
        rep = gate(args.gate, deep=not args.no_deep)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rep.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _print_summary(rep, args.out)

    failed = bool(rep.errors) or (args.strict and bool(rep.warnings))
    return EXIT_DATA_INVALID if failed else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
