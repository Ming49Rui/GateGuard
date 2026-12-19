"""Exact-file rule generation, explanation and replay for B stages 1--3."""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from gateguard.contracts import ContractError, LearnConfig, Profile, PolicyBundle, checked
from gateguard.contracts.access import constraint_permission
from gateguard.contracts.dataset import LearningDataset
from gateguard.contracts.io import digest, json_bytes, write_json
from gateguard.contracts.install import fnv1a32, joined_path, seal_bundle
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
    def learn_trial(options: list[dict], basis: dict) -> list[dict]:
        """Learn exact role/stage/file/action from one verified kernel trial.

        The runner admits only successful worker events mapped to the active
        role, inode and action. Counts are not independent runs. Required
        permissions missing from the trace still need human confirmation.
        """
        counts = basis["counts"]
        if (basis.get("source")!="trial" or not isinstance(counts,dict)
                or len(options)!=len(counts) or set(counts)!={r["rule_id"] for r in options}
                or not all(type(n) is int and 0 <= n <= 1000000 for n in counts.values())):
            raise ValueError("试跑访问记录与标准范围不匹配")
        seen = set()
        results = []
        for index, rule in enumerate(options,1):
            key = tuple(rule[k] for k in ("subject","stage","resource_id","relative_path","action"))
            if key in seen or rule["action"] not in ("read","write"):
                raise ValueError("重复或不支持的操作")
            seen.add(key)
            count = counts[rule["rule_id"]]
            needed = rule["required"]
            evidence = f"本次试跑观察到 {count} 个正常访问事件" if count else "本次未观察到正常访问"
            tip = ("缺少必要权限证据，需核实" if needed and not count else "保留必要权限"
                   if needed else "仅一次实验有依据，需人工确认" if count else "不建议授予")
            results.append(dict(id=index,rule_id=rule["rule_id"],risk="low" if needed and count else "medium",
                                decision="grant" if needed or count else "omit",reason=evidence,suggestion=tip))
        return results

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
                        "operation": i["row"]["operation"],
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
        """Compile approved exact rules to B-install-1, without installing anything.

        References hash the supplied records serialized with contracts.io.json_bytes.
        The caller writes these unchanged as profile.json/capabilities.json/bindings.json
        beside bundle.json. Runtime identity/evidence checks remain A's responsibility.
        """
        profile = checked("Profile", profile)
        cap = checked("Capabilities", capabilities)
        binding = checked("Bindings", bindings)

        def fail(message, code="PRECONDITION_FAILED"):
            raise ContractError(code, message, "Policy.compile")

        requirements = profile["backend_requirements"]
        if requirements.get("fixture_only") is not False:
            fail("profile must explicitly declare fixture_only=false")
        if cap["evidence_kind"] != "real" or binding["evidence_kind"] != "real":
            fail("fixture capability/binding cannot produce an installable bundle")
        if profile["status"] not in ("approved", "installed") or profile["approval"]["status"] != "approved":
            fail("profile approval is required before compilation")
        if any(r["review_status"] != "approved" for r in profile["rules"]):
            fail("every rule must be approved")
        if requirements.get("backend", "offline") not in ("offline", "bpf_lsm"):
            fail("unsupported backend requirement", "CAPABILITY_UNSUPPORTED")
        if requirements.get("map_abi_version", 1) != cap["map_abi_version"]:
            fail("profile and capability ABI differ", "CAPABILITY_UNSUPPORTED")
        if cap["host"]["architecture"] != "x86_64":
            fail("ABI requires x86_64", "CAPABILITY_UNSUPPORTED")
        if cap["host"]["boot_id"] != binding["host_boot_id"]:
            fail("capability and binding refer to different boots", "POLICY_CONFLICT")
        for group in ("actions", "checks"):
            for name, probe in cap[group].items():
                if probe["status"] != "supported":
                    fail(f"required capability {group}.{name} is {probe['status']}", "CAPABILITY_UNSUPPORTED")

        subject = binding["subjects"][0]
        target = binding["target"]
        if profile["service_id"] != target["service_id"]:
            fail("profile service differs from trusted binding", "POLICY_CONFLICT")
        if profile["scope"]["subjects"] != [subject["subject_id"]]:
            fail("profile scope must match the single bound subject", "POLICY_CONFLICT")
        if set(profile["scope"]["actions"]) != set(SUPPORTED_ACTIONS):
            fail("pair-only scope requires both read and write", "CAPABILITY_UNSUPPORTED")
        for key in ("subject_catalog_ref", "resource_catalog_ref"):
            previous = requirements.get(key)
            if previous is None:
                fail(f"profile is missing the reviewed {key}")
            previous = checked("Ref", previous)
            if any(previous[k] != binding[key][k] for k in ("id", "version", "sha256")):
                fail(f"binding differs from reviewed {key}", "POLICY_CONFLICT")

        resources = {r["resource_id"]: r for r in binding["resources"]}
        resource_ids = profile["scope"]["resources"]
        if not resource_ids or not set(resource_ids) <= resources.keys():
            fail("scope contains an unregistered resource", "POLICY_CONFLICT")
        scope = [{"subject_id": subject["subject_id"], "resource_id": rid} for rid in sorted(resource_ids)]
        if len(scope) > cap["limits"]["max_scope_entries"]:
            fail("scope exceeds backend capacity")
        # A's text transport tokenizes SCOPE roots; reject unrepresentable roots.
        for registered in resources.values():
            root = registered["root_relative_path"]
            if len(root.encode("utf-8")) > 199 or any(c.isspace() for c in root):
                fail("resource root is not representable by the backend transport", "CAPABILITY_UNSUPPORTED")
            for file in registered["files"]:
                path = joined_path(root, file["relative_path"])
                absolute = binding["mount"]["live_root"].rstrip("/") + "/" + path
                if len(absolute.encode("utf-8")) > cap["limits"]["max_path_bytes"]:
                    fail("registered backend file path exceeds 239 UTF-8 bytes")

        # All scope IDs, including resources with zero allow rules, must be unambiguous.
        hashes = {}
        for rid in resources:
            h = fnv1a32(rid)
            if h in hashes and hashes[h] != rid:
                fail("resource ID hash collision", "POLICY_CONFLICT")
            hashes[h] = rid
        rules, keys, hashes = [], set(), {}
        for rule in profile["rules"]:
            resource = rule["resource"]
            if resource["match"] != "exact" or resource["recursive"] or resource["max_depth"]:
                fail("directory policies are unsupported", "CAPABILITY_UNSUPPORTED")
            rid, rel = resource["resource_id"], resource["relative_path"]
            registered = resources[rid]
            if rel not in {f["relative_path"] for f in registered["files"]}:
                fail(f"exact file is not registered: {rid}/{rel}", "POLICY_CONFLICT")
            path = joined_path(registered["root_relative_path"], rel)
            # A currently hashes the absolute path, while JSON stays resource-relative.
            absolute = binding["mount"]["live_root"].rstrip("/") + "/" + path
            if len(absolute.encode("utf-8")) > cap["limits"]["max_path_bytes"]:
                fail("absolute backend path exceeds 239 UTF-8 bytes")
            for action in rule["actions"]:
                if action not in SUPPORTED_ACTIONS:
                    fail("unsupported rule action", "CAPABILITY_UNSUPPORTED")
                encoded = {"read": 0, "write": 1}[action]
                identity = (rule["subject_id"], rid, rel, encoded)
                if identity in keys:
                    fail("duplicate file/action authorization", "POLICY_CONFLICT")
                keys.add(identity)
                key = (fnv1a32(rid), fnv1a32(absolute), encoded)
                if key in hashes and hashes[key] != identity:
                    fail("backend rule hash collision", "POLICY_CONFLICT")
                hashes[key] = identity
                rules.append({"rule_id": rule["rule_id"], "subject_id": rule["subject_id"],
                              "resource_id": rid, "relative_path": rel, "action": encoded})
        if len(rules) > cap["limits"]["max_rules"]:
            fail("expanded rules exceed backend capacity")
        rules.sort(key=lambda r: (r["subject_id"], r["resource_id"], r["relative_path"], r["action"], r["rule_id"]))

        def reference(value, identifier, version, path):
            return {"id": identifier, "version": version, "path": path, "sha256": digest(json_bytes(value))}

        return PolicyBundle(seal_bundle({
            "schema_version": "3.1", "contract_version": "B-install-1", "evidence_kind": "real",
            "profile_ref": reference(profile, profile["profile_id"], profile["version"], "profile.json"),
            "policy_version": profile["version"], "service_id": profile["service_id"],
            "instance_id": target["instance_id"], "capability_id": cap["capability_id"],
            "capabilities_ref": reference(cap, cap["capability_id"], cap["contract_version"], "capabilities.json"),
            "binding_id": binding["binding_id"], "binding_generation": binding["generation"],
            "bindings_ref": reference(binding, binding["binding_id"], str(binding["generation"]), "bindings.json"),
            "backend": "bpf_lsm", "map_abi_version": cap["map_abi_version"],
            "scope": scope, "rules": rules, "diagnostics": [],
        }))
