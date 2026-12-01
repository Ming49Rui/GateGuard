"""Structure/integrity validation and a restricted learning reader.

Learning reads normal train/validation facts. Other splits' payload bytes are
hashed, not parsed as behavior. Identity/source metadata is read solely to
check grouping and references. No evaluation inventory is used to make rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .io import Package, digest
from .models import checked, unique
from .schema import ContractError, SPLITS, _valid_format
from .access import matches


def business_permission(spec: dict, subject: str, resource: str, relative: str, action: str) -> str:
    if {"subject_id": subject, "resource_id": resource} not in spec["scope"]:
        return "unspecified"
    candidates = [a for a in spec["authorizations"] if a["subject_id"] == subject
                  and a["resource_id"] == resource and action in a["actions"] and matches(a, relative)]
    if not candidates:
        return spec["default_permission"]
    def priority(a):
        return (0 if a["relative_path"] == "." else len(a["relative_path"].split("/")), a["match"] == "exact")
    best = max(priority(a) for a in candidates)
    permissions = {a["expected_permission"] for a in candidates if priority(a) == best}
    if len(permissions) != 1:
        raise ContractError("POLICY_CONFLICT", "equal priority business rules disagree", relative)
    return permissions.pop()


def check_basis(reference: dict | None, expected: str, business: dict, subject: str,
                resource: str, relative: str, action: str) -> None:
    actual = business_permission(business, subject, resource, relative, action)
    if actual != expected:
        raise ContractError("DATA_INVALID", "declared permission differs from business specification", relative)
    if expected == "unspecified" and reference is None:
        return
    if reference is None or reference["spec_id"] != business["spec_id"] or reference["version"] != business["version"]:
        raise ContractError("DATA_INVALID", "missing/wrong business basis", relative)
    aid = reference["authorization_id"]
    if aid is None:
        if expected != business["default_permission"]:
            raise ContractError("DATA_INVALID", "default basis does not justify this permission", relative)
    else:
        source = next((a for a in business["authorizations"] if a["authorization_id"] == aid), None)
        if (source is None or source["subject_id"] != subject or source["resource_id"] != resource
                or source["expected_permission"] != expected or action not in source["actions"] or not matches(source, relative)):
            raise ContractError("DATA_INVALID", "authorization basis does not cover this operation", relative)


@dataclass
class DatasetValidationReport:
    status: str
    errors: list[dict] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)
    unchecked_items: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == "passed"

    def to_dict(self) -> dict:
        return vars(self).copy()


class LearningDataset:
    def __init__(self, directory: Path):
        self.package = p = Package(directory)
        p.checksums()
        self.index = index = p.json("dataset.json", "DatasetIndex")
        unique(index["run_refs"], "run_id", "dataset.run_refs")
        paths = [r["path"] for r in index["run_refs"]]
        if len(set(paths)) != len(paths):
            raise ContractError("DATA_INVALID", "different runs share a payload directory", "run_refs")
        self.runs = {r["run_id"]: r for r in index["run_refs"]}
        p.reference(index["quality_report_ref"])
        for item in index["input_refs"]:
            p.reference(item)
        for item in index["spec_refs"].values():
            if item is not None:
                p.reference(item)
        self.split = p.json(p.reference(index["split_ref"]), "SplitIndex")
        if self.split["dataset_id"] != index["dataset_id"]:
            raise ContractError("DATA_INVALID", "split dataset ID mismatch", "splits.json")
        self.run_split: dict[str, str] = {}
        for split in SPLITS:
            for run in self.split[split]:
                if run not in self.runs or run in self.run_split:
                    raise ContractError("DATA_INVALID", "unknown or repeated split run", run)
                if split in ("train", "validation") and self.runs[run]["label"] != "normal":
                    raise ContractError("DATA_INVALID", "non-normal run in learning splits", run)
                self.run_split[run] = split
        if self.run_split.keys() != self.runs.keys():
            raise ContractError("DATA_INVALID", "split does not cover dataset runs", "splits.json")
        self.metadata = {}
        edges: dict[str, str] = {}
        for run, item in self.runs.items():
            prefix = item["path"]
            if digest(p.read(prefix + "/checksums.sha256")) != item["sha256"]:
                raise ContractError("DATA_INVALID", "run checksum index mismatch", run)
            p.checksums(prefix)
            meta = p.json(prefix + "/metadata.json", "Metadata")
            self.metadata[run] = meta
            for reference in (meta["source_archive_ref"], meta["capabilities_ref"], meta["bindings_ref"]):
                if reference is not None:
                    p.reference(reference, prefix)
            for key in ("run_id", "family_id", "comparison_id"):
                if meta[key] != item[key]:
                    raise ContractError("DATA_INVALID", "run metadata differs from index", f"{run}.{key}")
            if meta["target"]["service_id"] != item["service_id"]:
                raise ContractError("DATA_INVALID", "target service differs from index", run)
            # Metadata carries source identities, never evaluation outcomes.
            group_keys = ["family:" + item["family_id"]]
            if item["comparison_id"]:
                group_keys.append("comparison:" + item["comparison_id"])
            for source in meta["input_refs"]:
                p.reference(source, prefix)
                group_keys.extend(["input-id:" + source["id"], "input-hash:" + source["sha256"]])
            for key in group_keys:
                if key in edges and edges[key] != self.run_split[run]:
                    raise ContractError("DATA_INVALID", "same source/family/comparison crosses splits", key)
                edges[key] = self.run_split[run]
            for key, item_ref in meta["spec_refs"].items():
                baseline = index["spec_refs"][key]
                if (item_ref is None) != (baseline is None):
                    raise ContractError("DATA_INVALID", "spec baseline mismatch", f"{run}.{key}")
                if item_ref is not None:
                    p.reference(item_ref, prefix)
                    if any(item_ref[k] != baseline[k] for k in ("id", "version", "sha256")):
                        raise ContractError("DATA_INVALID", "different spec baseline", f"{run}.{key}")
        self.view = view = p.json("learning-view.json", "LearningView")
        if (view["dataset_id"] != index["dataset_id"] or view["train_runs"] != self.split["train"]
                or view["validation_runs"] != self.split["validation"] or view["split_ref"] != index["split_ref"]):
            raise ContractError("DATA_INVALID", "learning view differs from split index", "learning-view.json")
        mapping = {"subject_catalog_ref": "subject_catalog", "resource_catalog_ref": "resource_catalog", "constraints_ref": "learning_constraints"}
        models = {"subject_catalog": "SubjectCatalog", "resource_catalog": "ResourceCatalog", "learning_constraints": "LearningConstraints"}
        specs = {}
        for view_key, spec_key in mapping.items():
            if view[view_key] != index["spec_refs"][spec_key]:
                raise ContractError("DATA_INVALID", "learning spec differs from dataset baseline", view_key)
            reference = view[view_key]
            spec = p.json(p.reference(reference), models[spec_key])
            for basis in spec["basis_refs"]:
                if not basis["source"].startswith(("https://", "http://")):
                    p.read(basis["source"].split("#", 1)[0])
            id_key = "constraints_id" if spec_key == "learning_constraints" else "catalog_id"
            if spec[id_key] != reference["id"] or spec["version"] != reference["version"]:
                raise ContractError("DATA_INVALID", "spec identity/version mismatch", reference["path"])
            specs[spec_key] = spec
        self.subjects, self.resources, self.constraints = (specs[k] for k in models)
        if self.constraints["derived_from"] != index["spec_refs"]["business_spec"]:
            raise ContractError("DATA_INVALID", "constraints refer to another business specification", "derived_from")
        self.subject_map = {s["service_id"]: s["subject_id"] for s in self.subjects["subjects"]}
        self.resource_map = {r["resource_id"]: r for r in self.resources["resources"]}
        for boundary in self.constraints["boundaries"]:
            if boundary["subject_id"] not in self.subject_map.values() or boundary["resource_id"] not in self.resource_map:
                raise ContractError("DATA_INVALID", "unknown constraint subject/resource", boundary["boundary_id"])
        for scope in self.constraints["scope"]:
            if scope["subject_id"] not in self.subject_map.values() or scope["resource_id"] not in self.resource_map:
                raise ContractError("DATA_INVALID", "unknown constraint scope", "LearningConstraints.scope")
        unique(view["normalized_refs"], "id", "learning.normalized_refs")
        self.normalized_refs = {r["id"]: r for r in view["normalized_refs"]}
        if self.normalized_refs.keys() != set(view["train_runs"] + view["validation_runs"]):
            raise ContractError("DATA_INVALID", "learning view exposes other splits or omits runs", "normalized_refs")
        for run, reference in self.normalized_refs.items():
            if reference["path"] != f"normalized/{run}/events.jsonl":
                raise ContractError("DATA_INVALID", "normalized ref must name its own run", reference["path"])
            p.reference(reference)

    def rows(self, split: str) -> list[dict]:
        if split not in ("train", "validation"):
            raise ContractError("DATA_INVALID", "learning/replay cannot load test or development behavior", split)
        rows = []
        for run in self.split[split]:
            rows.extend(self.run_rows(run))
        return rows

    def run_rows(self, run: str, *, full_validation: bool = False) -> list[dict]:
        if not full_validation and self.run_split[run] not in ("train", "validation"):
            raise ContractError("DATA_INVALID", "attempt to parse held-out behavior", run)
        p, item, meta = self.package, self.runs[run], self.metadata[run]
        prefix = item["path"]
        # Projection: authorizations, expected_outcomes and operation answers
        # from manifests never reach the rule generator.
        manifest = p.json(prefix + "/manifest.json")
        header = {key: manifest.get(key) for key in ("label", "family_id", "service_id", "scenario_id", "spec_refs")}
        if any(header[k] != item[k] for k in ("label", "family_id", "service_id")) or header["scenario_id"] != meta["scenario_id"]:
            raise ContractError("DATA_INVALID", "manifest header differs from run metadata", run)
        if header["spec_refs"] != meta["spec_refs"]:
            raise ContractError("DATA_INVALID", "manifest/metadata specs differ", run)
        raw = p.jsonl(prefix + "/events.jsonl", "Event")
        unique(raw, "event_id", run)
        rows = p.jsonl(f"normalized/{run}/events.jsonl", "NormalizedEvent")
        unique(rows, "normalized_id", run)
        seen_sources = set()
        for row in rows:
            if row["run_id"] != run or row["service_id"] != item["service_id"] or row["instance_id"] != meta["target"]["instance_id"]:
                raise ContractError("DATA_INVALID", "derived target/run identity mismatch", row["normalized_id"])
            expected_subject = self.subject_map.get(item["service_id"])
            if row["subject_id"] is not None and row["subject_id"] != expected_subject:
                raise ContractError("DATA_INVALID", "derived subject differs from trusted target", row["normalized_id"])
            for key in ("subject_catalog", "resource_catalog", "learning_constraints"):
                if row["source_spec_refs"].get(key) != meta["spec_refs"][key]:
                    raise ContractError("DATA_INVALID", "normalization spec reference mismatch", row["normalized_id"])
            for source_index, source in enumerate(row["source_event_refs"]):
                if source["run_id"] != run or source["path"] != "events.jsonl":
                    raise ContractError("DATA_INVALID", "source reference points outside its run events", row["normalized_id"])
                if source["sha256"] != digest(p.read(prefix + "/events.jsonl")) or source["line"] > len(raw):
                    raise ContractError("DATA_INVALID", "source hash/line mismatch", row["normalized_id"])
                event = raw[source["line"] - 1]
                source_key = (run, source["line"])
                if source_key in seen_sources:
                    raise ContractError("DATA_INVALID", "raw event counted by multiple derived rows", row["normalized_id"])
                seen_sources.add(source_key)
                if event["event_id"] != source["event_id"] or event["run_id"] != run:
                    raise ContractError("DATA_INVALID", "source event identity mismatch", row["normalized_id"])
                if source_index == 0 and any(row[k] != event[k] for k in ("ts", "monotonic_ns")):
                    raise ContractError("DATA_INVALID", "derived time differs from first source event", row["normalized_id"])
                for key in ("service_id", "instance_id", "operation", "result", "errno", "evidence_kind", "syscall", "operation_id", "clock_id"):
                    if event[key] != row[key]:
                        raise ContractError("DATA_INVALID", "derived fact differs from original event", f"{row['normalized_id']}.{key}")
                if event["resource_id"] is not None and row["resource_id"] != event["resource_id"]:
                    raise ContractError("DATA_INVALID", "derived resource differs from original mapping", row["normalized_id"])
                if event["cgroup_id"] != meta["target"]["cgroup_id"] or event["clock_id"] != meta["clock_id"]:
                    raise ContractError("DATA_INVALID", "original event not bound to declared target/clock", row["normalized_id"])
                if event["evidence_kind"] != meta["target"]["launch_info"]["evidence_kind"]:
                    raise ContractError("DATA_INVALID", "event and launch evidence kinds differ", row["normalized_id"])
                if row["normalization_status"] == "usable":
                    self._check_path(row, event["path"], meta)
                    if row["operation"] == "rename":
                        self._check_path(row, event["target_path"], meta, target=True)
        if len(seen_sources) != len(raw):
            raise ContractError("DATA_INVALID", "derived records omit original facts", run)
        return rows

    def _check_path(self, row: dict, path: str | None, meta: dict, target: bool = False) -> None:
        prefix = "target_" if target else ""
        rid, relative = row[prefix + "resource_id"], row[prefix + "relative_path"]
        if rid not in self.resource_map or relative is None:
            raise ContractError("DATA_INVALID", "usable row lacks a registered resource", row["normalized_id"])
        base = self.resource_map[rid]["root_relative_path"]
        root = meta["target"]["launch_info"]["live_root"]
        expected = root + ("/" + base if base != "." else "") + ("/" + relative if relative != "." else "")
        if not isinstance(path, str) or not _valid_format("linux_absolute", path) or path != expected:
            raise ContractError("DATA_INVALID", "normalized path differs from registered live root/resource", row["normalized_id"])
        candidates = []
        for resource in self.resources["resources"]:
            stem = root + ("/" + resource["root_relative_path"] if resource["root_relative_path"] != "." else "")
            if path == stem or resource["resource_type"] == "directory" and path.startswith(stem + "/"):
                candidates.append((len(stem), resource["resource_id"]))
        if not candidates:
            raise ContractError("DATA_INVALID", "path has no registered resource", row["normalized_id"])
        depth = max(n for n, _ in candidates)
        if [r for n, r in candidates if n == depth] != [rid]:
            raise ContractError("DATA_INVALID", "ambiguous/non-specific resource mapping", row["normalized_id"])


class Dataset:
    @staticmethod
    def validate(dataset_dir: Path) -> DatasetValidationReport:
        try:
            data = LearningDataset(dataset_dir)
            p = data.package
            business = p.json(p.reference(data.index["spec_refs"]["business_spec"]), "BusinessSpec")
            business_ref = data.index["spec_refs"]["business_spec"]
            if business["spec_id"] != business_ref["id"] or business["version"] != business_ref["version"]:
                raise ContractError("DATA_INVALID", "business spec identity/version mismatch", "BusinessSpec")
            for entry in business["scope"] + business["authorizations"]:
                if entry["subject_id"] not in data.subject_map.values() or entry["resource_id"] not in data.resource_map:
                    raise ContractError("DATA_INVALID", "business references an unknown subject/resource", "BusinessSpec")
            evaluation = p.json("evaluation-view.json", "EvaluationView")
            if (evaluation["dataset_id"] != data.index["dataset_id"] or evaluation["test_runs"] != data.split["test"]
                    or evaluation["development_runs"] != data.split["development"]
                    or evaluation["split_ref"] != data.index["split_ref"]
                    or evaluation["business_spec_ref"] != data.index["spec_refs"]["business_spec"]
                    or evaluation["inventory_ref"] != data.index["spec_refs"]["evaluation_inventory"]):
                raise ContractError("DATA_INVALID", "evaluation view differs from dataset", "evaluation-view.json")
            if evaluation["inventory_ref"] is not None:
                inventory = p.json(p.reference(evaluation["inventory_ref"]), "EvaluationInventory")
                if inventory["business_spec_ref"] != business_ref:
                    raise ContractError("DATA_INVALID", "inventory refers to a different business spec", "EvaluationInventory")
                for case in inventory["cases"]:
                    check_basis(case["basis_ref"], case["expected_permission"], business, case["subject_id"],
                                case["resource_id"], case["relative_path"], case["operation"])
            p.json(p.reference(data.index["quality_report_ref"]), "QualityReport")
            for run, item in data.runs.items():
                base = item["path"]
                manifest = p.json(base + "/manifest.json", "ScenarioManifest")
                operations = {op["operation_id"]: op for op in manifest["operations"]}
                for op in operations.values():
                    if op["actor_service_id"] != item["service_id"]:
                        raise ContractError("DATA_INVALID", "operation actor differs from target", run)
                    check_basis(op["basis_ref"], op["expected_permission"], business, data.subject_map[item["service_id"]],
                                op["resource_id"], op["relative_path"], op["operation"])
                outcomes = p.jsonl(base + "/outcomes.jsonl", "Outcome")
                unique(outcomes, "operation_id", run)
                for outcome in outcomes:
                    if (outcome["run_id"] != run or outcome["operation_id"] not in operations
                            or outcome["service_id"] != item["service_id"]
                            or outcome["instance_id"] != data.metadata[run]["target"]["instance_id"]):
                        raise ContractError("DATA_INVALID", "outcome identity/reference mismatch", run)
                decisions = p.jsonl(base + "/decisions.jsonl", "Decision")
                unique(decisions, "decision_id", run)
                raw = p.jsonl(base + "/events.jsonl", "Event")
                event_ids = {event["event_id"] for event in raw}
                for decision in decisions:
                    if (decision["run_id"] != run or decision["event_id"] is not None and decision["event_id"] not in event_ids
                            or decision["operation_id"] is not None and decision["operation_id"] not in operations):
                        raise ContractError("DATA_INVALID", "decision reference mismatch", run)
                for stage in ("initial", "final"):
                    truth = p.json(base + f"/{stage}_files.json", "FileTruth")
                    if truth["run_id"] != run or truth["stage"] != stage:
                        raise ContractError("DATA_INVALID", "file truth stage/run mismatch", run)
                if item["label"] == "recovery":
                    p.json(base + "/damage_files.json", "FileTruth")
                data.run_rows(run, full_validation=True)
            unchecked = ["Linux access enforcement, object aliases and recovery not checked by this validator"]
            if business["approval"]["status"] != "approved":
                unchecked.append("business permission table pending human review")
            return DatasetValidationReport("passed", checks=["structure", "references", "checksums", "split isolation", "provenance"], unchecked_items=unchecked)
        except ContractError as exc:
            return DatasetValidationReport("failed", errors=[exc.to_dict()])
