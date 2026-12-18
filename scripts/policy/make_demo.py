"""B's single-collector fixture builder. No devices, syscalls or guard results.

Run with PYTHONPATH=src and Python 3.12. This creates a NEW directory only.
All host observations are marked fixture; approval remains pending.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from gateguard.contracts.io import digest, write_json, write_jsonl

STAMP = "2026-12-01T00:00:00Z"
LIVE = "/srv/gateguard-fixture/live"
BASIS = [{"basis_id": "team-collector", "kind": "team_simulation", "source": "basis/collector-duty.md",
          "statement": "采集可读配置、读写已有采集文件、写本服务日志；配置不可修改。待 C 核对。",
          "review_status": "pending"}]


def file_ref(root: Path, path: str, identity: str, version: str = "1") -> dict:
    return {"id": identity, "version": version, "path": path, "sha256": digest((root / path).read_bytes())}


def checksums(root: Path) -> None:
    entries = [f"{digest(p.read_bytes())}  {p.relative_to(root).as_posix()}\n"
               for p in sorted(root.rglob("*")) if p.is_file() and p != root / "checksums.sha256"]
    (root / "checksums.sha256").write_bytes("".join(entries).encode("utf-8"))


def _boundary(identity: str, resource: str, allowed: list[str], forbidden: list[str]) -> dict:
    return {"boundary_id": identity, "subject_id": "collector", "resource_id": resource,
            "relative_path": ".", "match": "directory", "recursive": False, "max_depth": 1,
            "allowed_actions": allowed, "forbidden_actions": forbidden, "basis_refs": ["team-collector"]}


def create_demo(root: Path, *, validation_extra: bool = False) -> tuple[Path, dict]:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    basis_doc = root / "basis/collector-duty.md"
    basis_doc.parent.mkdir()
    basis_doc.write_bytes((Path(__file__).resolve().parents[2] / "docs/03_技术实现/B-permissions.md").read_bytes())
    base = {"schema_version": "3.1", "version": "1", "basis_refs": BASIS}
    subjects = {**base, "catalog_id": "subjects-collector", "subjects": [{"subject_id": "collector",
        "service_id": "collector", "role": "collector", "description": "单个模拟采集服务", "basis_refs": ["team-collector"]}]}
    resources = {**base, "catalog_id": "resources-collector", "resources": [
        {"resource_id": k, "logical_root": k, "root_relative_path": k, "resource_type": "directory",
         "managed_by": ["collector"] if k in ("telemetry", "logs") else [],
         "description": f"预建的 {k} 文件区域（fixture）", "basis_refs": ["team-collector"]}
        for k in ("config", "telemetry", "logs", "reports")]}
    scope = [{"subject_id": "collector", "resource_id": k} for k in ("config", "telemetry", "logs", "reports")]
    authorizations = []
    for k, rel, actions in (("config", "device.json", ["read"]), ("telemetry", "readings.jsonl", ["read", "write"]),
                            ("logs", "collector.log", ["write"])):
        authorizations.append({"authorization_id": "duty-" + k, "subject_id": "collector", "resource_id": k,
            "relative_path": rel, "match": "exact", "recursive": False, "max_depth": 0,
            "actions": actions, "expected_permission": "allow", "basis_refs": ["team-collector"]})
    business = {**base, "spec_id": "collector-duty", "scope": scope, "default_permission": "deny",
                "approval": {"reviewer": None, "reviewed_at": None, "status": "pending"}, "authorizations": authorizations}
    # Normal validation can use another pre-created data file, while the learner
    # still has to observe each exact file it proposes to authorize.
    telemetry_auth = next(a for a in authorizations if a["resource_id"] == "telemetry")
    telemetry_auth.update(relative_path=".", match="directory", recursive=False, max_depth=1)
    specs = {}
    for key, value in (("subject_catalog", subjects), ("resource_catalog", resources), ("business_spec", business)):
        path = f"specs/{key}.json"
        write_json(root / path, value)
        specs[key] = file_ref(root, path, value.get("catalog_id", value.get("spec_id")))
    constraints = {**base, "constraints_id": "collector-boundaries", "derived_from": specs["business_spec"],
                   "projection_version": "1", "scope": scope, "boundaries": [
                       _boundary("config-read", "config", ["read"], ["write", "create", "remove", "rename", "truncate", "mmap_write"]),
                       _boundary("telemetry-rw", "telemetry", ["read", "write"], ["create", "remove", "rename"]),
                       _boundary("own-log", "logs", ["write"], ["create", "remove", "rename"]),
                       _boundary("reports-denied", "reports", [], ["read", "write"])]}
    for boundary in constraints["boundaries"]:
        if boundary["resource_id"] in ("config", "logs"):
            boundary.update(relative_path="device.json" if boundary["resource_id"] == "config" else "collector.log",
                            match="exact", recursive=False, max_depth=0)
    write_json(root / "specs/learning_constraints.json", constraints)
    specs["learning_constraints"] = file_ref(root, "specs/learning_constraints.json", constraints["constraints_id"])
    inventory = {**base, "inventory_id": "collector-checks", "business_spec_ref": specs["business_spec"], "frozen_at": None,
                 "cases": [{"case_id": "write-config", "subject_id": "collector", "resource_id": "config", "relative_path": "device.json",
                            "operation": "write", "target_resource_id": None, "target_relative_path": None,
                            "expected_permission": "deny", "basis_ref": {"spec_id": "collector-duty", "version": "1", "authorization_id": None},
                            "preconditions": ["fixture only; real control run has not been performed"]}]}
    write_json(root / "specs/evaluation_inventory.json", inventory)
    specs["evaluation_inventory"] = file_ref(root, "specs/evaluation_inventory.json", inventory["inventory_id"])
    run_refs, normalized_refs = [], []
    split_ids = {"train": ["normal-start"], "validation": ["normal-restart"], "test": ["try-config-write"], "development": []}
    for split, ids in split_ids.items():
        for rid in ids:
            prefix = f"runs/{rid}"
            run_dir = root / prefix
            run_dir.mkdir(parents=True)
            (run_dir / "basis").mkdir()
            (run_dir / "basis/collector-duty.md").write_bytes(basis_doc.read_bytes())
            for reference in specs.values():
                dest = run_dir / reference["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((root / reference["path"]).read_bytes())
            inp = {"schema_version": "3.1", "input_id": "input-" + rid,
                   "source_type": "synthetic", "record_id": rid + "-0001", "source_time": STAMP,
                   "device_id": "fixture-meter", "voltage_v": 220.0, "current_a": 1.0,
                   "active_power_kw": 0.2, "quality": "valid"}
            write_json(run_dir / "input.json", inp)
            input_ref = file_ref(run_dir, "input.json", inp["input_id"])
            operations = [("config", "device.json", "read", "success"), ("telemetry", "readings.jsonl", "write", "success"),
                          ("logs", "collector.log", "write", "success")]
            if split == "train":
                operations.append(("telemetry", "readings.jsonl", "read", "unknown"))
            if split == "validation" and validation_extra:
                operations.append(("telemetry", "future.jsonl", "write", "success"))
            if split == "test":
                operations = [("config", "device.json", "write", "unknown")]
            raw, norm, actions, outcomes = [], [], [], []
            for i, (resource, rel, action, result) in enumerate(operations, 1):
                oid, eid = f"op-{i}", f"{rid}:fixture:{i}"
                err = 0 if result == "success" else None
                event = {"schema_version": "3.1", "event_id": eid, "run_id": rid, "service_id": "collector", "instance_id": "instance-" + rid,
                         "operation_id": oid, "ts": STAMP, "monotonic_ns": i * 1000, "clock_id": "fixture-clock",
                         "pid": 123, "tgid": 123, "starttime": 1, "cgroup_id": 9001, "comm": "collector", "exe": "/fixture/collector",
                         "syscall": action, "path": f"{LIVE}/{resource}/{rel}", "target_path": None, "flags": None,
                         "operation": action, "result": result, "errno": err, "source": "B-test-fixture", "resource_id": resource,
                         "target_resource_id": None, "policy_version": None, "evidence_kind": "fixture"}
                raw.append(event)
                norm.append({"schema_version": "3.1", "normalized_id": rid + f":norm:{i}", "run_id": rid, "source_event_refs": [],
                             "subject_id": "collector", "service_id": "collector", "instance_id": event["instance_id"],
                             "resource_id": resource, "relative_path": rel, "target_resource_id": None, "target_relative_path": None,
                             "operation": action, "result": result, "errno": err, "ts": STAMP, "monotonic_ns": i * 1000,
                             "clock_id": event["clock_id"], "evidence_kind": "fixture", "syscall": action, "operation_id": oid, "phase": None,
                             "normalization_status": "usable" if result == "success" else "unresolved", "issues": [], "source_spec_refs": {
                                 k: specs[k] for k in ("subject_catalog", "resource_catalog", "learning_constraints")},
                             "transform_version": "B-fixture-1", "learning_eligible": split == "train" and result == "success",
                             "exclusion_reasons": [] if result == "success" else ["RESULT_UNKNOWN"]})
                expected = "deny" if split == "test" else "allow"
                actions.append({"operation_id": oid, "actor_service_id": "collector", "operation": action,
                                "resource_id": resource, "relative_path": rel, "target_resource_id": None, "target_relative_path": None,
                                "parameters": {}, "expected_permission": expected,
                                "basis_ref": {"spec_id": "collector-duty", "version": "1", "authorization_id": None if expected == "deny" else "duty-" + resource}})
                outcomes.append({"schema_version": "3.1", "run_id": rid, "operation_id": oid, "service_id": "collector",
                                 "instance_id": event["instance_id"], "ts": STAMP, "result": result, "errno": err,
                                 "return_value": None, "evidence_refs": []})
            write_jsonl(run_dir / "events.jsonl", raw)
            raw_hash = digest((run_dir / "events.jsonl").read_bytes())
            for i, (row, event) in enumerate(zip(norm, raw), 1):
                row["source_event_refs"] = [{"run_id": rid, "event_id": event["event_id"], "path": "events.jsonl", "line": i, "sha256": raw_hash}]
            norm_path = f"normalized/{rid}/events.jsonl"
            (root / norm_path).parent.mkdir(parents=True)
            write_jsonl(root / norm_path, norm)
            normalized_refs.append(file_ref(root, norm_path, rid))
            write_jsonl(run_dir / "outcomes.jsonl", outcomes)
            (run_dir / "decisions.jsonl").write_bytes(b"")
            manifest = {"schema_version": "3.1", "scenario_id": "scenario-" + rid, "family_id": "family-" + rid,
                        "service_id": "collector", "label": "violation" if split == "test" else "normal", "seed": 7,
                        "sandbox_id": "B-fixture", "spec_refs": specs, "operations": actions, "preconditions": [],
                        "expected_outcomes": [], "recovery_trigger": None}
            write_json(run_dir / "manifest.json", manifest)
            source_path = run_dir / "source/fixture_builder.py"
            source_path.parent.mkdir()
            source_path.write_bytes(Path(__file__).read_bytes())
            meta = {"schema_version": "3.1", "run_id": rid, "scenario_id": manifest["scenario_id"], "family_id": manifest["family_id"],
                    "comparison_id": None, "collector_role": "E" if split == "test" else "D", "seed": 7, "code_commit": None,
                    "dirty": True, "source_archive_ref": file_ref(run_dir, "source/fixture_builder.py", "fixture-builder"),
                    "os_info": {"distribution": "fixture", "version": "fixture", "architecture": "fixture"},
                    "kernel_version": None, "tool_versions": {}, "target": {"service_id": "collector", "instance_id": "instance-" + rid,
                        "cgroup_path": "/sys/fs/cgroup/gateguard-fixture", "cgroup_id": 9001, "pid": None,
                        "launch_info": {"launcher": "B-fixture-builder", "live_root": LIVE, "evidence_kind": "fixture"}},
                    "clock_id": "fixture-clock", "mode": "learning", "capabilities_ref": None, "bindings_ref": None,
                    "spec_refs": specs, "input_refs": [input_ref], "collection_summary": {"event_count": len(raw), "lost_count": 0, "uncorrelated_count": 0},
                    "notes": "TEST FIXTURE ONLY. No service, kernel guard, device or real syscall was executed."}
            write_json(run_dir / "metadata.json", meta)
            for stage in ("initial", "final"):
                write_json(run_dir / f"{stage}_files.json", {"schema_version": "3.1", "run_id": rid, "stage": stage,
                    "files": [], "unchecked_items": ["fixture: no real filesystem state inspected"]})
            checksums(run_dir)
            run_refs.append({"run_id": rid, "label": manifest["label"], "service_id": "collector", "family_id": manifest["family_id"],
                             "comparison_id": None, "path": prefix, "sha256": digest((run_dir / "checksums.sha256").read_bytes())})
    split_payload = {"schema_version": "3.1", "dataset_id": "B-collector-fixture", "seed": 7, **split_ids,
                     "grouping": {"edges": ["family_id", "comparison_id", "input.id", "input.sha256"]}, "frozen_at": None}
    write_json(root / "splits.json", split_payload)
    split_ref = file_ref(root, "splits.json", "B-collector-fixture")
    quality = {"schema_version": "3.1", "dataset_id": "B-collector-fixture", "checks": [], "run_admission": [],
               "coverage": {}, "excluded_counts": {}, "unchecked_items": ["fixture only; human permission review and Linux tests not done"]}
    write_json(root / "quality_report.json", quality)
    index = {"schema_version": "3.1", "dataset_id": "B-collector-fixture", "version": "1", "run_refs": run_refs,
             "spec_refs": specs, "input_refs": [], "quality_report_ref": file_ref(root, "quality_report.json", "quality"),
             "split_ref": split_ref, "transform_version": "B-fixture-1"}
    write_json(root / "dataset.json", index)
    learning = {"schema_version": "3.1", "view_kind": "learning", "dataset_id": index["dataset_id"],
                "train_runs": split_ids["train"], "validation_runs": split_ids["validation"],
                "normalized_refs": [r for r in normalized_refs if r["id"] in split_ids["train"] + split_ids["validation"]],
                "subject_catalog_ref": specs["subject_catalog"], "resource_catalog_ref": specs["resource_catalog"],
                "constraints_ref": specs["learning_constraints"], "split_ref": split_ref}
    write_json(root / "learning-view.json", learning)
    write_json(root / "evaluation-view.json", {"schema_version": "3.1", "view_kind": "evaluation", "dataset_id": index["dataset_id"],
        "inventory_ref": specs["evaluation_inventory"], "business_spec_ref": specs["business_spec"],
        "test_runs": split_ids["test"], "development_runs": [], "split_ref": split_ref})
    checksums(root)
    config = {"method": "exact", "seed": 7, "train_split": "train", "validation_split": "validation", "service_id": "collector",
              "allowed_resources": ["config", "telemetry", "logs", "reports"], "backend_target": "offline", "allow_fixture": True,
              "learning_view_ref": file_ref(root, "learning-view.json", index["dataset_id"]),
              **{k: learning[k] for k in ("subject_catalog_ref", "resource_catalog_ref", "constraints_ref")}}
    return root, config


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    directory, config = create_demo(args.out)
    write_json(directory.parent / (directory.name + "-learn-config.json"), config)
    print(directory)
