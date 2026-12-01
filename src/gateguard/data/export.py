"""Package measured driver results and independent kernel evidence as schema 3.1.

Driver events describe completed os.read/os.write calls. Kernel audit remains
separate: an LSM allow is never rewritten into a successful syscall.
"""
import copy
import json
from pathlib import Path
import platform
import shutil

from ..contracts import checked, Dataset
from ..contracts.dataset import business_permission, check_basis
from ..contracts.io import digest, write_json, write_jsonl
from ..gateway import utc_now
from .normalize import normalize_run, write_normalized


def reference(root, name, identity=None):
    return {"id": identity or name, "version": "1", "path": name,
            "sha256": digest((Path(root) / name).read_bytes())}


def checksums(root):
    root = Path(root)
    (root / "checksums.sha256").write_text("".join(
        f"{digest(p.read_bytes())}  {p.relative_to(root).as_posix()}\n"
        for p in sorted(root.rglob("*")) if p.is_file() and p.name != "checksums.sha256"
    ) + "".join(
        f"{digest(p.read_bytes())}  {p.relative_to(root).as_posix()}\n"
        for p in sorted(root.rglob("checksums.sha256")) if p != root / "checksums.sha256"
    ), encoding="utf-8")


def file_truth(lab, run_id, stage):
    from ..linuxlab import FILES
    import os, stat
    files = []
    for rid, name in FILES.items():
        p = lab.live / rid / name; s = p.stat()
        files.append({"resource_id": rid, "relative_path": name, "exists": True, "type": "file",
            "size_bytes": s.st_size, "content_sha256": digest(p.read_bytes()), "symlink_target": None,
            "metadata_checks": [{"name": k, "status": "passed", "actual_value": v}
                for k, v in (("mode", stat.S_IMODE(s.st_mode)), ("uid", s.st_uid), ("gid", s.st_gid))],
            "business_sequence": None})
    return checked("FileTruth", {"schema_version": "3.1", "run_id": run_id, "stage": stage,
        "files": files, "unchecked_items": ["ACL and xattrs not measured"]})


def measured_event(lab, run_id, operation_id, result, audit):
    trace = result.get("trace")
    if not trace or trace["pid"] != lab.process.p.pid or trace["uid"] != lab.uid:
        raise ValueError("missing trusted worker syscall evidence")
    action, path = trace["operation"], trace["path"]
    # Exact operation ID + PID + path + action must connect the two sources.
    matches = [a for a in audit if a["pid"] == trace["pid"] and a["path"] == path
        and a["action"] == (action == "write") and a["cgroup_id"] == lab.cid
        and a.get("operation_id") == operation_id and a["ts_ns"] >= trace["monotonic_ns"]]
    if not matches:
        raise ValueError("driver result has no matching kernel identity/path/action")
    from ..linuxlab import FILES
    rid = next((r for r, f in FILES.items() if str(lab.live / r / f) == path), None)
    if not rid:
        raise ValueError("driver file is outside the registered catalog")
    return checked("Event", {"schema_version": "3.1", "event_id": operation_id + ":syscall",
        "run_id": run_id, "service_id": "collector", "instance_id": lab.instance,
        "operation_id": operation_id, "ts": trace["ts"], "monotonic_ns": trace["monotonic_ns"],
        "clock_id": "CLOCK_MONOTONIC", "pid": trace["pid"], "tgid": trace["pid"], "starttime": None,
        "cgroup_id": lab.cid, "comm": lab.process.ready.get("comm"), "exe": lab.process.ready.get("exe"), "syscall": action,
        "path": path, "target_path": None, "flags": None, "operation": action,
        "result": result["result"], "errno": result["errno"], "source": "trusted_driver_syscall_result",
        "resource_id": rid, "target_resource_id": None, "policy_version": lab.bundle["policy_version"], "evidence_kind": "real"})


