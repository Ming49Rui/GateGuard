"""Portable, clearly labelled offline demonstration for Windows and Linux."""

from pathlib import Path
import json
import shutil
import time
import uuid

from .contracts import Decision, Event, Metadata, Profile
from .contracts.io import digest, write_json, write_jsonl
from .gateway import Gateway, utc_now


def create_demo(output):
    root = Path(output).expanduser().resolve()
    if root.exists():
        raise FileExistsError(f"Use a new output directory: {root}")
    source = Path(__file__).resolve().parents[2] / "schemas/specs/collector-v2"
    example = source.parents[1] / "fixtures/install-v1/profile.json"
    if not source.is_dir() or not example.is_file():
        raise FileNotFoundError("Run the demo from the GateGuard source distribution (schemas/ is required).")
    root.mkdir(parents=True)
    run = root / "run"
    run.mkdir()
    live = root / "live"
    gateway = Gateway(live)
    gateway.prepare_layout()
    run_id = "demo-" + uuid.uuid4().hex[:10]
    target = {"service_id": "collector", "instance_id": run_id, "cgroup_path": "/fixture/gateguard/collector",
              "cgroup_id": None, "pid": None, "launch_info": {"launcher": "gateguard-demo", "live_root": "/fixture/gateguard/live",
                  "host_live_root": str(live), "evidence_kind": "fixture"}}
    refs = json.loads((source / "spec_refs.json").read_text(encoding="utf-8"))
    for relative in ("specs", "basis"):
        shutil.copytree(source / relative, run / relative)
    initial = _facts(live, run_id, "initial")
    readings = []
    for _ in range(12):
        readings.extend(gateway.sample_once())
    events, outcomes, decisions = [], [], []
    cases = [("config", "device.json", "read", "allow"), ("telemetry", "readings.jsonl", "write", "allow"),
             ("logs", "collector.log", "write", "allow"), ("config", "device.json", "write", "would_deny"),
             ("reports", "prebuilt_test.txt", "read", "would_deny")]
    for index, (resource, path, action, verdict) in enumerate(cases):
        event_id, operation_id = f"{run_id}:event:{index}", f"{run_id}:op:{index}"
        actual = verdict == "allow"
        event = Event({"schema_version": "3.1", "event_id": event_id, "run_id": run_id,
            "service_id": "collector", "instance_id": run_id, "operation_id": operation_id, "ts": utc_now(),
            "monotonic_ns": time.monotonic_ns(), "clock_id": "demo-fixture-clock", "pid": None, "tgid": None,
            "starttime": None, "cgroup_id": None, "comm": "demo", "exe": None, "syscall": "fixture",
            "path": f"/fixture/gateguard/live/{resource}/{path}", "target_path": None, "flags": None,
            "operation": action, "result": "success" if actual else "unknown", "errno": 0 if actual else None,
            "source": "offline-demo", "resource_id": resource, "target_resource_id": None,
            "policy_version": "demo-offline", "evidence_kind": "fixture"}).to_dict()
        events.append(event)
        outcomes.append({"schema_version": "3.1", "run_id": run_id, "operation_id": operation_id,
            "service_id": "collector", "instance_id": run_id, "ts": event["ts"], "result": event["result"],
            "errno": event["errno"], "return_value": None, "evidence_refs": []})
        decisions.append(Decision({"schema_version": "3.1", "decision_id": f"{run_id}:decision:{index}",
            "event_id": event_id, "operation_id": operation_id, "run_id": run_id, "backend": "offline",
            "requested_action": action, "verdict": verdict, "enforced": False,
            "reason": "离线演示：职责允许" if actual else "离线演示：职责外请求预计拒绝，未提交给内核执行",
            "rule_id": None, "policy_version": "demo-offline"}).to_dict())
    archive = run / "source/demo.py"
    archive.parent.mkdir()
    archive.write_bytes(Path(__file__).read_bytes())
    metadata = Metadata({"schema_version": "3.1", "run_id": run_id, "scenario_id": "offline-overview", "family_id": "offline-demo",
        "comparison_id": None, "collector_role": "D", "seed": 0, "code_commit": None, "dirty": True,
        "source_archive_ref": {"id": "demo-source", "version": "1", "path": "source/demo.py", "sha256": digest(archive.read_bytes())},
        "os_info": {"distribution": "offline-demo", "version": "1", "architecture": "portable"}, "kernel_version": None,
        "tool_versions": {}, "target": target, "clock_id": "demo-fixture-clock", "mode": "learning",
        "capabilities_ref": None, "bindings_ref": None, "spec_refs": refs, "input_refs": [],
        "collection_summary": {"event_count": len(events), "lost_count": 0, "uncorrelated_count": 0},
        "notes": "Portable UI demonstration; virtual access events, offline decisions, no kernel enforcement or recovery."})
    write_json(run / "metadata.json", metadata.to_dict())
    write_json(run / "manifest.json", {"schema_version": "3.1", "scenario_id": "offline-overview", "label": "normal",
        "note": "UI demonstration artifact, not a ScenarioManifest or a learning dataset."})
    profile = Profile(json.loads(example.read_text(encoding="utf-8")))
    write_json(root / "profile.json", profile.to_dict())
    write_json(run / "initial_files.json", initial)
    write_json(run / "final_files.json", _facts(live, run_id, "final"))
    write_json(run / "telemetry-preview.json", readings)
    write_json(run / "gateway-health.json", gateway.health().as_dict())
    write_jsonl(run / "events.jsonl", events)
    write_jsonl(run / "outcomes.jsonl", outcomes)
    write_jsonl(run / "decisions.jsonl", decisions)
    (run / "checksums.sha256").write_bytes("".join(f"{digest(p.read_bytes())}  {p.relative_to(run).as_posix()}\n"
        for p in sorted(run.rglob("*")) if p.is_file()).encode())
    return {"run_dir": str(run), "profile": str(root / "profile.json"), "fixture": True}


def _facts(live, run_id, stage):
    return {"schema_version": "3.1", "run_id": run_id, "stage": stage, "unchecked_items": ["Offline demo; Linux metadata not inspected"],
        "files": [{"resource_id": p.parent.name, "relative_path": p.name, "exists": True, "type": "file",
                   "size_bytes": p.stat().st_size, "content_sha256": digest(p.read_bytes()), "symlink_target": None,
                   "metadata_checks": [], "business_sequence": None} for p in sorted(live.glob("*/*")) if p.is_file()]}
