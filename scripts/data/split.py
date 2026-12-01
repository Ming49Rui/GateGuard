"""raw → processed dataset / splits / 双视图（任务 F，08 §9.5、12 §6.1）。

F 唯一维护 data/processed/ 与 data/splits/；raw 只读。流程：

    scan raw → 逐包质检 → 连通分组(family/comparison/输入派生) → 划分
    → 复制 runs（字节） → 去重 specs/ → 规范化派生 → dataset/splits/views/quality
    → 全量 checksums

用法::

    python scripts/data/split.py --raw data/raw --out data/processed/power-v1 \\
        --dataset-id power-v1 --test-family fam-b --validation-family fam-c \\
        --development-family fam-d

规则：同一 family / 同一 comparison 配对 / 同一 input 派生的 run 必须整组同 split；
train 只收通过质检的 normal；开发看过的反例只能进 development。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import (  # noqa: E402
    CHECKSUMS_FILE,
    EXIT_DATA_INVALID,
    EXIT_OK,
    EXIT_PRECONDITION_FAILED,
    LABELS,
    SCHEMA_VERSION,
    SPEC_REF_KEYS,
    TRANSFORM_VERSION,
    Finding,
    Report,
    enable_utf8_stdio,
    sha256_file,
    write_checksums,
)
from normalize import normalize_run, write_normalized  # noqa: E402
from validate import validate_run  # noqa: E402

SPLIT_NAMES = ("train", "validation", "test", "development")


@dataclass
class RunInfo:
    run_id: str
    path: Path
    label: str
    family: str
    service: str
    comparison: str | None
    input_ids: tuple[str, ...]
    input_hashes: tuple[str, ...] = ()
    spec_refs: dict[str, dict[str, Any]] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# 扫描
# ---------------------------------------------------------------------------


def scan_raw(raw: Path) -> tuple[list[RunInfo], list[Finding]]:
    findings: list[Finding] = []
    runs: list[RunInfo] = []
    if not raw.is_dir():
        findings.append(Finding("RAW_DIR_MISSING", "error", str(raw), "raw 目录不存在"))
        return runs, findings

    seen: dict[str, str] = {}
    for label_dir in sorted(p for p in raw.iterdir() if p.is_dir()):
        if label_dir.name not in LABELS:
            findings.append(
                Finding(
                    "RAW_LAYOUT_UNKNOWN",
                    "warning",
                    label_dir.name,
                    f"raw 下出现非契约标签目录 {label_dir.name!r}，已跳过（data/raw/<label>/<run_id>/）",
                )
            )
            continue
        for run_dir in sorted(p for p in label_dir.iterdir() if p.is_dir()):
            manifest = _read_json(run_dir / "manifest.json")
            metadata = _read_json(run_dir / "metadata.json")
            if manifest is None:
                findings.append(
                    Finding("MANIFEST_INVALID", "error", f"{label_dir.name}/{run_dir.name}", "manifest.json 缺失或非法")
                )
                continue
            label = manifest.get("label")
            if label not in LABELS:
                findings.append(
                    Finding("LABEL_INVALID", "error", f"{label_dir.name}/{run_dir.name}", f"label={label!r} 非法")
                )
                continue
            if label != label_dir.name:
                findings.append(
                    Finding(
                        "LABEL_DIR_MISMATCH",
                        "error",
                        f"{label_dir.name}/{run_dir.name}",
                        f"目录 {label_dir.name} 与 manifest.label {label} 不一致",
                    )
                )
            family = manifest.get("family_id")
            if not isinstance(family, str) or not family:
                findings.append(Finding("FAMILY_MISSING", "error", run_dir.name, "缺少 family_id，无法整族划分"))
                continue
            if run_dir.name in seen:
                findings.append(Finding("RUN_ID_DUP", "error", run_dir.name, f"run_id 重复：{seen[run_dir.name]}"))
                continue
            seen[run_dir.name] = label_dir.name
            input_ids = tuple(
                item["id"]
                for item in (metadata or {}).get("input_refs") or []
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            )
            input_hashes = tuple(
                item["sha256"]
                for item in (metadata or {}).get("input_refs") or []
                if isinstance(item, dict) and isinstance(item.get("sha256"), str)
            )
            runs.append(
                RunInfo(
                    run_id=run_dir.name,
                    path=run_dir,
                    label=str(label),
                    family=family,
                    service=str(manifest.get("service_id") or ""),
                    comparison=str((metadata or {}).get("comparison_id") or "") or None,
                    input_ids=input_ids,
                    input_hashes=input_hashes,
                    spec_refs=manifest.get("spec_refs") if isinstance(manifest.get("spec_refs"), dict) else {},
                )
            )
    if not runs and not findings:
        findings.append(Finding("NO_RUNS", "error", str(raw), "raw 下没有可用 run"))
    return runs, findings


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


# ---------------------------------------------------------------------------
# 连通分组 + 划分
# ---------------------------------------------------------------------------


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, item: str) -> str:
        self.parent.setdefault(item, item)
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left: str, right: str) -> None:
        a, b = self.find(left), self.find(right)
        if a != b:
            self.parent[b] = a


def grouping(runs: Iterable[RunInfo]) -> dict[str, str]:
    """返回 {run_id: group_key}：family / comparison / 输入派生 的连通分量。"""
    runs = list(runs)
    uf = _UnionFind()
    for run in runs:
        uf.find(f"run:{run.run_id}")
        uf.union(f"run:{run.run_id}", f"family:{run.family}")
        if run.comparison:
            uf.union(f"run:{run.run_id}", f"comparison:{run.comparison}")
        for input_id in run.input_ids:
            uf.union(f"run:{run.run_id}", f"input:{input_id}")
        for input_hash in run.input_hashes:
            # B 的 LearningDataset 同时按 input-id 与 input-hash 判同源，这里必须一致
            uf.union(f"run:{run.run_id}", f"input-hash:{input_hash}")
    return {run.run_id: uf.find(f"run:{run.run_id}") for run in runs}


def assign_splits(
    runs: Iterable[RunInfo],
    *,
    test_families: Iterable[str] = (),
    validation_families: Iterable[str] = (),
    development_families: Iterable[str] = (),
    test_runs: Iterable[str] = (),
    development_runs: Iterable[str] = (),
) -> tuple[dict[str, str], list[Finding]]:
    runs = list(runs)
    findings: list[Finding] = []
    groups = grouping(runs)

    family_split: dict[str, str] = {}
    for family in test_families:
        family_split[family] = "test"
    for family in validation_families:
        if family in family_split and family_split[family] != "validation":
            findings.append(Finding("FAMILY_CONFLICT", "error", family, "同一 family 被指定为多个 split"))
            continue
        family_split[family] = "validation"
    for family in development_families:
        if family in family_split and family_split[family] != "development":
            findings.append(Finding("FAMILY_CONFLICT", "error", family, "同一 family 被指定为多个 split"))
            continue
        family_split[family] = "development"
    run_split: dict[str, str] = {}
    for run_id in test_runs:
        run_split[run_id] = "test"
    for run_id in development_runs:
        run_split[run_id] = "development"

    known_families = {run.family for run in runs}
    for extra in sorted(set(family_split) - known_families):
        findings.append(Finding("FAMILY_UNKNOWN", "warning", extra, f"指定的 family {extra!r} 不在 raw 中"))

    provisional = {
        run.run_id: run_split.get(run.run_id) or family_split.get(run.family) or "train" for run in runs
    }
    group_split: dict[str, set[str]] = {}
    for run in runs:
        group_split.setdefault(groups[run.run_id], set()).add(provisional[run.run_id])
    conflicts = {key for key, splits in group_split.items() if len(splits) > 1}
    for key in sorted(conflicts):
        members = sorted(run.run_id for run in runs if groups[run.run_id] == key)
        findings.append(
            Finding(
                "GROUP_SPLIT_CONFLICT",
                "error",
                key,
                f"同一连通组（family/comparison/输入派生）被分到多个 split：{members}",
            )
        )

    final: dict[str, str] = {}
    for run in runs:
        if groups[run.run_id] in conflicts:
            continue
        final[run.run_id] = provisional[run.run_id]
        if provisional[run.run_id] == "train" and run.label != "normal":
            findings.append(
                Finding(
                    "FAMILY_NOT_TRAINABLE",
                    "error",
                    run.family,
                    f"family {run.family} 含非 normal run {run.run_id}，必须显式指定 split",
                )
            )
    return final, findings


# ---------------------------------------------------------------------------
# 生成 dataset
# ---------------------------------------------------------------------------


def build_dataset(
    raw: Path,
    out: Path,
    *,
    dataset_id: str | None = None,
    version: str = "1",
    seed: int = 7,
    test_families: Iterable[str] = (),
    validation_families: Iterable[str] = (),
    development_families: Iterable[str] = (),
    test_runs: Iterable[str] = (),
    development_runs: Iterable[str] = (),
    force: bool = False,
) -> Report:
    rep = Report(str(out), "dataset")
    dataset_id = dataset_id or out.name

    runs, scan_findings = scan_raw(raw)
    rep.findings.extend(scan_findings)
    if not runs:
        return rep

    assignment, split_findings = assign_splits(
        runs,
        test_families=test_families,
        validation_families=validation_families,
        development_families=development_families,
        test_runs=test_runs,
        development_runs=development_runs,
    )
    rep.findings.extend(split_findings)
    if rep.errors:
        return rep

    # --- 逐包质检，不合格排除 -------------------------------------------
    accepted: list[RunInfo] = []
    admission: list[dict[str, Any]] = []
    run_reports: dict[str, Any] = {}
    excluded: dict[str, int] = {}
    for run in sorted(runs, key=lambda r: r.run_id):
        sub = validate_run(run.path)
        run_reports[run.run_id] = sub.to_dict()
        for gap in sub.contract_gaps:
            rep.gap(gap["code"], gap["message"], gap.get("owner", ""), gap.get("needs", ""))
        for item in sub.unverified:
            rep.unverified_item(item["code"], item["message"], item.get("owner", ""))
        if sub.errors:
            codes = sorted({f.code for f in sub.errors})
            for code in codes:
                excluded[code] = excluded.get(code, 0) + 1
            admission.append(
                {
                    "run_id": run.run_id,
                    "eligible": False,
                    "reasons": codes,
                    "split": assignment.get(run.run_id),
                    "label": run.label,
                }
            )
            rep.warn("RUN_EXCLUDED", run.run_id, f"质检未通过，已排除：{codes}")
        else:
            accepted.append(run)

    if not accepted:
        rep.error("NO_ACCEPTED_RUNS", "dataset", "没有任何 run 通过质检，dataset 未生成")
        return rep

    baseline: dict[str, str] = {}
    for run in accepted:
        for key in SPEC_REF_KEYS:
            ref = run.spec_refs.get(key)
            if not isinstance(ref, dict):
                continue
            digest = ref.get("sha256")
            if not isinstance(digest, str):
                continue
            previous = baseline.get(key)
            if previous is not None and previous != digest:
                rep.error(
                    "SPEC_BASELINE_MIXED",
                    f"specs.{key}",
                    f"run {run.run_id} 与其它 run 的 {key} hash 不同；同一 dataset 必须同基线",
                )
            else:
                baseline[key] = digest
    if rep.errors:
        return rep

    # --- 落盘 -----------------------------------------------------------
    if out.exists():
        if not force:
            rep.error("DATASET_EXISTS", str(out), "输出目录已存在；确认重建请加 --force")
            return rep
        _safe_rmtree(out)
    (out / "runs").mkdir(parents=True, exist_ok=True)
    (out / "specs").mkdir(parents=True, exist_ok=True)
    (out / "inputs").mkdir(parents=True, exist_ok=True)

    spec_refs: dict[str, dict[str, Any]] = {}
    input_refs: dict[str, dict[str, Any]] = {}
    for run in accepted:
        shutil.copytree(run.path, out / "runs" / run.run_id)  # 字节副本
        # basis.source 若引用包内文件，必须在 dataset 层可解析（B 的校验会真的去读）
        for extra in sorted((run.path / "specs").glob("*")):
            if extra.is_file() and extra.suffix != ".json":
                dest = out / "specs" / extra.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.is_file():
                    shutil.copy2(extra, dest)
        for key, ref in run.spec_refs.items():
            if key in SPEC_REF_KEYS and isinstance(ref, dict):
                spec_refs.setdefault(key, _copy_ref_payload(run.path, out, ref, "specs", keep_name=True))
        for ref in _metadata_input_refs(run.path):
            input_refs.setdefault(str(ref.get("id", "input")), _copy_ref_payload(run.path, out, ref, "inputs"))

    # --- 规范化派生 -----------------------------------------------------
    normalized_refs: list[dict[str, Any]] = []
    counts: dict[str, dict[str, int]] = {}
    for run in accepted:
        split_name = assignment[run.run_id]
        records, norm_rep = normalize_run(out / "runs" / run.run_id, split=split_name, label=run.label)
        for finding in norm_rep.errors:
            rep.error("NORMALIZE_FAILED", f"normalized/{run.run_id}", f"{finding.code}: {finding.message}")
        path = write_normalized(out, run.run_id, records)
        usable = sum(1 for r in records if r["normalization_status"] == "usable")
        eligible = sum(1 for r in records if r["learning_eligible"])
        counts[run.run_id] = {"total": len(records), "usable": usable, "learning_eligible": eligible}
        admission.append(
            {
                "run_id": run.run_id,
                "eligible": True,
                "reasons": [],
                "split": split_name,
                "label": run.label,
                "normalized": counts[run.run_id],
            }
        )
        normalized_refs.append(_local_ref(run.run_id, path, out, "normalized"))

    # --- splits ---------------------------------------------------------
    splits_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": dataset_id,
        "seed": seed,
        "train": sorted(r.run_id for r in accepted if assignment[r.run_id] == "train"),
        "validation": sorted(r.run_id for r in accepted if assignment[r.run_id] == "validation"),
        "test": sorted(r.run_id for r in accepted if assignment[r.run_id] == "test"),
        "development": sorted(r.run_id for r in accepted if assignment[r.run_id] == "development"),
        "grouping": {
            "unit": "connected_component",
            "edges": ["family_id", "comparison_id", "input_ref.id"],
            "groups": _group_summary(accepted, assignment),
        },
        "frozen_at": None,
    }
    _write_json(out / "splits.json", splits_payload)
    split_ref = _local_ref("splits", out / "splits.json", out, "split")

    # --- quality_report -------------------------------------------------
    failed_runs = [entry for entry in admission if not entry["eligible"]]
    quality_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": dataset_id,
        "checks": [
            {"check_id": f"run:{run.run_id}", "status": "passed", "details": {"label": run.label, "split": assignment[run.run_id]}}
            for run in accepted
        ]
        + [
            {"check_id": f"excluded:{entry['run_id']}", "status": "failed", "details": {"reasons": entry["reasons"]}}
            for entry in failed_runs
        ],
        "run_admission": sorted(admission, key=lambda item: item["run_id"]),
        "coverage": _coverage(accepted, counts),
        "excluded_counts": excluded,
        "unchecked_items": [
            {"code": "SCHEMA_VALIDATOR_NOT_WIRED", "reason": "B 的 Dataset.validate 尚未发布", "owner": "B"},
            {"code": "RECOVERY_REPORT", "reason": "恢复报告由 C 生成；缺失时恢复指标记 not_checked", "owner": "C"},
        ],
    }
    _write_json(out / "quality_report.json", quality_payload)
    quality_ref = _local_ref("quality-report", out / "quality_report.json", out, "quality")

    # --- 视图 -----------------------------------------------------------
    train_runs = splits_payload["train"]
    validation_runs = splits_payload["validation"]
    normalized_learning = [ref for ref in normalized_refs if ref["id"] in set(train_runs) | set(validation_runs)]
    learning_view = {
        "schema_version": SCHEMA_VERSION,
        "view_kind": "learning",
        "dataset_id": dataset_id,
        "train_runs": train_runs,
        "validation_runs": validation_runs,
        "normalized_refs": normalized_learning,
        "subject_catalog_ref": spec_refs.get("subject_catalog"),
        "resource_catalog_ref": spec_refs.get("resource_catalog"),
        "constraints_ref": spec_refs.get("learning_constraints"),
        "split_ref": split_ref,
    }
    evaluation_view = {
        "schema_version": SCHEMA_VERSION,
        "view_kind": "evaluation",
        "dataset_id": dataset_id,
        "inventory_ref": spec_refs.get("evaluation_inventory"),
        "business_spec_ref": spec_refs.get("business_spec"),
        "test_runs": splits_payload["test"],
        "development_runs": splits_payload["development"],
        "split_ref": split_ref,
    }
    _write_json(out / "learning-view.json", learning_view)
    _write_json(out / "evaluation-view.json", evaluation_view)

    # --- dataset.json（引用已就位后写） ---------------------------------
    dataset_payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": dataset_id,
        "version": version,
        "run_refs": [
            {
                "run_id": run.run_id,
                "label": run.label,
                "service_id": run.service,
                "family_id": run.family,
                "comparison_id": run.comparison,
                "path": f"runs/{run.run_id}",
                "sha256": sha256_file(out / "runs" / run.run_id / CHECKSUMS_FILE),
            }
            for run in accepted
        ],
        "spec_refs": spec_refs,
        "input_refs": list(input_refs.values()),
        "quality_report_ref": quality_ref,
        "split_ref": split_ref,
        "transform_version": TRANSFORM_VERSION,
    }
    _write_json(out / "dataset.json", dataset_payload)
    write_checksums(out)

    rep.check("dataset_written", "passed", f"{len(accepted)} runs -> {out}")
    rep.info(
        "SPLIT_SUMMARY",
        "splits",
        f"train={len(train_runs)} validation={len(validation_runs)} test={len(splits_payload['test'])} "
        f"development={len(splits_payload['development'])} excluded={sum(excluded.values())}",
    )
    if not splits_payload["test"]:
        rep.warn("TEST_EMPTY", "splits", "test 为空，无法冻结最终测试集")
    return rep


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def _copy_ref_payload(run_dir: Path, out: Path, ref: dict[str, Any], subdir: str, *, keep_name: bool = False) -> dict[str, Any]:
    rel = ref.get("path")
    if not isinstance(rel, str):
        return ref
    source = run_dir / rel
    digest = ref.get("sha256")
    if not source.is_file() or not isinstance(digest, str):
        return ref
    # 规格载荷保留原名：constraints.derived_from 等引用要求路径逐字段相等
    name = Path(rel).name if keep_name else f"{digest[:16]}_{Path(rel).name}"
    dest = out / subdir / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file():
        shutil.copy2(source, dest)
    copy = dict(ref)
    copy["path"] = f"{subdir}/{dest.name}"
    return copy


def _metadata_input_refs(run_dir: Path) -> list[dict[str, Any]]:
    metadata = _read_json(run_dir / "metadata.json") or {}
    refs = metadata.get("input_refs")
    return [ref for ref in refs if isinstance(ref, dict)] if isinstance(refs, list) else []


def _local_ref(rid: str, path: Path, root: Path, version: str) -> dict[str, Any]:
    return {
        "id": str(rid),
        "version": version,
        "path": path.relative_to(root).as_posix(),
        "sha256": sha256_file(path),
    }


def _group_summary(runs: list[RunInfo], assignment: dict[str, str]) -> dict[str, list[str]]:
    groups = grouping(runs)
    summary: dict[str, list[str]] = {}
    for run in runs:
        summary.setdefault(groups[run.run_id], []).append(f"{run.run_id}({assignment.get(run.run_id)})")
    return {key: sorted(value) for key, value in sorted(summary.items())}


def _coverage(runs: list[RunInfo], counts: dict[str, dict[str, int]]) -> dict[str, Any]:
    by_service: dict[str, dict[str, int]] = {}
    for run in runs:
        entry = by_service.setdefault(run.service or "unknown", {"runs": 0, "normalized": 0})
        entry["runs"] += 1
        entry["normalized"] += counts.get(run.run_id, {}).get("total", 0)
    return {"by_service": by_service, "by_operation": {}, "phase": "unknown"}


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _safe_rmtree(path: Path) -> None:
    resolved = path.resolve()
    if len(resolved.parts) < 3 or resolved == resolved.anchor:
        raise SystemExit(f"拒绝删除过浅或根路径：{resolved}")
    shutil.rmtree(resolved)


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(description="生成 processed dataset 与划分（任务 F）")
    parser.add_argument("--raw", type=Path, default=Path("data/raw"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dataset-id", dest="dataset_id", default=None)
    parser.add_argument("--version", default="1")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--test-family", action="append", default=[])
    parser.add_argument("--validation-family", action="append", default=[])
    parser.add_argument("--development-family", action="append", default=[])
    parser.add_argument("--test-run", action="append", default=[])
    parser.add_argument("--development-run", action="append", default=[])
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    rep = build_dataset(
        args.raw,
        args.out,
        dataset_id=args.dataset_id,
        version=args.version,
        seed=args.seed,
        test_families=args.test_family,
        validation_families=args.validation_family,
        development_families=args.development_family,
        test_runs=args.test_run,
        development_runs=args.development_run,
        force=args.force,
    )
    counts = rep.to_dict()["counts"]
    print(f"[{rep.status.upper()}] {rep.target}")
    print(f"  error={counts['error']} warning={counts['warning']} not_checked={counts['not_checked']}")
    for finding in rep.findings[:30]:
        print(f"  - {finding.severity:<7} {finding.code:<26} {finding.locator}: {finding.message}")
    if rep.errors:
        return EXIT_PRECONDITION_FAILED if any(f.code == "DATASET_EXISTS" for f in rep.errors) else EXIT_DATA_INVALID
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
