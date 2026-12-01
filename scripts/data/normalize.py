"""原始事件 → NormalizedEvent 派生视图（任务 F，08 §9.4 / 12 §6）。

只读 raw，另写 `processed/<dataset_id>/normalized/<run_id>/events.jsonl`。
不覆盖原始字节；不 resolve Linux 路径；不猜关联。

派生规则（对应 12 §6 的七条）：
1. 主体由受信 target 登记的 SubjectCatalog 映射，不信 device_id / comm / 自报 phase。
2. 资源由 ResourceCatalog 的 logical_root + root_relative_path + match/recursive/max_depth 匹配。
3. 一条原始事件生成一条派生记录；多 hook 不强行聚合（08：有关联依据才聚合）。
4. 每条记录保留 source_event_refs（run/event/行号/原始 events 文件 hash）。
5. 双路径动作（rename）保留两端；单路径动作 target 为 null。
6. 未解析/冲突标 normalization_status 并写 issues，绝不补造。
7. learning_eligible 只在 train + normal + usable + 成功结果时成立。

用法::

    python scripts/data/normalize.py --run data/raw/normal/<run_id> --split train \\
        --out data/processed/<dataset_id>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import (  # noqa: E402
    EXIT_DATA_INVALID,
    EXIT_OK,
    LOGICAL_ROOTS,
    OPERATIONS,
    SCHEMA_VERSION,
    TRANSFORM_VERSION,
    enable_utf8_stdio,
    iter_jsonl,
    logical_root_of,
    read_json_file,
    rel_to_live,
    Report,
    sha256_file,
    spec_items,
)


# ---------------------------------------------------------------------------
# 规格加载与映射
# ---------------------------------------------------------------------------


class RunSpecs:
    """一次 run 用到的目录/授权/约束，全部来自 manifest.spec_refs。"""

    def __init__(self, root: Path, manifest: dict[str, Any]) -> None:
        self.refs: dict[str, dict[str, Any]] = {}
        self.payloads: dict[str, dict[str, Any]] = {}
        raw_refs = manifest.get("spec_refs")
        if isinstance(raw_refs, dict):
            for key, ref in raw_refs.items():
                if isinstance(ref, dict) and isinstance(ref.get("path"), str):
                    self.refs[key] = ref
                    try:
                        payload = json.loads((root / ref["path"]).read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    if isinstance(payload, dict):
                        self.payloads[key] = payload

    def subjects(self) -> list[dict[str, Any]]:
        return spec_items(self.payloads.get("subject_catalog"), "subject_catalog")

    def resources(self) -> list[dict[str, Any]]:
        return spec_items(self.payloads.get("resource_catalog"), "resource_catalog")

    def subject_by_service(self) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for item in self.subjects():
            service_id, subject_id = item.get("service_id"), item.get("subject_id")
            if isinstance(service_id, str) and isinstance(subject_id, str):
                mapping.setdefault(service_id, subject_id)
        return mapping

    def source_refs(self) -> dict[str, dict[str, Any]]:
        """派生记录要记录的 source_spec_refs（只带确实用到的目录）。"""
        keep = ("subject_catalog", "resource_catalog", "learning_constraints")
        return {key: self.refs[key] for key in keep if key in self.refs}


def resolve_resource(path: Any, specs: RunSpecs) -> tuple[str | None, str | None, dict[str, str] | None]:
    """返回 (resource_id, relative_path, issue)。

    issue 为 None 表示解析成功；否则带 code/message，由调用方决定状态，
    不在此处丢弃事实（12 §6.6：职责外访问本身可能是测试证据）。
    """
    if not isinstance(path, str) or not path:
        return None, None, {"code": "PATH_NULL", "message": "path 为 null，无法映射资源"}
    rel = rel_to_live(path)
    if rel is None:
        return None, None, {"code": "PATH_WITHOUT_LIVE", "message": "路径不含 live/ 标记，无法确定逻辑根"}
    head = rel.split("/", 1)[0]
    if head not in LOGICAL_ROOTS:
        return None, None, {
            "code": "SCOPE_OUTSIDE",
            "message": f"路径位于保护分区外（live/{head}/…）：作为职责外访问证据保留，不进入学习准入",
        }
    tail = rel[len(head) + 1 :] if rel != head else "."
    # 08 §9.2：ResourceCatalog.root_relative_path 相对 live 保护根（示例 config/telemetry/…），
    # 派生 relative_path 相对资源根。最长前缀胜出；同深度多资源判冲突。
    best: list[dict[str, Any]] = []
    best_depth = -1
    for item in specs.resources():
        stem = item.get("root_relative_path")
        if not isinstance(stem, str) or not stem:
            continue
        stem = stem.rstrip("/")
        if stem == ".":
            stem = str(item.get("logical_root") or head)
        if stem != head and not stem.startswith(head + "/"):
            continue
        if rel == stem:
            rest = ""
        elif rel.startswith(stem + "/"):
            rest = rel[len(stem) + 1 :]
        else:
            continue
        depth = 0 if rest == "" else rest.count("/") + 1
        if depth > best_depth:
            best, best_depth = [item], depth
        elif depth == best_depth:
            best.append(item)
    if not best:
        return None, tail, {"code": "RESOURCE_UNRESOLVED", "message": "ResourceCatalog 中没有匹配的登记资源"}
    ids = {str(item.get("resource_id")) for item in best if item.get("resource_id")}
    if len(ids) > 1:
        return None, tail, {"code": "RESOURCE_CONFLICT", "message": f"同一路径命中多个资源 {sorted(ids)}，存在冲突"}
    relative = tail
    stem = str(best[0].get("root_relative_path") or ".")
    stem = stem.rstrip("/")
    if stem == ".":
        stem = str(best[0].get("logical_root") or head)
    relative = "." if rel == stem else rel[len(stem) + 1 :]
    return next(iter(ids)), relative, None


# ---------------------------------------------------------------------------
# 派生
# ---------------------------------------------------------------------------


def normalize_run(
    run_dir: Path,
    *,
    split: str = "train",
    label: str | None = None,
    report: Report | None = None,
) -> tuple[list[dict[str, Any]], Report]:
    """把 run 的原始事件转成 NormalizedEvent 列表。不写盘。"""
    rep = report or Report(str(run_dir), "run")
    manifest = read_json_file(run_dir / "manifest.json", rep, "manifest.json")
    if not isinstance(manifest, dict):
        return [], rep
    label = label or manifest.get("label")
    specs = RunSpecs(run_dir, manifest)
    subject_map = specs.subject_by_service()
    events_sha = sha256_file(run_dir / "events.jsonl") if (run_dir / "events.jsonl").is_file() else None
    run_id = manifest.get("run_id") if isinstance(manifest.get("run_id"), str) else run_dir.name

    records: list[dict[str, Any]] = []
    for lineno, ev in iter_jsonl(run_dir / "events.jsonl", rep, "events.jsonl"):
        issues: list[dict[str, str]] = []
        service_id = ev.get("service_id")
        subject_id = subject_map.get(str(service_id)) if service_id else None
        if subject_id is None:
            issues.append({"code": "SUBJECT_UNMAPPED", "message": "SubjectCatalog 中没有该 service_id 的登记主体"})

        resource_id, relative_path, issue = resolve_resource(ev.get("path"), specs)
        if issue:
            issues.append(issue)
        target_resource_id: str | None = None
        target_relative_path: str | None = None
        if ev.get("operation") == "rename":
            target_resource_id, target_relative_path, target_issue = resolve_resource(ev.get("target_path"), specs)
            if target_issue:
                issues.append({"code": f"TARGET_{target_issue['code']}", "message": target_issue["message"]})

        operation = ev.get("operation")
        codes = {item["code"] for item in issues}
        if operation not in OPERATIONS:
            status = "unsupported"
            issues.append({"code": "OPERATION_UNSUPPORTED", "message": f"operation={operation!r} 不在契约枚举内"})
        elif "RESOURCE_CONFLICT" in codes or "TARGET_RESOURCE_CONFLICT" in codes:
            status = "conflict"
        elif resource_id is None or subject_id is None:
            status = "unresolved"
        elif ev.get("result") == "unknown":
            status = "unresolved"
            issues.append({"code": "RESULT_UNKNOWN", "message": "结果未知，不能作为授权证据"})
        else:
            status = "usable"

        eligible, reasons = _admission(split, label, status, ev)
        issues.extend({"code": code, "message": message} for code, message in reasons)

        records.append(
            {
                "schema_version": SCHEMA_VERSION,
                "normalized_id": f"{run_id}:norm:{lineno:06d}",
                "run_id": run_id,
                "source_event_refs": [
                    {
                        "run_id": run_id,
                        "event_id": ev.get("event_id"),
                        "path": "events.jsonl",
                        "line": lineno,
                        "sha256": events_sha,
                    }
                ],
                "subject_id": subject_id,
                "service_id": service_id,
                "instance_id": ev.get("instance_id"),
                "resource_id": resource_id,
                "relative_path": relative_path,
                "target_resource_id": target_resource_id,
                "target_relative_path": target_relative_path,
                "operation": operation,
                "result": ev.get("result"),
                "errno": ev.get("errno"),
                "ts": ev.get("ts"),
                "monotonic_ns": ev.get("monotonic_ns"),
                "clock_id": ev.get("clock_id"),
                "evidence_kind": ev.get("evidence_kind"),
                "syscall": ev.get("syscall"),
                "operation_id": ev.get("operation_id"),
                "phase": None,
                "normalization_status": status,
                "issues": issues,
                "source_spec_refs": specs.source_refs(),
                "transform_version": TRANSFORM_VERSION,
                "learning_eligible": eligible,
                "exclusion_reasons": [code for code, _ in reasons],
            }
        )
    return records, rep


def _admission(split: str, label: str | None, status: str, ev: dict[str, Any]) -> tuple[bool, list[tuple[str, str]]]:
    """08 §9.4：usable 才可能准入；只在 normal train 且成功结果时准入。"""
    reasons: list[tuple[str, str]] = []
    if status != "usable":
        reasons.append(("NOT_USABLE", f"normalization_status={status}"))
    if label != "normal":
        reasons.append(("NOT_NORMAL", f"label={label!r} 不进入学习准入"))
    if split != "train":
        reasons.append(("NOT_TRAIN", f"split={split!r} 不进入学习准入"))
    if ev.get("result") != "success":
        reasons.append(("NOT_SUCCESS", f"result={ev.get('result')!r} 不能作为授权证据"))
    return (not reasons), reasons


def write_normalized(dataset_root: Path, run_id: str, records: list[dict[str, Any]]) -> Path:
    out_dir = dataset_root / "normalized" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "events.jsonl"
    text = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(description="生成 NormalizedEvent 派生视图（任务 F）")
    parser.add_argument("--run", type=Path, required=True, help="raw run 目录")
    parser.add_argument("--out", type=Path, required=True, help="dataset 根目录（会写 normalized/<run_id>/）")
    parser.add_argument("--split", default="train", choices=["train", "validation", "test", "development"])
    args = parser.parse_args(argv)

    if not (args.run / "manifest.json").is_file():
        print(f"不是 run 包：{args.run}", file=sys.stderr)
        return EXIT_DATA_INVALID
    records, rep = normalize_run(args.run, split=args.split)
    if rep.errors:
        for finding in rep.errors[:10]:
            print(f"  - {finding.code} {finding.locator}: {finding.message}", file=sys.stderr)
        return EXIT_DATA_INVALID
    path = write_normalized(args.out, args.run.name, records)
    usable = sum(1 for r in records if r["normalization_status"] == "usable")
    eligible = sum(1 for r in records if r["learning_eligible"])
    print(f"{len(records)} 条派生记录 -> {path}")
    print(f"  usable={usable} learning_eligible={eligible} unresolved={sum(1 for r in records if r['normalization_status'] != 'usable')}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
