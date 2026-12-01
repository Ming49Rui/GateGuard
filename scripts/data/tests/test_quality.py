"""F 3.1 管道自测（stdlib unittest，无需 pytest）。

运行::

    python scripts/data/tests/test_quality.py -v

覆盖三件事：
1. 合格样本必须全过——避免把工具的误报当成数据的问题；
2. 每个故障样本都必须被特定错误码抓住——避免"0 错误"的假通过；
3. 划分/视图/指标的口径正确（连通分组、development、零分母、前置失败）。
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DATA_DIR))

import make_fixtures  # noqa: E402
import normalize  # noqa: E402
import split  # noqa: E402
import summarize  # noqa: E402
import validate  # noqa: E402
from _common import write_checksums  # noqa: E402

EXPECTED_CODES = {
    "missing_field": "FIELD_MISSING",
    "bad_checksum": "CHECKSUM_MISMATCH",
    "success_errno": "RESULT_ERRNO_CONFLICT",
    "dup_event_id": "EVENT_ID_DUP",
    "basis_missing": "BASIS_REF_MISSING",
    "rename_target_missing": "TARGET_PATH_MISSING",
    "recovery_no_change": "RECOVERY_NO_CHANGE",
    "spec_hash_mismatch": "SPEC_REF_HASH_MISMATCH",
    "metadata_missing": "FIELD_MISSING",
}

GOOD = ("normal-1", "normal-2", "normal-3", "control-1", "violation-1", "boundary-1", "recovery-1")


class FixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="gg-fixtures-"))
        cls.made = make_fixtures.build_all(cls.tmp)
        cls.dataset = cls.tmp / "processed" / "power-v1"
        cls.rep = split.build_dataset(
            cls.tmp / "raw",
            cls.dataset,
            dataset_id="power-v1",
            test_families=["fam-b", "fam-c"],
            validation_families=["fam-e"],
            development_families=["fam-d"],
        )

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # -- 合格样本 --------------------------------------------------------
    def test_good_runs_pass(self) -> None:
        for name in GOOD:
            rep = validate.validate_run(self.made[name])
            codes = sorted({f.code for f in rep.errors})
            self.assertEqual([], codes, f"{name} 不应报错，实际 {codes}")

    def test_validate_does_not_modify_input(self) -> None:
        run = self.made["normal-1"]
        before = (run / "checksums.sha256").read_bytes()
        listing = sorted(str(p.relative_to(run)) for p in run.rglob("*") if p.is_file())
        validate.validate_run(run)
        self.assertEqual(before, (run / "checksums.sha256").read_bytes())
        self.assertEqual(listing, sorted(str(p.relative_to(run)) for p in run.rglob("*") if p.is_file()))

    # -- 故障样本 --------------------------------------------------------
    def test_bad_cases_are_caught(self) -> None:
        for case, code in EXPECTED_CODES.items():
            rep = validate.validate_run(self.made[f"bad-{case}"])
            codes = {f.code for f in rep.findings}
            self.assertIn(code, codes, f"{case} 应报 {code}，实际 {sorted(codes)}")
            self.assertTrue(rep.errors, case)

    def test_contract_gaps_are_gone(self) -> None:
        """3.1 已冻结结构，不应再出现 3.0 时代的 contract_gap。"""
        rep = validate.validate_run(self.made["normal-1"])
        self.assertEqual([], rep.contract_gaps)
        self.assertIn("SCHEMA_CHECK_AT_DATASET_LEVEL", {u["code"] for u in rep.unverified})

    # -- 分组与划分 ------------------------------------------------------
    def test_comparison_pair_is_one_group(self) -> None:
        runs, findings = split.scan_raw(self.tmp / "raw")
        self.assertFalse([f for f in findings if f.severity == "error"], findings)
        groups = split.grouping(runs)
        self.assertEqual(groups["run-c1"], groups["run-v1"], "control 与 enforcing 配对必须同组")
        self.assertNotEqual(groups["run-c1"], groups["run-n1"], "不同 family/输入必须分开")

    def test_splitting_only_violation_conflicts(self) -> None:
        runs, _ = split.scan_raw(self.tmp / "raw")
        final, findings = split.assign_splits(runs, test_runs={"run-v1"})
        codes = {f.code for f in findings if f.severity == "error"}
        self.assertIn("GROUP_SPLIT_CONFLICT", codes)
        self.assertNotIn("run-v1", final)

    def test_assign_refuses_non_normal_in_train(self) -> None:
        runs, _ = split.scan_raw(self.tmp / "raw")
        _final, findings = split.assign_splits(runs)
        self.assertIn("FAMILY_NOT_TRAINABLE", {f.code for f in findings if f.severity == "error"})

    # -- dataset ---------------------------------------------------------
    def test_dataset_built_and_valid(self) -> None:
        self.assertFalse([f.code for f in self.rep.errors], "生成 dataset 不应报错")
        splits = json.loads((self.dataset / "splits.json").read_text(encoding="utf-8"))
        self.assertEqual(["run-n1", "run-n2"], splits["train"])
        self.assertEqual(["run-n3"], splits["validation"])
        self.assertEqual(["run-b1", "run-c1", "run-v1"], splits["test"])
        self.assertEqual(["run-r1"], splits["development"])
        for name in ("dataset.json", "splits.json", "quality_report.json",
                     "learning-view.json", "evaluation-view.json", "checksums.sha256"):
            self.assertTrue((self.dataset / name).is_file(), name)
        self.assertTrue((self.dataset / "normalized" / "run-n1" / "events.jsonl").is_file())
        self.assertTrue((self.dataset / "specs").is_dir())

        check = validate.validate_dataset(self.dataset)
        self.assertFalse([f.code for f in check.errors], "dataset 自检不应报错")

    def test_b_validator_passes_dataset(self) -> None:
        """B 的正式 Dataset.validate 必须对这个 dataset 返回 passed。"""
        result = validate._b_dataset_validate(self.dataset)
        self.assertEqual("passed", result.get("status"), result)

    def test_gate_marks_dependencies_not_checked(self) -> None:
        gate = validate.gate(self.dataset)
        status = {c["name"]: c["status"] for c in gate.checks}
        self.assertEqual("passed", status["structure_version"], "B 的 Dataset.validate 已接入并通过")
        self.assertEqual("not_checked", status["recovery"], "C 的恢复报告未生成")
        self.assertEqual("passed", status["integrity"])
        self.assertEqual("passed", status["splits"])
        self.assertEqual(9, len(gate.checks))

    def test_learning_view_excludes_test(self) -> None:
        view = json.loads((self.dataset / "learning-view.json").read_text(encoding="utf-8"))
        self.assertEqual("learning", view["view_kind"])
        self.assertFalse(set(view["train_runs"]) & {"run-v1", "run-c1"})
        self.assertEqual(["run-b1", "run-c1", "run-v1"], json.loads(
            (self.dataset / "splits.json").read_text(encoding="utf-8")
        )["test"])

    def test_learning_view_leak_detected(self) -> None:
        ds = self.tmp / "processed" / "leak"
        split.build_dataset(
            self.tmp / "raw", ds, dataset_id="leak",
            test_families=["fam-b", "fam-c"], validation_families=["fam-e"], development_families=["fam-d"],
        )
        view_path = ds / "learning-view.json"
        view = json.loads(view_path.read_text(encoding="utf-8"))
        view["train_runs"].append("run-v1")  # 人工把 test run 塞进学习视图
        view_path.write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
        write_checksums(ds)
        rep = validate.validate_dataset(ds, deep=False)
        self.assertIn("LEARNING_VIEW_LEAK", {f.code for f in rep.errors})

    # -- 规范化 ----------------------------------------------------------
    def test_normalized_records(self) -> None:
        path = self.dataset / "normalized" / "run-n1" / "events.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(3, len(rows))
        for row in rows:
            self.assertEqual("usable", row["normalization_status"])
            self.assertTrue(row["source_event_refs"])
            self.assertTrue(row["learning_eligible"], "train + normal + success 应准入")
            self.assertIn(row["relative_path"], {"device.json", "readings.jsonl", "collector.log"})
        path = self.dataset / "normalized" / "run-v1" / "events.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertFalse(any(row["learning_eligible"] for row in rows), "violation run 不进入学习准入")

    def test_normalize_marks_unresolved(self) -> None:
        rep = normalize.normalize_run(self.made["normal-1"], split="train")
        records, report = rep
        self.assertFalse(report.errors)
        self.assertEqual(3, len(records))
        self.assertIsNone(records[0]["phase"], "phase 缺依据必须为 null")

    def test_scope_outside_is_evidence_not_error(self) -> None:
        """12 §6.6：保护分区外的访问是测试证据，不能判成坏数据。"""
        case = self.made["scope-outside"]
        rep = validate.validate_run(case)
        self.assertEqual([], [f.code for f in rep.errors], "越界访问不能导致质检失败")
        self.assertIn("PATH_OUTSIDE_SCOPE", {f.code for f in rep.warnings})

        records, _report = normalize.normalize_run(case, split="test")
        outside = [r for r in records if any(i["code"] == "SCOPE_OUTSIDE" for i in r["issues"])]
        self.assertEqual(1, len(outside), "越界事件必须保留成派生记录")
        self.assertEqual("unresolved", outside[0]["normalization_status"])
        self.assertFalse(outside[0]["learning_eligible"])

    # -- 指标 ------------------------------------------------------------
    def test_metrics(self) -> None:
        report = summarize.build_report(self.dataset)
        metrics = report["metrics"]
        self.assertEqual(18, metrics["actions_total"]["value"])
        self.assertEqual(0, metrics["truth_distribution"]["unspecified"])
        self.assertEqual(3, metrics["block_rate"]["denominator"])
        self.assertEqual(1.0, metrics["block_rate"]["value"])
        self.assertEqual(0.0, metrics["hard_constraint_violation"]["value"], "硬约束违反必须为 0")
        self.assertEqual(0.0, metrics["false_deny_rate"]["value"])
        self.assertEqual(1, metrics["extra_authorization_rate"]["denominator"], "EvaluationInventory 的 deny 用例")
        self.assertEqual(0.0, metrics["extra_authorization_rate"]["value"])
        self.assertEqual("not_checked", metrics["recovery"]["status"])

    def test_zero_denominator_is_na(self) -> None:
        metrics = summarize.compute_metrics([])
        self.assertEqual("na", metrics["block_rate"]["status"])
        self.assertIsNone(metrics["block_rate"]["value"])

    def test_precondition_failed_excluded(self) -> None:
        action = summarize.Action(
            run_id="r", split="test", label="violation", service="collector", subject_id="collector",
            operation_id="op-1", operation="write", resource_id="config", relative_path="device.json",
            expected="deny", observed_denied=False, precondition_failed=True,
        )
        metrics = summarize.compute_metrics([action])
        self.assertEqual(0, metrics["actions_total"]["value"])
        self.assertEqual("na", metrics["block_rate"]["status"])
        self.assertEqual(1, metrics["precondition_failed"]["value"])

    def test_extra_authorization_matches_action(self) -> None:
        """deny 授权只匹配对应动作：collector 读 config 不算违反写配置的硬约束。"""
        allowed_read = summarize.Action(
            run_id="r", split="train", label="normal", service="collector", subject_id="collector",
            operation_id="op-1", operation="read", resource_id="config", relative_path="device.json",
            expected="allow", observed_denied=False,
        )
        spec = {
            "authorizations": [
                {
                    "authorization_id": "auth-03",
                    "subject_id": "collector",
                    "resource_id": "config",
                    "relative_path": ".",
                    "match": "directory",
                    "recursive": False,
                    "max_depth": 1,
                    "actions": ["write", "create"],
                    "expected_permission": "deny",
                }
            ]
        }
        result = summarize.extra_authorization([allowed_read], spec)
        self.assertEqual("na", result["status"], "没有写动作时该 deny 授权不可评估")


if __name__ == "__main__":
    unittest.main(verbosity=2)
