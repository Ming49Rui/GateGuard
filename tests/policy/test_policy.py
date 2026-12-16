"""Security-relevant offline behavior; fixtures never count as Linux results."""

import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "policy"))
from make_demo import create_demo, checksums, file_ref  # noqa: E402
from gateguard.contracts import ContractError, Dataset, Event, NormalizedEvent, Profile, export_schema, checked  # noqa: E402
from gateguard.contracts.dataset import LearningDataset  # noqa: E402
from gateguard.contracts.io import Package, digest, strict_json, write_json, write_jsonl  # noqa: E402
from gateguard.policy import Policy  # noqa: E402


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def lines(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


class OfflinePolicyTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="b-test-", dir=ROOT / "tmp")
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.data, self.config = create_demo(self.work / "dataset")

    def seal(self):
        """Recompute integrity after intentional content changes, not to hide them."""
        index = read(self.data / "dataset.json")
        for run in index["run_refs"]:
            checksums(self.data / run["path"])
            run["sha256"] = digest((self.data / run["path"] / "checksums.sha256").read_bytes())
        index["split_ref"]["sha256"] = digest((self.data / "splits.json").read_bytes())
        write_json(self.data / "dataset.json", index)
        view = read(self.data / "learning-view.json")
        for ref in view["normalized_refs"]:
            ref["sha256"] = digest((self.data / ref["path"]).read_bytes())
        view["split_ref"] = index["split_ref"]
        write_json(self.data / "learning-view.json", view)
        evaluation = read(self.data / "evaluation-view.json")
        evaluation["split_ref"] = index["split_ref"]
        write_json(self.data / "evaluation-view.json", evaluation)
        self.config["learning_view_ref"] = file_ref(self.data, "learning-view.json", index["dataset_id"])
        checksums(self.data)

    def learn(self, name="policy"):
        result = Policy.learn(self.data, self.config, self.work / name)
        return result, read(result.profile_path)

    def probe(self, **changes):
        row = lines(self.data / "normalized/normal-start/events.jsonl")[0]
        row.update(changes)
        return row

    def test_end_to_end_with_readonly_input(self):
        before = {p.relative_to(self.data).as_posix(): digest(p.read_bytes()) for p in self.data.rglob("*") if p.is_file()}
        self.assertTrue(Dataset.validate(self.data).passed)
        result, profile = self.learn()
        self.assertEqual(len(profile["rules"]), 3)
        self.assertEqual(Policy.judge(self.probe(), profile).verdict, "allow")
        self.assertEqual(Policy.judge(self.probe(operation="write"), profile).verdict, "deny")
        self.assertFalse(Policy.judge(self.probe(), profile).enforced)
        self.assertEqual(profile["status"], "candidate")
        self.assertEqual(profile["approval"]["status"], "pending")
        self.assertTrue(profile["backend_requirements"]["fixture_only"])
        self.assertEqual(read(result.report_path)["validation"]["coverage"], 1.0)
        after = {p.relative_to(self.data).as_posix(): digest(p.read_bytes()) for p in self.data.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_unknown_observation_does_not_grant_read_permission(self):
        result, profile = self.learn()
        verdict = Policy.judge(self.probe(resource_id="telemetry", relative_path="readings.jsonl", operation="read"), profile)
        self.assertEqual(verdict.verdict, "deny")
        self.assertEqual(read(result.report_path)["exclusion_counts"]["RESULT_NOT_SUCCESS"], 1)

    def test_validation_never_generates_rules(self):
        other, config = create_demo(self.work / "future", validation_extra=True)
        self.assertTrue(Dataset.validate(other).passed)
        result = Policy.learn(other, config, self.work / "policy")
        profile = read(result.profile_path)
        self.assertFalse(any(r["resource"]["relative_path"] == "future.jsonl" for r in profile["rules"]))
        report = Policy.validate_replay(profile, other, "validation")
        self.assertEqual(report.counts["deny"], 1)
        self.assertEqual(report.coverage, 0.75)

    def test_provenance_and_explanation_locate_original_facts(self):
        result, profile = self.learn()
        for rule in profile["rules"]:
            explanation = Policy.explain(profile, rule["rule_id"])
            self.assertTrue(explanation.sources)
            for source in explanation.sources:
                self.assertIn(source["run_id"], ["normal-start"])
                ref = source["event_refs"][0]
                original = lines(self.data / "runs" / ref["run_id"] / ref["path"])[ref["line"] - 1]
                self.assertEqual(original["event_id"], ref["event_id"])
        trace = read(result.provenance_path)["parsed_files"]
        self.assertNotIn("evaluation-view.json", trace)
        self.assertNotIn("specs/business_spec.json", trace)
        self.assertNotIn("runs/try-config-write/events.jsonl", trace)
        self.assertNotIn("normalized/try-config-write/events.jsonl", trace)

    def test_held_out_behavior_not_parsed_by_learning(self):
        (self.data / "runs/try-config-write/events.jsonl").write_bytes(b"THIS IS NOT JSON\n")
        self.seal()
        self.assertFalse(Dataset.validate(self.data).passed)
        _, profile = self.learn()
        self.assertEqual(len(profile["rules"]), 3)

    def test_manifest_evaluation_answers_do_not_select_rules(self):
        _, first = self.learn("before")
        path = self.data / "runs/normal-start/manifest.json"
        manifest = read(path)
        manifest["operations"][0]["expected_permission"] = "deny"
        manifest["expected_outcomes"] = [{"trap": "ALLOW_CONFIG_WRITE_FROM_ANSWER"}]
        write_json(path, manifest)
        self.seal()
        _, second = self.learn("after")
        self.assertEqual(first["rules"], second["rules"])
        self.assertFalse(Dataset.validate(self.data).passed)

    def test_known_constraint_blocks_successful_contaminated_train(self):
        path = self.data / "runs/normal-start/events.jsonl"
        raw = lines(path)
        raw[0].update(operation="write", syscall="write")
        write_jsonl(path, raw)
        npath = self.data / "normalized/normal-start/events.jsonl"
        rows = lines(npath)
        rows[0].update(operation="write", syscall="write", learning_eligible=True)
        for row in rows:
            row["source_event_refs"][0]["sha256"] = digest(path.read_bytes())
        write_jsonl(npath, rows)
        self.seal()
        result, profile = self.learn()
        self.assertFalse(any(r["resource"]["resource_id"] == "config" for r in profile["rules"]))
        self.assertEqual(read(result.report_path)["exclusion_counts"]["CONSTRAINT_NOT_ALLOWED"], 1)

    def test_forged_success_cannot_override_raw_unknown(self):
        path = self.data / "normalized/normal-start/events.jsonl"
        rows = lines(path)
        rows[-1].update(result="success", errno=0, learning_eligible=True, normalization_status="usable")
        write_jsonl(path, rows)
        self.seal()
        with self.assertRaisesRegex(ContractError, "derived fact differs"):
            self.learn()

    def test_derived_identity_and_path_are_checked(self):
        for changes in ({"subject_id": "admin"}, {"relative_path": "another.json"}, {"instance_id": "other"}):
            with self.subTest(changes=changes):
                path = self.data / "normalized/normal-start/events.jsonl"
                original = lines(path)
                bad = copy.deepcopy(original)
                bad[0].update(changes)
                write_jsonl(path, bad)
                self.seal()
                with self.assertRaises(ContractError):
                    self.learn()
                write_jsonl(path, original)
                self.seal()

    def test_duplicate_normalized_source_is_not_counted_twice(self):
        path = self.data / "normalized/normal-start/events.jsonl"
        rows = lines(path)
        duplicate = dict(rows[0], normalized_id="duplicate")
        write_jsonl(path, rows + [duplicate])
        self.seal()
        with self.assertRaisesRegex(ContractError, "multiple derived rows"):
            self.learn()

    def test_source_line_hash_and_id_are_verified(self):
        path = self.data / "normalized/normal-start/events.jsonl"
        rows = lines(path)
        rows[0]["source_event_refs"][0]["event_id"] = "made-up-event"
        write_jsonl(path, rows)
        self.seal()
        self.assertFalse(Dataset.validate(self.data).passed)

    def test_changed_payload_without_rehash_is_rejected(self):
        with (self.data / "runs/normal-start/events.jsonl").open("ab") as out:
            out.write(b" ")
        self.assertFalse(Dataset.validate(self.data).passed)
        with self.assertRaisesRegex(ContractError, "checksum mismatch"):
            self.learn()

    def test_missing_payload_and_unlisted_file_are_rejected(self):
        missing = self.data / "runs/normal-start/outcomes.jsonl"
        data = missing.read_bytes()
        missing.unlink()
        self.assertFalse(Dataset.validate(self.data).passed)
        missing.write_bytes(data)
        (self.data / "unlisted.txt").write_text("extra", encoding="utf-8")
        self.assertFalse(Dataset.validate(self.data).passed)

    def test_references_cannot_escape_package(self):
        for value in ("../outside.json", "/etc/passwd", "C:/secret", "specs/../business.json", "specs\\business.json"):
            with self.subTest(path=value), self.assertRaises(ContractError):
                Package(self.data).reference({"id": "x", "version": "1", "path": value, "sha256": "0" * 64})

    def test_symlink_payload_is_rejected(self):
        target = self.work / "outside.json"
        target.write_text("{}", encoding="utf-8")
        try:
            os.symlink(target, self.data / "linked.json")
        except OSError:
            self.skipTest("symlink creation is not permitted on this host")
        with self.assertRaisesRegex(ContractError, "link/reparse"):
            Package(self.data).read("linked.json")

    def test_same_family_cannot_cross_splits(self):
        path = self.data / "dataset.json"
        index = read(path)
        index["run_refs"][1]["family_id"] = index["run_refs"][0]["family_id"]
        write_json(path, index)
        meta_path = self.data / "runs/normal-restart/metadata.json"
        meta = read(meta_path)
        meta["family_id"] = index["run_refs"][0]["family_id"]
        write_json(meta_path, meta)
        self.seal()
        with self.assertRaisesRegex(ContractError, "crosses splits"):
            self.learn()

    def test_control_pair_cannot_cross_splits(self):
        index = read(self.data / "dataset.json")
        for run in index["run_refs"][:2]:
            run["comparison_id"] = "same-pair"
            path = self.data / run["path"] / "metadata.json"
            meta = read(path)
            meta["comparison_id"] = "same-pair"
            write_json(path, meta)
        write_json(self.data / "dataset.json", index)
        self.seal()
        with self.assertRaisesRegex(ContractError, "crosses splits"):
            self.learn()

    def test_input_variant_cannot_cross_splits(self):
        path = self.data / "runs/normal-restart/metadata.json"
        meta = read(path)
        meta["input_refs"][0]["id"] = "input-normal-start"
        write_json(path, meta)
        self.seal()
        with self.assertRaisesRegex(ContractError, "crosses splits"):
            self.learn()

    def test_view_cannot_expose_test_runs(self):
        path = self.data / "learning-view.json"
        view = read(path)
        view["normalized_refs"].append(file_ref(self.data, "normalized/try-config-write/events.jsonl", "try-config-write"))
        write_json(path, view)
        self.seal()
        with self.assertRaisesRegex(ContractError, "exposes other splits"):
            self.learn()

    def test_evaluation_view_cannot_be_learning_input(self):
        self.config["learning_view_ref"] = file_ref(self.data, "evaluation-view.json", "B-collector-fixture")
        with self.assertRaisesRegex(ContractError, "learning-view.json"):
            self.learn()

    def test_fixture_requires_explicit_opt_in(self):
        self.config.pop("allow_fixture")
        with self.assertRaises(ContractError):
            self.learn()

    def test_new_rules_do_not_silently_authorize_other_subjects_or_actions(self):
        _, profile = self.learn()
        for changes in ({"subject_id": "other"}, {"service_id": "other"}, {"resource_id": "unknown"},
                        {"operation": "create"}, {"normalization_status": "unresolved"}):
            with self.subTest(changes=changes):
                result = Policy.judge(self.probe(**changes), profile)
                self.assertEqual(result.verdict, "unsupported")
                self.assertFalse(result.enforced)

    def test_exact_rule_does_not_cover_sibling_or_parent(self):
        _, profile = self.learn()
        for name in ("other.json", "device.json/child", ".", "device.json.bak"):
            self.assertEqual(Policy.judge(self.probe(relative_path=name), profile).verdict, "deny")

    def test_raw_event_path_does_not_become_an_allow_without_normalization(self):
        _, profile = self.learn()
        raw = Event(lines(self.data / "runs/normal-start/events.jsonl")[0])
        self.assertEqual(Policy.judge(raw, profile).verdict, "unsupported")

    def test_record_values_are_validated_and_defensively_copied(self):
        row = self.probe()
        model = NormalizedEvent(row)
        row["source_event_refs"][0]["event_id"] = "changed"
        copy_value = model.source_event_refs
        copy_value.clear()
        self.assertTrue(model.source_event_refs)
        self.assertNotEqual(model.source_event_refs[0]["event_id"], "changed")
        with self.assertRaises(ContractError):
            NormalizedEvent(dict(self.probe(), schema_version="3.0"))
        with self.assertRaises(ContractError):
            NormalizedEvent(dict(self.probe(), monotonic_ns=True))

    def test_paths_and_dual_path_operations_are_strict(self):
        for path in ("../device.json", "/device.json", "a//b", "a/./b", "a\\b"):
            with self.subTest(path=path), self.assertRaises(ContractError):
                NormalizedEvent(self.probe(relative_path=path))
        with self.assertRaises(ContractError):
            NormalizedEvent(self.probe(operation="rename"))

    def test_portable_package_names_reject_windows_device_aliases(self):
        for path in ("NUL", "specs/COM1.json", "specs/file.json.", "specs/file.json ", "specs/a?.json"):
            with self.subTest(path=path), self.assertRaises(ContractError):
                Package(self.data).path(path)

    def test_missing_launch_information_does_not_get_invented(self):
        path = self.data / "runs/normal-start/metadata.json"
        meta = read(path)
        meta["target"].pop("launch_info")
        write_json(path, meta)
        self.seal()
        report = Dataset.validate(self.data)
        self.assertFalse(report.passed)
        self.assertIn("launch_info", report.errors[0]["context"]["location"])

    def test_normalized_time_must_come_from_source(self):
        path = self.data / "normalized/normal-start/events.jsonl"
        rows = lines(path)
        rows[0]["monotonic_ns"] += 1
        write_jsonl(path, rows)
        self.seal()
        with self.assertRaisesRegex(ContractError, "derived time differs"):
            self.learn()

    def test_replay_rejects_a_profile_from_other_specifications(self):
        _, profile = self.learn()
        profile["backend_requirements"]["constraints_ref"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ContractError, "specification baselines differ"):
            Policy.validate_replay(profile, self.data, "validation")

    def test_json_duplicate_keys_and_nonfinite_values_are_rejected(self):
        for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e999}'):
            with self.subTest(raw=raw), self.assertRaises(ContractError):
                strict_json(raw, "probe")

    def test_cannot_write_outputs_into_input_or_overwrite_existing(self):
        with self.assertRaises(ContractError):
            Policy.learn(self.data, self.config, self.data / "policy")
        self.learn()
        with self.assertRaises(ContractError):
            self.learn()

    def test_unsupported_methods_and_invalid_compilation_are_explicit(self):
        for method in ("grouped", "manual"):
            with self.subTest(method=method), self.assertRaises(ContractError) as error:
                Policy.learn(self.data, dict(self.config, method=method), self.work / method)
            self.assertEqual(error.exception.code, "CAPABILITY_UNSUPPORTED")
        with self.assertRaises(ContractError) as error:
            Policy.compile({}, {}, {})
        self.assertEqual(error.exception.code, "DATA_INVALID")

    def test_replay_refuses_held_out_data(self):
        _, profile = self.learn()
        for split in ("test", "development"):
            with self.subTest(split=split), self.assertRaises(ContractError):
                Policy.validate_replay(profile, self.data, split)

    def test_profile_cannot_extend_scope_or_misstate_exact_depth(self):
        _, profile = self.learn()
        modified = copy.deepcopy(profile)
        modified["rules"][0]["actions"] = ["create"]
        with self.assertRaises(ContractError):
            Profile(modified)
        modified = copy.deepcopy(profile)
        modified["rules"][0]["resource"]["recursive"] = True
        with self.assertRaises(ContractError):
            Profile(modified)

    def test_fixture_cannot_be_marked_installed_and_approval_needs_a_reviewer(self):
        _, profile = self.learn()
        modified = copy.deepcopy(profile)
        modified["status"] = "installed"
        with self.assertRaises(ContractError):
            Profile(modified)
        modified = copy.deepcopy(profile)
        modified["approval"]["status"] = "approved"
        with self.assertRaises(ContractError):
            Profile(modified)

    def test_duplicate_checksum_line_is_rejected(self):
        path = self.data / "checksums.sha256"
        raw = path.read_bytes()
        path.write_bytes(raw + raw.splitlines()[0] + b"\n")
        self.assertFalse(Dataset.validate(self.data).passed)

    def test_exported_schema_matches_canonical_definitions(self):
        self.assertEqual(read(ROOT / "schemas/contracts-3.1.schema.json"), export_schema())
        cases = read(ROOT / "schemas/fixtures/cases.json")
        for case in cases:
            with self.subTest(case=case["file"]):
                value = read(ROOT / "schemas/fixtures" / case["file"])
                if case["valid"]:
                    checked(case["model"], value)
                else:
                    with self.assertRaises(ContractError):
                        checked(case["model"], value)


if __name__ == "__main__":
    unittest.main()
