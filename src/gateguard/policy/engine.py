"""Exact-file rule generation, explanation and replay for B stages 1--3."""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from gateguard.contracts import ContractError, LearnConfig, Profile, checked
from gateguard.contracts.access import constraint_permission
from gateguard.contracts.dataset import LearningDataset
from gateguard.contracts.io import digest, json_bytes, write_json
from gateguard.guard.decision import decide

IMPLEMENTATION_VERSION = "B-0.1.0"
SUPPORTED_ACTIONS = ("read", "write")


@dataclass
class LearnResult:
    profile_path: Path
    report_path: Path
    provenance_path: Path
    input_hashes: dict
    status: str = "candidate"

    def to_dict(self) -> dict:
        return {"profile_path": str(self.profile_path), "report_path": str(self.report_path),
                "provenance_path": str(self.provenance_path), "input_hashes": self.input_hashes,
                "status": self.status}


@dataclass
class RuleExplanation:
    rule_id: str
    summary: str
    sources: list[dict]
    limits: list[str]

    def to_dict(self) -> dict:
        return vars(self).copy()


@dataclass
class ValidationReport:
    split: str
    counts: dict
    coverage: float | None
    records: list[dict]

    def to_dict(self) -> dict:
        return {"split": self.split, "unit": "normalized_record", "counts": self.counts,
                "coverage": self.coverage, "records": self.records,
                "enforcement_tested": False, "business_completion_tested": False}


def _replay(profile: Profile, rows: list[dict], split: str) -> ValidationReport:
    counts = {key: 0 for key in ("allow", "deny", "unsupported", "skipped")}
    records = []
    for row in rows:
        if row["result"] != "success":
            counts["skipped"] += 1
            records.append({"normalized_id": row["normalized_id"], "verdict": "skipped", "reason": "failed/unknown result"})
            continue
        decision = decide(row, profile)
        counts[decision.verdict] += 1
        records.append({"normalized_id": row["normalized_id"], **decision.to_dict()})
    total = counts["allow"] + counts["deny"] + counts["unsupported"]
    return ValidationReport(split, counts, counts["allow"] / total if total else None, records)


