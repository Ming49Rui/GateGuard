"""Recovery claims and record integrity; never execute process or Btrfs actions."""

import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from gateguard.contracts import Incident, Snapshot, RecoveryReport, ContractError
from gateguard.contracts.io import digest
from gateguard.contracts.recovery import (
    STEPS, TRANSITIONS, validate_recovery_context, validate_recovery_package, validate_recovery_point,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "schemas/fixtures/recovery-v1"
ERROR = {"code": "RECOVERY_FAILED", "message": "synthetic test failure", "retryable": False, "context": {}}


def read(name):
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


class RecoveryContractTests(unittest.TestCase):
    def setUp(self):
        self.incident = read("incident.json")
        self.snapshot = read("snapshot.json")
        self.report = read("recovery_report.json")

    def test_fixture_package_validates_without_mutation_or_runtime_claim(self):
        before = {p: digest(p.read_bytes()) for p in FIXTURE.rglob("*") if p.is_file()}
        result = validate_recovery_package(FIXTURE)
        self.assertEqual(result["status"], "passed")
        self.assertFalse(result["runtime_verified"])
        self.assertEqual(before, {p: digest(p.read_bytes()) for p in before})
        validate_recovery_context(self.incident, self.snapshot, self.report)

    def test_state_graph_matches_C_and_transition_returns_a_new_record(self):
        from gateguard.response.state import TRANSITIONS as c_transitions
        self.assertEqual(TRANSITIONS, {k.value: {v.value for v in values} for k, values in c_transitions.items()})
        raw = copy.deepcopy(self.incident)
        raw.update(state="detected", updated_at=raw["created_at"], history=[])
        old = Incident(raw)
        new = old.transition("isolating", at="2026-12-01T00:00:11Z")
        self.assertEqual(old.state, "detected")
        self.assertEqual(new.state, "isolating")
        self.assertEqual(new.history[0]["from"], "detected")
        with self.assertRaises(ContractError): old.transition("restored", at="2026-12-01T00:00:11Z")

    def test_history_must_be_contiguous_and_chronological(self):
        for change in ("skip", "time", "state"):
            with self.subTest(change=change):
                data = copy.deepcopy(self.incident)
                if change == "skip": data["history"].pop(2)
                elif change == "time": data["history"][-1]["ts"] = "2026-12-01T00:00:09Z"
                else: data["state"] = "stopped"
                with self.assertRaises(ContractError): Incident(data)

    def test_failure_transition_requires_error_and_records_can_be_reported(self):
        raw = copy.deepcopy(self.incident)
        raw.update(state="detected", updated_at=raw["created_at"], history=[])
        incident = Incident(raw)
        with self.assertRaises(ContractError): incident.transition("failed", at="2026-12-01T00:00:13Z")
        failed = incident.transition("failed", at="2026-12-01T00:00:13Z", error=ERROR)
        self.report.update(outcome="failed", error=ERROR, runtime_verified=False)
        validate_recovery_context(failed, self.snapshot, self.report)

    def test_missing_recovery_point_can_be_reported_without_fabricating_snapshot(self):
        self.incident["state"] = "failed"
        self.incident["error"] = ERROR
        self.incident["history"][-1].update(to="failed", error=ERROR)
        self.report.update(outcome="failed", error=ERROR, runtime_verified=False)
        validate_recovery_context(self.incident, None, self.report)
        self.incident = read("incident.json")
        self.report = read("recovery_report.json")
        with self.assertRaises(ContractError): validate_recovery_context(self.incident, None, self.report)

    def test_snapshot_requires_matching_manifest_and_real_review_for_approval(self):
        self.snapshot["manifest_hash"] = "0" * 64
        with self.assertRaises(ContractError): Snapshot(self.snapshot)
        self.snapshot = read("snapshot.json")
        self.snapshot.update(trust_status="approved")
        self.snapshot["approval"] = {"status": "approved", "reviewer": "unit-test", "reviewed_at": "2026-12-01T00:00:09Z"}
        with self.assertRaises(ContractError): Snapshot(self.snapshot)

    def test_real_restore_gate_rejects_fixture_untrusted_late_or_incident_points(self):
        with self.assertRaises(ContractError): validate_recovery_point(self.snapshot, self.incident)
        self.snapshot.update(evidence_kind="real", trust_status="approved")
        self.snapshot["approval"] = {"status": "approved", "reviewer": "unit-test", "reviewed_at": "2026-12-01T00:00:09Z"}
        self.incident["evidence_kind"] = "real"
        validate_recovery_point(self.snapshot, self.incident)  # claims only; no system calls
        self.snapshot["kind"] = "incident"
        with self.assertRaises(ContractError): validate_recovery_point(self.snapshot, self.incident)
        self.snapshot.update(kind="baseline", created_at="2026-12-01T00:00:11Z")
        self.snapshot["approval"]["reviewed_at"] = "2026-12-01T00:00:12Z"
        with self.assertRaises(ContractError): validate_recovery_point(self.snapshot, self.incident)

    def test_passed_checks_require_evidence_and_live_process_must_be_stopped(self):
        for change in ("evidence", "populated", "references", "bool"):
            with self.subTest(change=change):
                report = copy.deepcopy(self.report)
                if change == "evidence": report["file_checks"]["evidence_refs"] = []
                elif change == "populated": report["process_checks"]["populated"] = 1
                elif change == "references": report["process_checks"]["references_released"] = None
                else: report["process_checks"]["populated"] = False
                with self.assertRaises(ContractError): RecoveryReport(report)

    def test_restored_cannot_hide_failed_or_unchecked_groups(self):
        for name in ("file_checks", "metadata_checks"):
            for status in ("failed", "not_checked"):
                report = copy.deepcopy(self.report)
                report[name]["status"] = status
                with self.assertRaises(ContractError): RecoveryReport(report)

    def test_protection_requires_rebind_and_install_receipt(self):
        for field, value in (("new_generation", 1), ("new_generation", None), ("install_receipt_ref", None)):
            report = copy.deepcopy(self.report)
            report["protection_checks"][field] = value
            with self.assertRaises(ContractError): RecoveryReport(report)

    def test_health_requires_new_instance_record_and_new_sequence(self):
        for field in ("new_sample_ref", "new_sample_sequence", "observed_at"):
            report = copy.deepcopy(self.report)
            report["health_checks"][field] = None
            with self.assertRaises(ContractError): RecoveryReport(report)
        self.report["health_checks"]["new_sample_sequence"] = 8
        with self.assertRaises(ContractError): validate_recovery_context(self.incident, self.snapshot, self.report)

    def test_RTO_and_RPO_are_checked_independently(self):
        for field, value in (("rto_ms", 1499), ("rpo_ms", 0)):
            report = copy.deepcopy(self.report)
            report[field] = value
            with self.assertRaises(ContractError): RecoveryReport(report)
        self.report["timing"]["healthy_monotonic_ns"] = None
        with self.assertRaises(ContractError): RecoveryReport(self.report)

    def test_unknown_loss_remains_null_instead_of_becoming_zero(self):
        self.report["loss_measurement"].update(status="not_checked", method=None, before_ref=None, after_ref=None,
                                              last_legitimate_at=None, recovery_point_last_record_at=None)
        self.report.update(rpo_ms=None, lost_legitimate_records=None, lost_legitimate_bytes=None,
                           unchecked_items=["Loss not measured"])
        RecoveryReport(self.report)
        self.report["lost_legitimate_records"] = 0
        with self.assertRaises(ContractError): RecoveryReport(self.report)

    def test_fixture_and_incomplete_cannot_claim_runtime_verified(self):
        self.report["runtime_verified"] = True
        with self.assertRaises(ContractError): RecoveryReport(self.report)
        self.report.update(evidence_kind="real", outcome="incomplete")
        with self.assertRaises(ContractError): RecoveryReport(self.report)

    def test_context_must_use_one_incident_service_and_recovery_point(self):
        for field in ("incident_id", "service_id", "recovery_point_id", "instance_id"):
            report = copy.deepcopy(self.report)
            report[field] = "other"
            with self.assertRaises(ContractError): validate_recovery_context(self.incident, self.snapshot, report)

    def test_wrong_field_and_negative_or_boolean_metrics_are_rejected(self):
        for field, value in (("rto_ms", -1), ("rpo_ms", True), ("lost_legitimate_bytes", -1), ("extra", "unknown")):
            report = copy.deepcopy(self.report)
            report[field] = value
            with self.assertRaises(ContractError): RecoveryReport(report)

    def test_reference_payload_tampering_and_recomputed_outer_hash_are_detected(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as work:
            target = Path(work) / "package"
            shutil.copytree(FIXTURE, target)
            (target / "evidence/snapshot-manifest.json").write_bytes(b'{}\n')
            with self.assertRaises(ContractError): validate_recovery_package(target)
            (target / "checksums.sha256").write_bytes("".join(
                f"{digest(p.read_bytes())}  {p.relative_to(target).as_posix()}\n"
                for p in sorted(target.rglob("*")) if p.is_file() and p.name != "checksums.sha256").encode())
            with self.assertRaises(ContractError): validate_recovery_package(target)


if __name__ == "__main__":
    unittest.main()
