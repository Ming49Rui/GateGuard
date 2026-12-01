"""Exchange integrity and boundary checks; no simulated Linux success claims."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_B_策略引擎"))
from validate_install_contract import DEFAULT_PACKAGE, validate_package
from make_install_fixture import create_fixture
from gateguard.contracts import Bindings, Capabilities, ContractError, PolicyBundle
from gateguard.contracts.install import (bundle_checksum, canonical_bundle_bytes, check_bundle_context,
                                       fnv1a32, joined_path, seal_bundle)
from gateguard.contracts.io import digest
from gateguard.policy import Policy
from unittest.mock import patch


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class InstallContractTests(unittest.TestCase):
    def setUp(self):
        self.bundle = read(DEFAULT_PACKAGE / "bundle.json")
        self.cap = read(DEFAULT_PACKAGE / "capabilities.json")
        self.bindings = read(DEFAULT_PACKAGE / "bindings.json")
        self.profile = read(DEFAULT_PACKAGE / "profile.json")
        self.subjects = read(DEFAULT_PACKAGE / "specs/subject_catalog.json")
        self.resources = read(DEFAULT_PACKAGE / "specs/resource_catalog.json")

    def context(self):
        return check_bundle_context(self.bundle, self.cap, self.bindings, self.profile, self.subjects, self.resources)

    def test_reference_package_is_valid_and_never_claims_installation(self):
        before = {p: digest(p.read_bytes()) for p in DEFAULT_PACKAGE.rglob("*") if p.is_file()}
        report = validate_package(DEFAULT_PACKAGE)
        self.assertEqual((report["status"], report["rule_count"], report["scope_count"]), ("passed", 4, 4))
        self.assertFalse(report["runtime_verified"])
        self.assertFalse(report["policy_installed"])
        self.assertEqual(report["install_readiness"], "not_checked")
        self.assertEqual(before, {p: digest(p.read_bytes()) for p in before})
        self.assertEqual({p["status"] for p in self.cap["checks"].values()}, {"unverified"})

    def test_canonical_bytes_and_fixed_independent_hash_vector(self):
        canonical = canonical_bundle_bytes(self.bundle)
        self.assertEqual(len(canonical), 1729)
        self.assertFalse(canonical.endswith(b"\n"))
        self.assertIn("仅验证交换格式".encode(), canonical)
        self.assertEqual(digest(canonical), "b954730e8772b6df8baf98d88ade8126d90d0876b4cdb324c247d53843e008f2")
        self.assertEqual(canonical, (DEFAULT_PACKAGE / "bundle.canonical.json").read_bytes())

    def test_rule_scope_and_object_order_do_not_change_checksum(self):
        self.bundle["rules"].reverse()
        self.bundle["scope"].reverse()
        reordered = dict(reversed(list(self.bundle.items())))
        formatted = json.loads(json.dumps(reordered, ensure_ascii=True, indent=4))
        self.assertEqual(bundle_checksum(formatted), self.bundle["checksum"]["value"])
        PolicyBundle(formatted)

    def test_mutation_of_protected_fields_is_detected(self):
        for field, value in (("binding_generation", 2), ("evidence_kind", "real"), ("service_id", "other")):
            with self.subTest(field=field), self.assertRaises(ContractError):
                changed = copy.deepcopy(self.bundle)
                changed[field] = value
                PolicyBundle(changed)

    def test_bundle_id_is_checked_even_though_excluded_from_hash(self):
        self.bundle["bundle_id"] = "bundle:sha256:" + "0" * 64
        self.assertEqual(bundle_checksum(self.bundle), self.bundle["checksum"]["value"])
        with self.assertRaises(ContractError):
            PolicyBundle(self.bundle)

    def test_read_zero_is_valid_bool_and_unknown_actions_are_rejected(self):
        self.assertTrue(any(r["action"] == 0 for r in PolicyBundle(self.bundle)["rules"]))
        for action in (False, True, -1, 2):
            with self.subTest(action=action), self.assertRaises(ContractError):
                changed = copy.deepcopy(self.bundle)
                changed["rules"][0]["action"] = action
                seal_bundle(changed)

    def test_uint64_does_not_round_or_overflow(self):
        for value in (1, 9007199254740993, 18446744073709551615):
            changed = copy.deepcopy(self.bindings)
            changed["generation"] = value
            self.assertEqual(Bindings(changed).generation, value)
        for value in (0, -1, True, 18446744073709551616, 1.0):
            with self.subTest(value=value), self.assertRaises(ContractError):
                changed = copy.deepcopy(self.bindings)
                changed["generation"] = value
                Bindings(changed)

    def test_ascii_version_limits_and_nul(self):
        for version in ("", "x" * 32, "版本", "abc\x00def"):
            with self.subTest(version=version), self.assertRaises(ContractError):
                changed = copy.deepcopy(self.bundle)
                changed["policy_version"] = changed["profile_ref"]["version"] = version
                seal_bundle(changed)

    def test_duplicate_rules_and_unknown_fields_are_not_silently_discarded(self):
        changed = copy.deepcopy(self.bundle)
        changed["rules"].append({**changed["rules"][0], "rule_id": "another-rule"})
        with self.assertRaises(ContractError):
            seal_bundle(changed)
        changed = copy.deepcopy(self.bundle)
        changed["extra"] = "must be rejected"
        with self.assertRaises(ContractError):
            seal_bundle(changed)

    def test_reports_stays_protected_without_allow_rules(self):
        self.assertIn({"subject_id": "collector", "resource_id": "reports"}, self.bundle["scope"])
        self.assertFalse(any(r["resource_id"] == "reports" for r in self.bundle["rules"]))
        self.bundle["scope"] = [s for s in self.bundle["scope"] if s["resource_id"] != "reports"]
        self.bundle = seal_bundle(self.bundle)
        with self.assertRaises(ContractError):
            self.context()

    def test_checksum_alone_does_not_validate_binding_generation(self):
        self.bindings["generation"] = 2
        with self.assertRaises(ContractError):
            self.context()

    def test_fixture_profile_cannot_be_relabelled_real(self):
        for value in (self.bundle, self.cap, self.bindings):
            value["evidence_kind"] = "real"
        self.bindings["target"]["launch_info"]["evidence_kind"] = "real"
        self.bundle = seal_bundle(self.bundle)
        with self.assertRaises(ContractError):
            self.context()

    def test_real_supported_capability_requires_evidence(self):
        self.cap["evidence_kind"] = "real"
        self.cap["actions"]["write"]["status"] = "supported"
        with self.assertRaises(ContractError):
            Capabilities(self.cap)

    def test_mount_change_and_boot_change_are_rejected(self):
        self.bindings["resources"][0]["object"]["mount_id"] = 102
        with self.assertRaises(ContractError):
            Bindings(self.bindings)
        self.bindings = read(DEFAULT_PACKAGE / "bindings.json")
        self.bindings["host_boot_id"] = "other-boot"
        with self.assertRaises(ContractError):
            self.context()

    def test_utf8_limit_applies_after_join_and_not_character_count(self):
        self.assertEqual(len(joined_path("config", "a" * 232).encode()), 239)
        for relative in ("a" * 233, "中" * 78):
            with self.assertRaises(ContractError):
                joined_path("config", relative)

    def test_unregistered_exact_file_and_overlapping_roots_are_rejected(self):
        self.bindings["resources"][0]["files"] = []
        with self.assertRaises(ContractError):
            self.context()
        self.bindings = read(DEFAULT_PACKAGE / "bindings.json")
        self.bindings["resources"][1]["root_relative_path"] = "config/nested"
        with self.assertRaises(ContractError):
            Bindings(self.bindings)

    def test_payload_must_match_profile_expansion(self):
        self.bundle["rules"].pop()
        self.bundle = seal_bundle(self.bundle)
        with self.assertRaises(ContractError):
            self.context()

    def test_fixture_is_reproducible_and_generator_refuses_overwrite(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="b-install-", dir=ROOT / "tmp") as work:
            out = create_fixture(Path(work) / "fixture")
            self.assertEqual((out / "checksums.sha256").read_bytes(), (DEFAULT_PACKAGE / "checksums.sha256").read_bytes())
            self.assertEqual(validate_package(out)["status"], "passed")
            with self.assertRaises(FileExistsError):
                create_fixture(out)
            (out / "bindings.json").write_bytes(b"{}\n")
            with self.assertRaises(ContractError):
                validate_package(out)

    def test_fnv_uses_utf8_and_scope_hash_collisions_are_rejected(self):
        self.assertEqual(fnv1a32(""), 2166136261)
        self.assertEqual(fnv1a32("hello"), 0x4f9f2cab)
        self.assertEqual(fnv1a32("costarring"), fnv1a32("liquid"))
        self.resources["resources"].extend([
            {**self.resources["resources"][0], "resource_id": value} for value in ("costarring", "liquid")])
        with self.assertRaises(ContractError) as error:
            self.context()
        self.assertIn("hash collision", error.exception.message)


class PolicyCompileTests(unittest.TestCase):
    """Synthetic trusted-record inputs exercise data preparation, never Linux."""

    def setUp(self):
        InstallContractTests.setUp(self)
        self.profile["status"] = "approved"
        self.profile["approval"] = {"status": "approved", "reviewer": "unit-test-only", "reviewed_at": "2026-12-01T00:00:00Z"}
        self.profile["backend_requirements"]["fixture_only"] = False
        for key in ("subject_catalog_ref", "resource_catalog_ref"):
            self.profile["backend_requirements"][key] = copy.deepcopy(self.bindings[key])
        for rule in self.profile["rules"]:
            rule["review_status"] = "approved"
        for record in (self.cap, self.bindings):
            record["evidence_kind"] = "real"
        self.bindings["target"]["launch_info"]["evidence_kind"] = "real"
        evidence = {"id": "synthetic-unit-evidence", "version": "1", "path": "evidence.txt", "sha256": digest(b"synthetic unit evidence")}
        for probe in [*self.cap["actions"].values(), *self.cap["checks"].values()]:
            probe.update(status="supported", evidence_refs=[evidence])

    def compile(self):
        return Policy.compile(self.profile, self.cap, self.bindings)

    def test_compiled_bundle_reaches_A_prepare_without_claiming_installed(self):
        from gateguard.guard import Guard
        from gateguard.contracts.install import check_bundle_context
        before = copy.deepcopy((self.profile, self.cap, self.bindings))
        bundle = self.compile()
        check_bundle_context(bundle, self.cap, self.bindings, self.profile, self.subjects, self.resources)
        guard = Guard()
        with patch.object(guard, "_load_state", return_value={}):
            prepared = guard.prepare_install(bundle, self.bindings, self.cap)
        self.assertFalse(prepared.summary()["installed"])
        self.assertIsNone(guard._installed)
        self.assertEqual((len(prepared.rules), len(prepared.scopes)), (4, 4))
        self.assertEqual(prepared.rules[0]["absolute_path"], "/srv/gateguard/live/config/device.json")
        self.assertEqual(before, (self.profile, self.cap, self.bindings))
        self.assertEqual(bundle.to_dict(), self.compile().to_dict())

    def test_compiler_references_match_the_bytes_C_writes(self):
        from gateguard.contracts.io import write_json, Package
        bundle = self.compile()
        with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as work:
            root = Path(work)
            for field, record in (("profile_ref", self.profile), ("capabilities_ref", self.cap), ("bindings_ref", self.bindings)):
                write_json(root / bundle[field]["path"], record)
                Package(root).reference(bundle[field])
        self.assertEqual(bundle.binding_generation, self.bindings["generation"])

    def test_compiler_rejects_unreviewed_and_fixture_inputs(self):
        for what in ("profile", "rule", "fixture", "cap", "binding"):
            with self.subTest(what=what):
                self.setUp()
                if what == "profile":
                    self.profile["status"] = "candidate"
                    self.profile["approval"]["status"] = "pending"
                elif what == "rule": self.profile["rules"][0]["review_status"] = "pending"
                elif what == "fixture": self.profile["backend_requirements"]["fixture_only"] = True
                elif what == "cap": self.cap["evidence_kind"] = "fixture"
                else:
                    self.bindings["evidence_kind"] = "fixture"
                    self.bindings["target"]["launch_info"]["evidence_kind"] = "fixture"
                with self.assertRaises(ContractError): self.compile()

    def test_compiler_rejects_unverified_actions_and_checks(self):
        for group, name in (("actions", "read"), ("checks", "atomic_install")):
            with self.subTest(group=group):
                self.setUp()
                self.cap[group][name]["status"] = "unverified"
                with self.assertRaises(ContractError) as error: self.compile()
                self.assertEqual(error.exception.code, "CAPABILITY_UNSUPPORTED")

    def test_compiler_rejects_changed_catalog_boot_and_missing_file(self):
        for what in ("catalog", "boot", "file"):
            with self.subTest(what=what):
                self.setUp()
                if what == "catalog": self.bindings["resource_catalog_ref"]["sha256"] = "0" * 64
                elif what == "boot": self.cap["host"]["boot_id"] = "other-boot"
                else: self.bindings["resources"][0]["files"] = []
                with self.assertRaises(ContractError): self.compile()

    def test_compiler_never_infers_scope_from_allow_rules(self):
        self.profile["rules"] = []
        bundle = self.compile()
        self.assertEqual(len(bundle.scope), 4)
        self.assertEqual(bundle.rules, [])

    def test_compiler_rejects_directory_and_duplicate_grants(self):
        self.profile["rules"][0]["resource"].update(match="directory", recursive=False, max_depth=1)
        with self.assertRaises(ContractError): self.compile()
        self.setUp()
        self.profile["rules"].append({**copy.deepcopy(self.profile["rules"][0]), "rule_id": "duplicate-grant"})
        with self.assertRaises(ContractError): self.compile()

    def test_compiler_checks_absolute_backend_path_and_uint64(self):
        self.bindings["generation"] = 18446744073709551615
        self.assertEqual(self.compile().binding_generation, 18446744073709551615)
        self.bindings["mount"]["live_root"] = "/" + "a" * 230
        self.bindings["target"]["launch_info"]["live_root"] = self.bindings["mount"]["live_root"]
        with self.assertRaises(ContractError): self.compile()

    def test_compiler_rejects_unrepresentable_scope_root(self):
        self.bindings["resources"][0]["root_relative_path"] = "config space"
        with self.assertRaises(ContractError) as error: self.compile()
        self.assertEqual(error.exception.code, "CAPABILITY_UNSUPPORTED")

    def test_compiler_rejects_catalog_hash_collision_even_without_allow(self):
        for name in ("costarring", "liquid"):
            resource = copy.deepcopy(self.bindings["resources"][0])
            resource.update(resource_id=name, root_relative_path=name, files=[])
            self.bindings["resources"].append(resource)
        with self.assertRaises(ContractError) as error: self.compile()
        self.assertIn("hash collision", error.exception.message)

    def test_compiler_checks_capacity_after_expanding_actions(self):
        prototype = self.profile["rules"][1]
        self.assertEqual(set(prototype["actions"]), {"read", "write"})
        self.profile["rules"] = []
        self.bindings["resources"][1]["files"] = []
        for i in range(2049):
            rule = copy.deepcopy(prototype)
            rule["rule_id"] = f"capacity:{i}"
            rule["resource"]["relative_path"] = f"file{i}.jsonl"
            self.profile["rules"].append(rule)
            file = copy.deepcopy(self.bindings["resources"][0]["files"][0])
            file["relative_path"] = rule["resource"]["relative_path"]
            self.bindings["resources"][1]["files"].append(file)
        with self.assertRaises(ContractError) as error: self.compile()
        self.assertEqual(error.exception.code, "PRECONDITION_FAILED")
        self.assertIn("capacity", error.exception.message)


if __name__ == "__main__":
    unittest.main()