class Policy:
    @staticmethod
    def learn(dataset_dir: Path, config: LearnConfig | Mapping, output_dir: Path) -> LearnResult:
        config = checked("LearnConfig", config)
        if config["method"] != "exact":
            raise ContractError("CAPABILITY_UNSUPPORTED", "this delivery implements method=exact only", "method")
        data = LearningDataset(dataset_dir)
        p = data.package
        if config["learning_view_ref"]["path"] != "learning-view.json":
            raise ContractError("DATA_INVALID", "learning input must be learning-view.json", "learning_view_ref")
        p.reference(config["learning_view_ref"])
        if (config["learning_view_ref"]["id"] != data.index["dataset_id"]
                or config["learning_view_ref"]["version"] != data.index["version"]):
            raise ContractError("DATA_INVALID", "learning view identity/version mismatch", "learning_view_ref")
        for key in ("subject_catalog_ref", "resource_catalog_ref", "constraints_ref"):
            if config[key] != data.view[key]:
                raise ContractError("DATA_INVALID", "config differs from declared learning view", key)
        if not config["allowed_resources"] or not set(config["allowed_resources"]) <= data.resource_map.keys():
            raise ContractError("DATA_INVALID", "unknown/empty allowed resource scope", "allowed_resources")
        subject = data.subject_map.get(config["service_id"])
        if subject is None:
            raise ContractError("DATA_INVALID", "service has no registered subject", "service_id")
        allow_fixture = config.get("allow_fixture", False)
        bases_approved = all(b["review_status"] == "approved" for spec in (data.subjects, data.resources, data.constraints) for b in spec["basis_refs"])
        if not bases_approved and not allow_fixture:
            raise ContractError("PRECONDITION_FAILED", "permission basis pending review", "basis_refs")
        train, validation = data.rows("train"), data.rows("validation")
        buckets: dict[tuple, list] = {}
        excluded = []
        for row in train:
            reasons = []
            if row["service_id"] != config["service_id"] or row["subject_id"] != subject:
                reasons.append("OTHER_SUBJECT")
            if row["normalization_status"] != "usable":
                reasons.append("UNRESOLVED")
            if row["result"] != "success":
                reasons.append("RESULT_NOT_SUCCESS")
            if not row["learning_eligible"]:
                reasons.append("NOT_ADMITTED")
            if data.metadata[row["run_id"]]["target"]["cgroup_id"] is None:
                reasons.append("TARGET_UNVERIFIED")
            if row["operation"] not in SUPPORTED_ACTIONS:
                reasons.append("ACTION_UNSUPPORTED")
            if row["resource_id"] not in config["allowed_resources"]:
                reasons.append("RESOURCE_OUT_OF_SCOPE")
            if row["evidence_kind"] != "real" and not (allow_fixture and row["evidence_kind"] == "fixture"):
                reasons.append("EVIDENCE_NOT_REAL")
            if row["evidence_kind"] == "real" and not bases_approved:
                reasons.append("BASIS_NOT_APPROVED")
            boundary_ids = []
            if row["subject_id"] is not None and row["resource_id"] is not None and row["relative_path"] is not None:
                allowed, boundary_ids = constraint_permission(data.constraints, row["subject_id"], row["resource_id"], row["relative_path"], row["operation"])
                if not allowed:
                    reasons.append("CONSTRAINT_NOT_ALLOWED")
            else:
                reasons.append("OBJECT_UNKNOWN")
            if reasons:
                excluded.append({"run_id": row["run_id"], "normalized_id": row["normalized_id"], "reasons": reasons})
                continue
            key = (subject, row["resource_id"], row["relative_path"])
            buckets.setdefault(key, []).append({"row": row, "boundary_ids": boundary_ids})
        if not buckets:
            raise ContractError("PRECONDITION_FAILED", "no admissible supported observations", "train", excluded=excluded)
        rules = []
        for (sid, rid, relative), items in sorted(buckets.items()):
            actions = sorted({i["row"]["operation"] for i in items})
            rule_id = "exact:" + digest(json_bytes([sid, rid, relative, actions]))[:20]
            sources = [{"run_id": i["row"]["run_id"], "normalized_id": i["row"]["normalized_id"],
                        "event_refs": i["row"]["source_event_refs"], "boundary_ids": i["boundary_ids"]} for i in items]
            rules.append({"rule_id": rule_id, "subject_id": sid,
                          "resource": {"resource_id": rid, "logical_root": data.resource_map[rid]["logical_root"],
                                       "relative_path": relative, "match": "exact", "recursive": False, "max_depth": 0},
                          "actions": actions, "effect": "allow", "sources": sources, "support_count": len(sources),
                          "validation": {"source": "observed normal train + explicit constraints", "linux_tested": False},
                          "review_status": "pending"})
        input_hashes = {"dataset_checksums": digest(p.read("checksums.sha256")),
                        "learning_view": digest(p.read("learning-view.json")), "config": digest(json_bytes(config))}
        profile_id = "profile:" + digest(json_bytes([rules, input_hashes]))[:20]
        profile = Profile({"schema_version": "3.1", "profile_id": profile_id, "version": profile_id,
                           "service_id": config["service_id"],
                           "scope": {"subjects": [subject], "resources": sorted(config["allowed_resources"]), "actions": list(SUPPORTED_ACTIONS)},
                           "rules": rules, "backend_requirements": {"backend": "offline", "fixture_only": allow_fixture,
                                                                       "implementation_version": IMPLEMENTATION_VERSION,
                                                                       **{k: config[k] for k in ("subject_catalog_ref", "resource_catalog_ref", "constraints_ref")}},
                           "validation_report": None, "approval": {"reviewer": None, "reviewed_at": None, "status": "pending"},
                           "status": "candidate"})
        replay = _replay(profile, validation, "validation")
        report = {"schema_version": "3.1", "method": "exact", "fixture_only": allow_fixture,
                  "train_records": len(train), "admitted_records": sum(len(v) for v in buckets.values()),
                  "rule_count": len(rules), "excluded": excluded,
                  "exclusion_counts": dict(Counter(r for e in excluded for r in e["reasons"])),
                  "validation": replay.to_dict(), "claim": "offline candidate; no installation or Linux enforcement tested"}
        code_root = Path(__file__).resolve().parents[1]
        code_hashes = {f.relative_to(code_root).as_posix(): digest(f.read_bytes())
                       for folder in ("contracts", "policy", "guard") for f in sorted((code_root / folder).glob("*.py"))}
        provenance = {"implementation_version": IMPLEMENTATION_VERSION, "python": sys.version.split()[0],
                      "code_hashes": code_hashes, "input_hashes": input_hashes,
                      "parsed_files": sorted(p.parsed_paths), "config": config,
                      "note": "held-out behavior and evaluation answers were not parsed by learning"}
        output = Path(output_dir).absolute()
        root = Path(dataset_dir).resolve()
        if output.resolve().is_relative_to(root) or root.is_relative_to(output.resolve()):
            raise ContractError("PRECONDITION_FAILED", "output must be separate from input package", str(output))
        try:
            output.mkdir(parents=True, exist_ok=False)
        except OSError as exc:
            raise ContractError("PRECONDITION_FAILED", "output must be a new writable directory", str(output)) from exc
        for name, value in (("profile.json", profile.to_dict()), ("learn_config.json", config),
                            ("learning_report.json", report), ("validation_report.json", replay.to_dict()),
                            ("provenance.json", provenance)):
            write_json(output / name, value)
        return LearnResult(output / "profile.json", output / "learning_report.json", output / "provenance.json", input_hashes)

    @staticmethod
    def judge(event: Mapping, profile: Profile | Mapping):
        return decide(event, profile)

    @staticmethod
    def explain(profile: Profile | Mapping, rule_id: str) -> RuleExplanation:
        current = checked("Profile", profile)
        for rule in current["rules"]:
            if rule["rule_id"] == rule_id:
                target = rule["resource"]
                summary = f"候选规则允许 {rule['subject_id']} 对 {target['logical_root']}/{target['relative_path']} 执行 {', '.join(rule['actions'])}。"
                return RuleExplanation(rule_id, summary, rule["sources"],
                                       ["来源表示正常观测与已声明约束，不证明现场业务授权。", "候选规则待人工审核及真实 Linux 验证。"])
        raise ContractError("DATA_INVALID", "rule ID not found in profile", rule_id)

    @staticmethod
    def validate_replay(profile: Profile | Mapping, dataset_dir: Path, split: str) -> ValidationReport:
        profile = Profile(checked("Profile", profile))
        if split not in ("train", "validation"):
            raise ContractError("DATA_INVALID", "this entry replays normal train/validation only", split)
        data = LearningDataset(dataset_dir)
        for key in ("subject_catalog_ref", "resource_catalog_ref", "constraints_ref"):
            previous = profile.backend_requirements.get(key)
            if previous is None or any(previous.get(k) != data.view[key][k] for k in ("id", "version", "sha256")):
                raise ContractError("POLICY_CONFLICT", "profile and replay specification baselines differ", key)
        rows = [row for row in data.rows(split) if row["service_id"] == profile.service_id]
        return _replay(profile, rows, split)

    @staticmethod
    def compile(profile, capabilities, bindings):
        raise ContractError("CAPABILITY_UNSUPPORTED", "Linux ABI/binding compilation belongs to the later A/B integration stage", "Policy.compile")
