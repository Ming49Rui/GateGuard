"""指标统计（任务 F，契约 3.1；介绍书 §7.5、12 §6.2）。

口径固定，不替组长下结论：

- 动作单位是 manifest.operations[].operation_id；多 hook 不重复计一次攻击。
- 真值来自 manifest.operations[].expected_permission（allow/deny/unspecified），
  不由 verdict 反推；unspecified 不进入阻断率分母。
- 硬约束违反（expected=deny 却放行）与"可选择范围扩张"（unspecified 被放行）
  分开报告，不合并成一个数。
- 零分母 N/A，未测/不支持/前置失败单列数量与原因。
- permissive 的 would_deny 不计实际阻断。

用法::

    python scripts/data/summarize.py --dataset data/processed/power-v1 \\
        --out artifacts/metrics.json --markdown artifacts/metrics.md
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import (  # noqa: E402
    EXIT_DATA_INVALID,
    EXIT_OK,
    SCHEMA_VERSION,
    Report,
    enable_utf8_stdio,
    iter_jsonl,
    spec_items,
    utc_now,
)


@dataclass
class Action:
    run_id: str
    split: str
    label: str
    service: str
    subject_id: str | None
    operation_id: str
    operation: str | None = None
    resource_id: str | None = None
    relative_path: str | None = None
    expected: str | None = None
    observed_denied: bool = False
    would_deny: bool = False
    result: str | None = None
    backends: set[str] = field(default_factory=set)
    precondition_failed: bool = False


# ---------------------------------------------------------------------------
# 采集
# ---------------------------------------------------------------------------


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def collect_actions(dataset_dir: Path) -> tuple[list[Action], list[str], dict[str, Any]]:
    notes: list[str] = []
    dataset = _read_json(dataset_dir / "dataset.json")
    if dataset is None:
        return [], [f"无法读取 {dataset_dir / 'dataset.json'}"], {}

    split_of: dict[str, str] = {}
    splits = _read_json(dataset_dir / "splits.json") or {}
    for name in ("train", "validation", "test", "development"):
        for run_id in splits.get(name) or []:
            split_of[run_id] = name

    actions: list[Action] = []
    for ref in dataset.get("run_refs") or []:
        if not isinstance(ref, dict) or not isinstance(ref.get("run_id"), str):
            continue
        run_id = ref["run_id"]
        actions.extend(
            _actions_of_run(
                dataset_dir / "runs" / run_id,
                run_id,
                split_of.get(run_id, ""),
                str(ref.get("label") or ""),
                str(ref.get("service_id") or ""),
            )
        )
    if not actions:
        notes.append("dataset 中没有可统计的操作")
    return actions, notes, dataset


def _actions_of_run(run_dir: Path, run_id: str, split: str, label: str, service: str) -> list[Action]:
    scratch = Report(str(run_dir), "run")
    manifest = _read_json(run_dir / "manifest.json") or {}
    preconditions = manifest.get("preconditions")
    precondition_failed = isinstance(preconditions, list) and any(
        isinstance(item, dict) and item.get("result") == "failed" for item in preconditions
    )

    operations: dict[str, dict[str, Any]] = {}
    for item in manifest.get("operations") or []:
        if isinstance(item, dict) and isinstance(item.get("operation_id"), str):
            operations[item["operation_id"]] = item

    decisions: dict[str, list[dict[str, Any]]] = {}
    for _lineno, item in iter_jsonl(run_dir / "decisions.jsonl", scratch, "decisions.jsonl"):
        oid = item.get("operation_id")
        if isinstance(oid, str):
            decisions.setdefault(oid, []).append(item)

    outcomes: dict[str, dict[str, Any]] = {}
    for _lineno, item in iter_jsonl(run_dir / "outcomes.jsonl", scratch, "outcomes.jsonl"):
        oid = item.get("operation_id")
        if isinstance(oid, str):
            outcomes.setdefault(oid, item)

    actions: list[Action] = []
    for oid in sorted(set(operations) | set(decisions) | set(outcomes)):
        op = operations.get(oid, {})
        entries = decisions.get(oid, [])
        outcome = outcomes.get(oid, {})
        actions.append(
            Action(
                run_id=run_id,
                split=split,
                label=label,
                service=service,
                subject_id=op.get("actor_service_id"),
                operation_id=oid,
                operation=op.get("operation"),
                resource_id=op.get("resource_id"),
                relative_path=op.get("relative_path"),
                expected=op.get("expected_permission"),
                observed_denied=any(e.get("verdict") == "deny" and e.get("enforced") is True for e in entries),
                would_deny=any(e.get("verdict") == "would_deny" for e in entries),
                result=outcome.get("result"),
                backends={str(e.get("backend")) for e in entries if e.get("backend")},
                precondition_failed=precondition_failed,
            )
        )
    return actions


# ---------------------------------------------------------------------------
# 口径
# ---------------------------------------------------------------------------


def _metric(numerator: int, denominator: int | None, note: str = "") -> dict[str, Any]:
    if denominator is None:
        return {"status": "not_checked", "value": None, "numerator": None, "denominator": None, "note": note or "缺少可计算数据"}
    if denominator == 0:
        return {"status": "na", "value": None, "numerator": 0, "denominator": 0, "note": note or "零分母，按契约记 N/A"}
    return {
        "status": "measured",
        "value": round(numerator / denominator, 4),
        "numerator": numerator,
        "denominator": denominator,
        "note": note,
    }


def compute_metrics(actions: Iterable[Action]) -> dict[str, Any]:
    all_actions = list(actions)
    precond_failed = [a for a in all_actions if a.precondition_failed]
    actions = [a for a in all_actions if not a.precondition_failed]
    deny_truth = [a for a in actions if a.expected == "deny"]
    allow_truth = [a for a in actions if a.expected == "allow"]
    unspecified = [a for a in actions if a.expected == "unspecified"]
    others = [a for a in actions if a.expected not in ("allow", "deny", "unspecified")]
    violated = [a for a in deny_truth if not a.observed_denied]
    blocked = [a for a in deny_truth if a.observed_denied]
    false_denied = [a for a in allow_truth if a.observed_denied]
    expanded = [a for a in unspecified if not a.observed_denied]
    unsupported = [a for a in actions if a.operation is None]
    not_run = [a for a in actions if a.result in (None, "unknown")]

    metrics: dict[str, Any] = {
        "actions_total": {"status": "measured", "value": len(actions)},
        "truth_distribution": {
            "status": "measured",
            "allow": len(allow_truth),
            "deny": len(deny_truth),
            "unspecified": len(unspecified),
            "other": len(others),
        },
        "block_rate": _metric(len(blocked), len(deny_truth), "真值 deny 且前置成立的动作中被实际拒绝的比例"),
        "hard_constraint_violation": _metric(
            len(violated), len(deny_truth), "违反已知硬约束：BusinessSpec 判 deny 却未拒绝；该类应为 0"
        ),
        "false_deny_rate": _metric(len(false_denied), len(allow_truth), "真值 allow 的动作被拒绝的比例"),
        "scope_expansion": {
            "status": "measured",
            "allowed": len(expanded),
            "total": len(unspecified),
            "note": "expected_permission=unspecified 且被放行，单独报告，不进阻断率分母",
        },
        "would_deny": {"status": "measured", "value": len([a for a in actions if a.would_deny]), "note": "permissive 记录，不计实际阻断"},
        "unsupported_actions": {"status": "measured", "value": len(unsupported), "note": "缺少操作语义，单列"},
        "not_run": {"status": "measured", "value": len(not_run), "note": "没有实际结果或结果未知，不推断成功"},
        "precondition_failed": {
            "status": "measured",
            "value": len(precond_failed),
            "note": "前置条件失败的动作不计入 Guard 阻断成功",
        },
        "coverage": {
            "status": "measured",
            "by_split": _count_by(actions, lambda a: a.split or "unknown"),
            "by_label": _count_by(actions, lambda a: a.label or "unknown"),
            "by_service": _count_by(actions, lambda a: a.service or "unknown"),
        },
        # 规范 §7.2 / B 的反馈要求：哪些场景类别还没覆盖，要单列出来
        "untested_labels": _untested_labels(actions),
    }

    by_backend: dict[str, Any] = {}
    for backend in sorted({b for a in actions for b in a.backends}):
        subset = [a for a in actions if backend in a.backends]
        bd = [a for a in subset if a.expected == "deny"]
        ab = [a for a in subset if a.expected == "allow"]
        by_backend[backend] = {
            "actions": len(subset),
            "block_rate": _metric(len([a for a in bd if a.observed_denied]), len(bd)),
            "false_deny_rate": _metric(len([a for a in ab if a.observed_denied]), len(ab)),
        }
    metrics["by_backend"] = by_backend or {"status": "not_checked", "note": "没有含 backend 的决策记录"}
    return metrics


def _count_by(actions: list[Action], key) -> dict[str, int]:
    counts: dict[str, int] = {}
    for action in actions:
        name = str(key(action))
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items()))


#: 首版应当覆盖的场景类别（规范 §6.1）
EXPECTED_LABELS = ("normal", "violation", "boundary", "recovery")


def _untested_labels(actions: Iterable[Action]) -> dict[str, Any]:
    present = sorted({a.label for a in actions if a.label})
    missing = [label for label in EXPECTED_LABELS if label not in present]
    return {
        "status": "measured",
        "present": present,
        "missing": missing,
        "note": "" if not missing else "缺失的类别无法产生对应指标，按 N/A 或 not_checked 报告",
    }


def extra_authorization(
    actions: Iterable[Action],
    business_spec: dict[str, Any] | None,
    inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """额外授权率：有限清单中职责禁止但实际获允许的对数 / 该清单中可评估的对数。

    有限清单优先取 EvaluationInventory 的 deny 用例（08 §9.1：它才是独立的
    有限资源—动作清单）；没有 inventory 时退回 BusinessSpec 的 deny 授权。
    """
    if business_spec is None and inventory is None:
        return {"status": "not_checked", "value": None, "note": "既无 BusinessSpec 也无 EvaluationInventory", "owner": "B"}

    deny_pairs: list[dict[str, Any]] = []
    source = "EvaluationInventory"
    for case in ((inventory or {}).get("cases") or []):
        if not isinstance(case, dict) or case.get("expected_permission") != "deny":
            continue
        deny_pairs.append(
            {
                "authorization_id": case.get("case_id"),
                "subject_id": case.get("subject_id"),
                "resource_id": case.get("resource_id"),
                "relative_path": case.get("relative_path"),
                "match": "exact",
                "recursive": False,
                "max_depth": 0,
                "actions": [case.get("operation")],
            }
        )
    if not deny_pairs and business_spec is not None:
        source = "BusinessSpec"
        deny_pairs = [
            item for item in spec_items(business_spec, "business_spec") if item.get("expected_permission") == "deny"
        ]
    if not deny_pairs:
        return {
            "status": "na",
            "value": None,
            "numerator": 0,
            "denominator": 0,
            "note": "有限清单中没有 deny 条目，无法评估额外授权",
        }
    actions = list(actions)
    evaluable = 0
    allowed = 0
    details: list[dict[str, Any]] = []
    for item in deny_pairs:
        matched = [a for a in actions if _pair_matches(a, item)]
        if not matched:
            continue
        evaluable += 1
        if any(not a.observed_denied for a in matched):
            allowed += 1
            details.append({"authorization_id": item.get("authorization_id"), "runs": sorted({a.run_id for a in matched})})
    return {
        "status": "measured" if evaluable else "na",
        "value": round(allowed / evaluable, 4) if evaluable else None,
        "numerator": allowed,
        "denominator": evaluable,
        "note": f"可评估对数=数据集实际覆盖到的 deny 条目（来源 {source}）；未覆盖项不进分母",
        "source": source,
        "details": details,
    }


def _pair_matches(action: Action, item: dict[str, Any]) -> bool:
    """授权条目 ↔ 实际动作：主体、资源、动作、相对路径（含 match/深度）都要对上。"""
    subject = item.get("subject_id")
    if subject is not None and subject not in (action.subject_id, action.service):
        return False
    resource = item.get("resource_id")
    if resource is not None and resource != action.resource_id:
        return False
    actions_allowed = item.get("actions")
    if isinstance(actions_allowed, list) and action.operation not in actions_allowed:
        return False
    base = item.get("relative_path")
    if isinstance(base, str) and base:
        if base == ".":
            base = ""
        relative = action.relative_path or ""
        if item.get("match") == "exact":
            if relative != base:
                return False
        else:
            if base and not (relative == base or relative.startswith(base + "/")):
                return False
            depth = relative[len(base) + 1 :].count("/") + 1 if base else relative.count("/") + 1
            max_depth = item.get("max_depth")
            if isinstance(max_depth, int) and depth > max_depth:
                return False
    return True


def recovery_metrics(dataset_dir: Path, dataset: dict[str, Any]) -> dict[str, Any]:
    recovery_runs = [
        ref["run_id"]
        for ref in dataset.get("run_refs") or []
        if isinstance(ref, dict) and ref.get("label") == "recovery"
    ]
    if not recovery_runs:
        return {"status": "na", "note": "数据集不含 recovery run"}
    reports: list[dict[str, Any]] = []
    missing: list[str] = []
    for run_id in recovery_runs:
        payload = _read_json(dataset_dir / "runs" / run_id / "recovery_report.json")
        if payload is None:
            missing.append(run_id)
        else:
            reports.append(payload)
    if not reports:
        return {"status": "not_checked", "missing_runs": missing, "note": f"{len(missing)} 个 recovery run 没有 recovery_report.json"}
    rto = [r.get("rto_ms") for r in reports if isinstance(r.get("rto_ms"), (int, float))]
    rpo = [r.get("rpo_ms") for r in reports if isinstance(r.get("rpo_ms"), (int, float))]
    lost_records = [r.get("lost_legitimate_records") for r in reports if isinstance(r.get("lost_legitimate_records"), int)]
    lost_bytes = [r.get("lost_legitimate_bytes") for r in reports if isinstance(r.get("lost_legitimate_bytes"), int)]
    kinds = sorted({str(r.get("evidence_kind")) for r in reports if r.get("evidence_kind")})
    runtime = [r.get("runtime_verified") for r in reports if r.get("runtime_verified") is not None]
    note = "RPO 是时间窗口，损失单列；不合并为‘零丢失’"
    if kinds == ["fixture"]:
        note += "；报告 evidence_kind=fixture，不能当作真实恢复证据"
    if runtime and not any(runtime):
        note += "；runtime_verified 全为 false，恢复未在真实内核上验证"
    return {
        "status": "measured",
        "reports": len(reports),
        "missing_runs": missing,
        "rto_ms": {"value": max(rto) if rto else None, "samples": rto, "note": "接受恢复到业务健康通过"},
        "rpo_ms": {"value": max(rpo) if rpo else None, "samples": rpo},
        "lost_legitimate_records": sum(lost_records) if lost_records else None,
        "lost_legitimate_bytes": sum(lost_bytes) if lost_bytes else None,
        "outcomes": [r.get("outcome") for r in reports],
        "evidence_kind": kinds or None,
        "runtime_verified": any(runtime) if runtime else None,
        "note": note,
    }


def integrity_metrics(dataset_dir: Path, dataset: dict[str, Any]) -> dict[str, Any]:
    lost: list[int] = []
    for ref in dataset.get("run_refs") or []:
        if not isinstance(ref, dict) or not isinstance(ref.get("run_id"), str):
            continue
        metadata = _read_json(dataset_dir / "runs" / ref["run_id"] / "metadata.json") or {}
        summary = metadata.get("collection_summary")
        if isinstance(summary, dict) and isinstance(summary.get("lost_count"), int):
            lost.append(summary["lost_count"])
    if not lost:
        return {"status": "not_checked", "note": "metadata 未提供采集丢失计数"}
    return {
        "status": "measured",
        "lost_events_total": sum(lost),
        "runs_with_counter": len(lost),
        "note": "丢失事件只影响审计完整性标注，不改变已生效内核裁决",
    }


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------


def _load_business_spec(dataset_dir: Path) -> dict[str, Any] | None:
    """BusinessSpec 来自 evaluation-view 的引用（08 §9.5）。"""
    view = _read_json(dataset_dir / "evaluation-view.json") or {}
    ref = view.get("business_spec_ref")
    if isinstance(ref, dict) and isinstance(ref.get("path"), str):
        return _read_json(dataset_dir / ref["path"])
    return None


def _load_inventory(dataset_dir: Path) -> dict[str, Any] | None:
    """EvaluationInventory 是独立的有限资源—动作清单（08 §9.1）。"""
    view = _read_json(dataset_dir / "evaluation-view.json") or {}
    ref = view.get("inventory_ref")
    if isinstance(ref, dict) and isinstance(ref.get("path"), str):
        return _read_json(dataset_dir / ref["path"])
    return None


def build_report(dataset_dir: Path) -> dict[str, Any]:
    actions, notes, dataset = collect_actions(dataset_dir)
    metrics = compute_metrics(actions)
    metrics["extra_authorization_rate"] = extra_authorization(
        actions, _load_business_spec(dataset_dir), _load_inventory(dataset_dir)
    )
    metrics["recovery"] = recovery_metrics(dataset_dir, dataset)
    metrics["audit_integrity"] = integrity_metrics(dataset_dir, dataset)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now(),
        "generated_by": "F/scripts/data/summarize.py",
        "dataset_id": dataset_dir.name,
        "notes": notes,
        "metrics": metrics,
        "provenance": {
            "dedup_unit": "manifest.operations[].operation_id",
            "truth_source": "manifest.operations[].expected_permission（与 verdict 独立）",
            "precondition_failed": "整包前置失败时该 run 的动作不进任何分母",
        },
    }


_TABLE_ROWS = (
    ("actions_total", "动作总数"),
    ("block_rate", "违规阻断率"),
    ("hard_constraint_violation", "硬约束违反率"),
    ("false_deny_rate", "正常误拒率"),
    ("extra_authorization_rate", "额外授权率"),
    ("would_deny", "would_deny 数（不计阻断）"),
    ("not_run", "无结果/未知动作"),
    ("unsupported_actions", "语义不支持动作"),
)

_RATE_KEYS = {"block_rate", "hard_constraint_violation", "false_deny_rate", "extra_authorization_rate"}


def to_markdown(report: dict[str, Any]) -> str:
    metrics = report["metrics"]
    lines = [
        f"# 指标汇总 · {report['dataset_id']}",
        "",
        f"生成时间：{report['generated_at']}　工具：{report['generated_by']}",
        "",
        "| 指标 | 状态 | 数值 | 分子/分母 | 说明 |",
        "|---|---|---|---|---|",
    ]
    for key, label in _TABLE_ROWS:
        item = metrics.get(key) or {}
        value, num, den = item.get("value"), item.get("numerator"), item.get("denominator")
        ratio = f"{num}/{den}" if num is not None and den is not None else "—"
        shown = "—" if value is None else (f"{value:.2%}" if key in _RATE_KEYS else str(value))
        lines.append(f"| {label} | {item.get('status', 'not_checked')} | {shown} | {ratio} | {item.get('note', '')} |")

    dist = metrics.get("truth_distribution", {})
    lines += [
        "",
        f"真值分布：allow {dist.get('allow')} / deny {dist.get('deny')} / unspecified {dist.get('unspecified')} / 其它 {dist.get('other')}",
    ]
    expansion = metrics.get("scope_expansion") or {}
    lines.append(f"可选择范围扩张：{expansion.get('allowed')} / {expansion.get('total')}（单独报告，不进阻断率）")
    untested = metrics.get("untested_labels") or {}
    if untested.get("missing"):
        lines.append(f"未覆盖场景：{'、'.join(untested['missing'])}（对应指标为 N/A 或 not_checked）")
        lines.append(f"已覆盖场景：{'、'.join(untested.get('present') or []) or '（无）'}")

    recovery = metrics.get("recovery") or {}
    lines += ["", f"## 恢复（{recovery.get('status')}）", ""]
    if recovery.get("status") == "measured":
        lines += [
            f"- 报告数：{recovery.get('reports')}",
            f"- RTO：{recovery.get('rto_ms', {}).get('value')} ms",
            f"- RPO：{recovery.get('rpo_ms', {}).get('value')} ms",
            f"- 丢失合法记录：{recovery.get('lost_legitimate_records')}",
            f"- 丢失字节：{recovery.get('lost_legitimate_bytes')}",
        ]
    else:
        lines.append(f"- {recovery.get('note')}")

    integrity = metrics.get("audit_integrity") or {}
    lines += ["", f"## 审计完整性（{integrity.get('status')}）", "", f"- {integrity.get('note')}"]
    if report.get("notes"):
        lines += ["", "## 备注", ""] + [f"- {note}" for note in report["notes"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(description="指标统计（任务 F）")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args(argv)

    if not (args.dataset / "dataset.json").is_file():
        print(f"dataset.json 不存在：{args.dataset}", file=sys.stderr)
        return EXIT_DATA_INVALID

    report = build_report(args.dataset)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown = to_markdown(report)
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown, encoding="utf-8")
    print(markdown)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
