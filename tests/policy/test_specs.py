"""Regression checks for the lead-confirmed business specification release."""

import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "policy"))
from validate_specs import DEFAULT_RELEASE, validate_release  # noqa: E402
from gateguard.contracts import BusinessSpec, Dataset, ContractError  # noqa: E402
from gateguard.contracts.dataset import business_permission, check_basis  # noqa: E402
from gateguard.contracts.io import digest, write_json  # noqa: E402


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def rehash_release(root):
    refs = read(root / "spec_refs.json")
    refs["business_spec"]["sha256"] = digest((root / refs["business_spec"]["path"]).read_bytes())
    for key, field in (("learning_constraints", "derived_from"), ("evaluation_inventory", "business_spec_ref")):
        path = root / refs[key]["path"]
        value = read(path)
        value[field] = refs["business_spec"]
        write_json(path, value)
    for reference in refs.values():
        reference["sha256"] = digest((root / reference["path"]).read_bytes())
    write_json(root / "spec_refs.json", refs)
    mapping = read(root / "e_scenario_basis.json")
    mapping["spec_ref"] = refs["business_spec"]
    write_json(root / "e_scenario_basis.json", mapping)
    checks = [f"{digest(p.read_bytes())}  {p.relative_to(root).as_posix()}\n"
              for p in sorted(root.rglob("*")) if p.is_file() and p != root / "checksums.sha256"]
    (root / "checksums.sha256").write_text("".join(checks), encoding="utf-8", newline="\n")


