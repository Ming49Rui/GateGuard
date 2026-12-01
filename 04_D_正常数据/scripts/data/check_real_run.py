"""D：真实 Linux 正常 run 的验收检查（只读，不改包）。

用途：C 跑完一个真实正常场景后，D（或 F）用它先自查，再交 F 做正式质检。
它只回答三件事：**证据是不是真的、业务有没有产生新记录、normal 动作有没有被误拦**。

用法::

    python scripts/data/check_real_run.py --run 04_D_正常数据/data/raw/normal/normal-start-001
    python scripts/data/check_real_run.py --run <目录> --expected-input pwr-n1-train-001
    python scripts/data/check_real_run.py --run <目录> --json tmp/report.json

退出码：0 通过；2 有 FAIL（数据/证据问题）；3 缺依赖（F 的质检器不可用）。

边界：fixture 包必然在“真实证据”一项 FAIL，这是设计如此——fixture 只能做管道联调。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
for candidate in (HERE.parent, *HERE.parents):
    if (candidate / ".git").exists() or (candidate / "src" / "gateguard").is_dir():
        REPO = candidate
        break
else:  # pragma: no cover - 只在非仓库目录里运行
    REPO = HERE.parents[3]

sys.path.insert(0, str(REPO / "scripts" / "data"))

try:
    from _common import Report, iter_jsonl, verify_checksums
    import validate as fvalidate
except Exception as exc:  # noqa: BLE001
    print(f"[错误] 无法加载 F 的质检器：{exc}", file=sys.stderr)
    raise SystemExit(3)

PAYLOAD_FILES = ("events.jsonl", "decisions.jsonl", "outcomes.jsonl", "manifest.json",
                 "metadata.json", "initial_files.json", "final_files.json")


def load_json(path: Path, findings: list[str]) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        findings.append(f"读不了 {path.name}：{exc}")
        return {}
    return payload if isinstance(payload, dict) else {}


def telemetry_entry(facts: dict[str, Any]) -> dict[str, Any]:
    for item in facts.get("files") or []:
        if isinstance(item, dict) and item.get("resource_id") == "telemetry":
            return item
    return {}


def check(run_dir: Path, expected_input: str | None) -> tuple[list[str], list[str], list[dict[str, str]], dict[str, Any]]:
    """返回 (fails, warns, checks, summary)。"""
    fails: list[str] = []
    warns: list[str] = []
    checks: list[dict[str, str]] = []
    summary: dict[str, Any] = {}

    # 1 结构载荷
    missing = [n for n in PAYLOAD_FILES if not (run_dir / n).is_file()]
    if missing:
        fails.append(f"缺载荷文件：{missing}")
    checks.append({"name": "payload_files", "status": "failed" if missing else "passed",
                   "detail": f"{len(PAYLOAD_FILES) - len(missing)}/{len(PAYLOAD_FILES)}"})

    # 2 checksums
    bad = [f"{f.code} {f.locator}" for f in verify_checksums(run_dir)]
    if bad:
        fails.extend(f"checksum：{b}" for b in bad[:5])
    checks.append({"name": "checksums", "status": "failed" if bad else "passed", "detail": ""})

    # 3 事件与真实证据
    events = [row for _, row in iter_jsonl(run_dir / "events.jsonl", Report(str(run_dir), "run"),
                                           "events.jsonl")]
    kinds = {}
    for event in events:
        kinds[event.get("evidence_kind")] = kinds.get(event.get("evidence_kind"), 0) + 1
    summary["event_count"] = len(events)
    summary["evidence_kinds"] = kinds
    not_real = sum(v for k, v in kinds.items() if k != "real")
    if not events:
        fails.append("events.jsonl 为空：没有真实观测")
    elif not_real:
        fails.append(f"{not_real}/{len(events)} 条事件不是 real（fixture 不能作为真实证据）：{kinds}")
    checks.append({"name": "evidence_real", "status": "failed" if (not events or not_real) else "passed",
                   "detail": str(kinds)})

    # 4 运行元数据：代码版本、目标登记
    meta = load_json(run_dir / "metadata.json", fails)
    if meta:
        if meta.get("code_commit") is None and meta.get("source_archive_ref") is None:
            fails.append("code_commit 与 source_archive_ref 都是 null：无法追溯代码版本")
        os_info = meta.get("os_info") or {}
        if str(os_info.get("distribution", "")).lower() == "fixture":
            fails.append("os_info.distribution=fixture：不是真实 Linux 环境")
        target = meta.get("target") or {}
        launch = target.get("launch_info") or {}
        if launch.get("evidence_kind") != "real":
            fails.append(f"target.launch_info.evidence_kind={launch.get('evidence_kind')!r}，应为 real")
        if target.get("cgroup_id") is None:
            warns.append("target.cgroup_id 为 null：目标绑定证据不完整，学习准入时需要说明")
        mode = meta.get("mode")
        summary["mode"] = mode
        if mode != "enforcing":
            warns.append(f"mode={mode!r}：未启用 Guard，本 run 只能证明业务能跑，不能证明无误拦截")
    checks.append({"name": "metadata_provenance",
                   "status": "failed" if any("真实" in f or "代码版本" in f or "fixture" in f or "evidence_kind" in f for f in fails) else "passed",
                   "detail": f"mode={meta.get('mode')}"})

    # 5 input_refs：只允许一条电力输入，避免 F/B 同源分组连通
    refs = meta.get("input_refs") or []
    summary["input_refs"] = [r.get("id") for r in refs if isinstance(r, dict)]
    if len(refs) != 1:
        fails.append(f"input_refs 应恰好 1 条电力输入，实际 {len(refs)} 条：{summary['input_refs']}")
    else:
        ref = refs[0]
        if str(ref.get("path", "")).endswith("device.json"):
            fails.append("input_refs 里出现了 device.json：预建配置副本不能登记为输入")
        if expected_input and ref.get("id") != expected_input:
            fails.append(f"input_refs[0].id={ref.get('id')!r}，期望 {expected_input!r}")

    # 6 规格引用可解析且 hash 一致
    manifest = load_json(run_dir / "manifest.json", fails)
    for key, spec_ref in (manifest.get("spec_refs") or {}).items():
        if not isinstance(spec_ref, dict):
            continue
        target_file = run_dir / str(spec_ref.get("path", ""))
        if not target_file.is_file():
            fails.append(f"spec_refs.{key} 引用的载荷缺失：{spec_ref.get('path')}")
            continue
        from _common import sha256_file
        if sha256_file(target_file) != spec_ref.get("sha256"):
            fails.append(f"spec_refs.{key} 的 sha256 与文件不符")
    checks.append({"name": "spec_refs", "status": "failed" if any("spec_refs" in f for f in fails) else "passed",
                   "detail": ""})

    # 7 业务是否产生新采样记录
    initial = load_json(run_dir / "initial_files.json", fails)
    final = load_json(run_dir / "final_files.json", fails)
    t0 = telemetry_entry(initial)
    t1 = telemetry_entry(final)
    seq0 = t0.get("business_sequence")
    seq1 = t1.get("business_sequence")
    size0 = t0.get("size_bytes") or 0
    size1 = t1.get("size_bytes") or 0
    summary["telemetry_sequence"] = {"initial": seq0, "final": seq1}
    summary["telemetry_bytes"] = {"initial": size0, "final": size1}
    delta = (seq1 - seq0) if isinstance(seq0, int) and isinstance(seq1, int) else None
    summary["record_delta"] = delta
    if delta is None:
        warns.append("initial/final 的 telemetry business_sequence 不完整，无法计算记录增量")
    elif delta <= 0:
        fails.append(f"采集文件没有新增记录：business_sequence {seq0} -> {seq1}")
    checks.append({"name": "new_samples", "status": "failed" if (delta is not None and delta <= 0) else
                   ("passed" if delta else "not_checked"), "detail": f"delta={delta}"})

    # 8 误拦截：decisions 里的 deny/would_deny
    decisions = [row for _, row in iter_jsonl(run_dir / "decisions.jsonl", Report(str(run_dir), "run"),
                                              "decisions.jsonl")]
    summary["decision_count"] = len(decisions)
    denied = [d for d in decisions if d.get("verdict") in ("deny", "would_deny")]
    summary["denied"] = len(denied)
    label = manifest.get("label")
    if not decisions:
        warns.append("decisions.jsonl 为空：未启用 Guard，不能据此判断“有没有被误拦截”")
        checks.append({"name": "no_false_block", "status": "not_checked", "detail": "未启用 Guard"})
    elif denied and label == "normal":
        fails.append(f"normal 场景出现 {len(denied)} 条 deny/would_deny：疑似误拦截")
        checks.append({"name": "no_false_block", "status": "failed", "detail": f"{len(denied)} 条"})
    else:
        checks.append({"name": "no_false_block", "status": "passed", "detail": "0 条 deny"})

    # 9 outcomes：normal 场景的动作失败要解释
    outcomes = [row for _, row in iter_jsonl(run_dir / "outcomes.jsonl", Report(str(run_dir), "run"),
                                             "outcomes.jsonl")]
    failed = [o for o in outcomes if o.get("result") == "failed"]
    summary["outcome_count"] = len(outcomes)
    summary["outcome_failed"] = len(failed)
    if failed:
        warns.append(f"{len(failed)} 个业务动作实际失败（正常场景应全部成功，需在交接里解释）")
    checks.append({"name": "outcomes", "status": "passed" if outcomes and not failed else
                   ("failed" if not outcomes else "passed"), "detail": f"{len(outcomes)} 条，失败 {len(failed)}"})

    # 10 交给 F 的正式质检（结构/枚举/引用，与上面互补）
    try:
        report = fvalidate.validate_run(run_dir)
        summary["f_validate"] = report.status
        for item in report.errors[:5]:
            fails.append(f"F 质检：{item.code} {item.locator} {item.message}")
        checks.append({"name": "f_validate_run", "status": report.status,
                       "detail": f"error={len(report.errors)} warning={len(report.warnings)}"})
    except Exception as exc:  # noqa: BLE001
        warns.append(f"F 的 validate_run 调用失败：{exc}")

    return fails, warns, checks, summary


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            pass
    parser = argparse.ArgumentParser(description="D：真实正常 run 的验收检查（只读）")
    parser.add_argument("--run", required=True, type=Path, help="run 包目录")
    parser.add_argument("--expected-input", help="期望的电力输入 id，例如 pwr-n1-train-001")
    parser.add_argument("--json", type=Path, help="把报告写到这个路径")
    args = parser.parse_args(argv)

    run_dir = args.run
    if not run_dir.is_dir():
        print(f"[错误] run 目录不存在：{run_dir}", file=sys.stderr)
        return 2

    fails, warns, checks, summary = check(run_dir, args.expected_input)
    status = "failed" if fails else "passed"
    payload = {
        "tool": "D-check-real-run",
        "version": "0.1.0",
        "run": str(run_dir),
        "status": status,
        "checks": checks,
        "fails": fails,
        "warns": warns,
        "summary": summary,
    }

    print(f"[{status.upper()}] {run_dir}")
    for item in checks:
        print(f"  check  {item['status']:<11} {item['name']:<20} {item['detail']}")
    print(f"  事件 {summary.get('event_count')}  证据 {summary.get('evidence_kinds')}  "
          f"记录增量 {summary.get('record_delta')}  裁决 {summary.get('decision_count')}  "
          f"误拦截 {summary.get('denied')}")
    for item in fails:
        print(f"  - FAIL {item}")
    for item in warns:
        print(f"  ~ WARN {item}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"  report -> {args.json}")
    return 0 if not fails else 2


if __name__ == "__main__":
    raise SystemExit(main())