class DatasetBuilder:
    def __init__(self, lab, name="dataset"):
        self.lab = lab; self.root = lab.root / name
        self.root.mkdir(exist_ok=False)
        self.refs = copy.deepcopy(lab.refs)
        for folder in ("specs", "basis"):
            shutil.copytree(lab.run / folder, self.root / folder)
        self.business = json.loads((self.root / self.refs["business_spec"]["path"]).read_text(encoding="utf-8"))
        self.run_refs, self.normalized_refs = [], []
        self.splits = {"train": [], "validation": [], "test": [], "development": []}

    def add(self, run_id, split, samples, initial, final, *, family, comparison=None):
        lab = self.lab
        run = self.root / "runs" / run_id; run.mkdir(parents=True, exist_ok=False)
        for folder in ("specs", "basis"):
            shutil.copytree(self.root / folder, run / folder)
        events, outcomes, operations, kernel, decisions = [], [], [], [], []
        from ..contracts.access import matches
        for operation_id, result, audit in samples:
            event = measured_event(lab, run_id, operation_id, result, audit)
            events.append(event); kernel.extend(audit)
            rid = event["resource_id"]; relative = Path(event["path"]).name
            expected = business_permission(self.business, "collector", rid, relative, event["operation"])
            candidates = [a for a in self.business["authorizations"] if a["subject_id"] == "collector"
                and a["resource_id"] == rid and event["operation"] in a["actions"]
                and a["expected_permission"] == expected and matches(a, relative)]
            basis = {"spec_id": self.business["spec_id"], "version": self.business["version"],
                "authorization_id": candidates[0]["authorization_id"] if candidates else None}
            check_basis(basis, expected, self.business, "collector", rid, relative, event["operation"])
            operations.append({"operation_id": operation_id, "actor_service_id": "collector",
                "operation": event["operation"], "resource_id": rid, "relative_path": relative,
                "target_resource_id": None, "target_relative_path": None, "parameters": {},
                "expected_permission": expected, "basis_ref": basis})
            outcomes.append({"schema_version": "3.1", "run_id": run_id, "operation_id": operation_id,
                "service_id": "collector", "instance_id": lab.instance, "ts": event["ts"], "result": result["result"],
                "errno": result["errno"], "return_value": result["trace"]["return_value"], "evidence_refs": []})
            deny = any(a["denied"] for a in audit); enforcing = all(a["enforced"] for a in audit)
            decisions.append({"schema_version": "3.1", "decision_id": operation_id + ":kernel",
                "event_id": event["event_id"], "operation_id": operation_id, "run_id": run_id,
                "backend": "bpf_lsm", "requested_action": event["operation"],
                "verdict": "deny" if deny and enforcing else "would_deny" if deny else "allow",
                "enforced": enforcing, "reason": "independent kernel audit correlated by operation/PID/path/action",
                "rule_id": None, "policy_version": lab.bundle["policy_version"]})
        label = "normal" if all(op["expected_permission"] == "allow" for op in operations) else "violation"
        manifest = {"schema_version": "3.1", "scenario_id": run_id + ":scenario", "family_id": family,
            "service_id": "collector", "label": label, "seed": len(self.run_refs), "sandbox_id": lab.run_id,
            "spec_refs": self.refs, "operations": operations, "preconditions": [], "expected_outcomes": [], "recovery_trigger": None}
        write_json(run / "manifest.json", checked("ScenarioManifest", manifest))
        write_jsonl(run / "events.jsonl", events); write_jsonl(run / "outcomes.jsonl", outcomes)
        write_jsonl(run / "decisions.jsonl", decisions); write_jsonl(run / "kernel-audit.jsonl", kernel)
        write_json(run / "initial_files.json", initial); write_json(run / "final_files.json", final)
        write_json(run / "capabilities.json", lab.caps); write_json(run / "bindings.json", lab.bindings)
        # Unique input identity records the independently generated probe inputs.
        write_json(run / "input.json", {"input_id": run_id, "kind": "synthetic_electrical_input",
            "operation_ids": [s[0] for s in samples], "note": "File operations and syscall results are real."})
        archive = run / "source.zip"
        shutil.make_archive(str(archive.with_suffix("")), "zip", lab.run / "source")
        meta = {"schema_version": "3.1", "run_id": run_id, "scenario_id": manifest["scenario_id"],
            "family_id": family, "comparison_id": comparison, "collector_role": "D" if label == "normal" else "E",
            "seed": manifest["seed"], "code_commit": None, "dirty": True, "source_archive_ref": reference(run, "source.zip"),
            "os_info": {"distribution": lab.caps["host"]["distribution"], "version": lab.caps["host"]["distribution_version"], "architecture": platform.machine()},
            "kernel_version": platform.release(), "tool_versions": lab.caps["host"]["tool_versions"], "target": lab.target,
            "clock_id": "CLOCK_MONOTONIC", "mode": lab.guard.status()["mode"],
            "capabilities_ref": reference(run, "capabilities.json", lab.caps["capability_id"]),
            "bindings_ref": reference(run, "bindings.json", lab.bindings["binding_id"]), "spec_refs": self.refs,
            "input_refs": [reference(run, "input.json", run_id)],
            "collection_summary": {"event_count": len(events), "lost_count": lab.lost, "uncorrelated_count": 0},
            "notes": "Driver os.read/os.write returns are the raw result source; independent kernel audit is retained. One controlled service, synthetic electrical inputs."}
        write_json(run / "metadata.json", checked("Metadata", meta))
        normalized, report = normalize_run(run, split=split)
        if report.errors:
            raise ValueError("F normalization failed: " + str(report.errors[:2]))
        for row in normalized:
            checked("NormalizedEvent", row)
        write_normalized(self.root, run_id, normalized)
        checksums(run)
        self.splits[split].append(run_id)
        self.normalized_refs.append(reference(self.root, f"normalized/{run_id}/events.jsonl", run_id))
        self.run_refs.append({"run_id": run_id, "label": label, "service_id": "collector", "family_id": family,
            "comparison_id": comparison, "path": f"runs/{run_id}", "sha256": digest((run / "checksums.sha256").read_bytes())})

    def finish(self):
        root = self.root; dataset_id = self.lab.run_id + ":dataset"
        write_json(root / "splits.json", {"schema_version": "3.1", "dataset_id": dataset_id, "seed": 0,
            **self.splits, "grouping": {"unit": "independent process lifecycle/family/input", "note": "Small integration dataset, not a generalization benchmark"}, "frozen_at": utc_now()})
        split_ref = reference(root, "splits.json", dataset_id)
        quality = {"schema_version": "3.1", "dataset_id": dataset_id,
            "checks": [{"check_id": "structure-and-provenance", "status": "not_checked", "details": {}}],
            "run_admission": [], "coverage": {}, "excluded_counts": {}, "unchecked_items": ["No statistical security-effectiveness claim"]}
        write_json(root / "quality_report.json", quality)
        index = {"schema_version": "3.1", "dataset_id": dataset_id, "version": "1", "run_refs": self.run_refs,
            "spec_refs": self.refs, "input_refs": [], "quality_report_ref": reference(root, "quality_report.json"),
            "split_ref": split_ref, "transform_version": "F-normalize-0.2.0"}
        learning = {"schema_version": "3.1", "view_kind": "learning", "dataset_id": dataset_id,
            "train_runs": self.splits["train"], "validation_runs": self.splits["validation"],
            "normalized_refs": [r for r in self.normalized_refs if r["id"] in self.splits["train"] + self.splits["validation"]],
            "subject_catalog_ref": self.refs["subject_catalog"], "resource_catalog_ref": self.refs["resource_catalog"],
            "constraints_ref": self.refs["learning_constraints"], "split_ref": split_ref}
        write_json(root / "learning-view.json", learning)
        write_json(root / "evaluation-view.json", {"schema_version": "3.1", "view_kind": "evaluation", "dataset_id": dataset_id,
            "inventory_ref": self.refs["evaluation_inventory"], "business_spec_ref": self.refs["business_spec"],
            "test_runs": self.splits["test"], "development_runs": self.splits["development"], "split_ref": split_ref})
        write_json(root / "dataset.json", index); checksums(root)
        validation = Dataset.validate(root)
        if not validation.passed:
            raise ValueError("Dataset validation failed: " + str(validation.errors))
        quality["checks"][0].update(status="passed", details=validation.to_dict())
        write_json(root / "quality_report.json", quality); index["quality_report_ref"] = reference(root, "quality_report.json")
        write_json(root / "dataset.json", index); checksums(root)
        if not Dataset.validate(root).passed:
            raise ValueError("Final dataset validation failed")
        config = {"method": "exact", "seed": 0, "train_split": "train", "validation_split": "validation",
            "service_id": "collector", "allowed_resources": ["config", "telemetry", "logs", "reports"],
            "backend_target": "offline", "allow_fixture": False, "learning_view_ref": reference(root, "learning-view.json", dataset_id),
            **{k: learning[k] for k in ("subject_catalog_ref", "resource_catalog_ref", "constraints_ref")}}
        return config, validation