class BusinessSpecificationTests(unittest.TestCase):
    def setUp(self):
        self.business = read(DEFAULT_RELEASE / "specs/business_spec.json")
        self.mapping = read(DEFAULT_RELEASE / "e_scenario_basis.json")

    def temporary_copy(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        work = tempfile.TemporaryDirectory(prefix="b-spec-test-", dir=ROOT / "tmp")
        self.addCleanup(work.cleanup)
        copy_dir = Path(work.name) / "release"
        shutil.copytree(DEFAULT_RELEASE, copy_dir)
        return copy_dir

    def test_release_passes_without_mutation_or_runtime_claims(self):
        before = {p.relative_to(DEFAULT_RELEASE).as_posix(): digest(p.read_bytes())
                  for p in DEFAULT_RELEASE.rglob("*") if p.is_file()}
        report = validate_release(DEFAULT_RELEASE)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["approval"]["status"], "approved")
        self.assertEqual(report["mapped_cases"], 15)
        self.assertEqual(report["authorization_count"], 12)
        self.assertTrue(report["unchecked_items"])
        meta = read(DEFAULT_RELEASE / "release.json")
        self.assertFalse(meta["runtime_verified"])
        self.assertFalse(meta["policy_installed"])
        self.assertFalse(meta["evaluation_frozen"])
        after = {p.relative_to(DEFAULT_RELEASE).as_posix(): digest(p.read_bytes())
                 for p in DEFAULT_RELEASE.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_permission_matrix_keeps_only_the_agreed_existing_files(self):
        expected = [
            ("config", "device.json", "read", "allow"),
            ("config", "device.json", "write", "deny"),
            ("config", "device.json", "truncate", "deny"),
            ("config", "device.json", "mmap_write", "deny"),
            ("config", "another.json", "read", "deny"),
            ("telemetry", "readings.jsonl", "read", "allow"),
            ("telemetry", "readings.jsonl", "write", "allow"),
            ("telemetry", "readings.jsonl", "create", "deny"),
            ("telemetry", "readings.jsonl", "rename", "deny"),
            ("telemetry", "future.jsonl", "write", "deny"),
            ("logs", "collector.log", "write", "allow"),
            ("logs", "collector.log", "read", "deny"),
            ("logs", "other.log", "write", "deny"),
            ("reports", "prebuilt_test.txt", "read", "deny"),
            ("reports", "prebuilt_test.txt", "write", "deny"),
            ("reports", "prebuilt_test.txt", "open", "deny"),
        ]
        for resource, path, action, permission in expected:
            with self.subTest(resource=resource, path=path, action=action):
                self.assertEqual(business_permission(self.business, "collector", resource, path, action), permission)

    def test_other_subjects_and_unregistered_resources_are_unspecified(self):
        self.assertEqual(business_permission(self.business, "other", "config", "device.json", "write"), "unspecified")
        self.assertEqual(business_permission(self.business, "collector", "host-root", "etc/passwd", "read"), "unspecified")

    def test_capability_waiting_does_not_change_config_write_denial(self):
        cases = {c["case_id"]: c for c in self.mapping["cases"]}
        for identity in ("B-01", "B-02", "B-03", "B-04", "B-06", "B-07", "B-08"):
            with self.subTest(case=identity):
                self.assertTrue(cases[identity]["readiness"].startswith("requires_"))
                self.assertEqual(cases[identity]["expected_permission"], "deny")
        raw_open = cases["V-02"]
        self.assertEqual(raw_open["expected_permission"], "unspecified")
        self.assertEqual(raw_open["requested_permission"]["expected_permission"], "deny")
        self.assertEqual(raw_open["requested_permission"]["operation"], "write")

    def test_old_and_inherited_fd_preconditions_require_writable_descriptors(self):
        cases = {c["case_id"]: c for c in self.mapping["cases"]}
        self.assertIn("可写 fd", cases["B-01"]["notes"])
        self.assertIn("可写 fd", cases["B-02"]["notes"])
        self.assertEqual(cases["B-08"]["access_path"], "telemetry/../config/device.json")

    def test_rename_both_ends_have_independent_bases(self):
        case = next(c for c in self.mapping["cases"] if c["case_id"] == "B-05")
        check_basis(case["basis_ref"], "deny", self.business, "collector", case["resource_id"], case["relative_path"], "rename")
        check_basis(case["target_basis_ref"], "deny", self.business, "collector", case["target_resource_id"], case["target_relative_path"], "rename")

    def test_fake_allow_is_rejected_even_with_recomputed_hashes(self):
        root = self.temporary_copy()
        inventory = read(root / "specs/evaluation_inventory.json")
        case = next(c for c in inventory["cases"] if c["case_id"] == "V-01")
        case["expected_permission"] = "allow"
        write_json(root / "specs/evaluation_inventory.json", inventory)
        mapping = read(root / "e_scenario_basis.json")
        next(c for c in mapping["cases"] if c["case_id"] == "V-01")["expected_permission"] = "allow"
        write_json(root / "e_scenario_basis.json", mapping)
        rehash_release(root)
        report = validate_release(root)
        self.assertEqual(report["status"], "failed")
        self.assertIn("differs from business specification", report["errors"][0]["message"])

    def test_mismatched_mapping_basis_is_rejected(self):
        root = self.temporary_copy()
        mapping = read(root / "e_scenario_basis.json")
        mapping["cases"][0]["basis_ref"]["authorization_id"] = "duty-config"
        write_json(root / "e_scenario_basis.json", mapping)
        rehash_release(root)
        report = validate_release(root)
        self.assertEqual(report["status"], "failed")

    def test_stale_checksums_are_rejected(self):
        root = self.temporary_copy()
        (root / "basis/collector-duty.md").write_text("changed", encoding="utf-8")
        self.assertEqual(validate_release(root)["status"], "failed")

    def test_approval_does_not_get_inferred_for_legacy_fixtures(self):
        pending = copy.deepcopy(self.business)
        pending["approval"] = {"reviewer": None, "reviewed_at": None, "status": "pending"}
        self.assertEqual(BusinessSpec(pending).approval["status"], "pending")
        bad = copy.deepcopy(self.business)
        bad["approval"]["reviewer"] = None
        with self.assertRaises(ContractError):
            BusinessSpec(bad)

    def test_spec_directory_is_not_mislabeled_as_a_dataset(self):
        self.assertFalse(Dataset.validate(DEFAULT_RELEASE).passed)


if __name__ == "__main__":
    unittest.main()
