"""B-recovery-1 validation. No process control, mounts or recovery execution."""

from datetime import datetime

from .schema import ContractError

STEPS = ("detected", "isolating", "isolated", "evidence_saved", "stopping", "stopped",
         "recovering", "verifying", "restored")
TRANSITIONS = {state: {STEPS[i + 1], "failed", "rescue_required"} for i, state in enumerate(STEPS[:-1])}
TRANSITIONS.update(restored=set(), failed={"rescue_required"}, rescue_required=set())


def _fail(message, location="recovery", code="DATA_INVALID"):
    raise ContractError(code, message, location)


def _time(value):
    return datetime.fromisoformat(value[:-1] + "+00:00")


def _elapsed_ms(start, end):
    delta = end - start
    return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000


def _verification(value):
    if value["status"] == "passed" and not value["evidence_refs"]:
        _fail("passed check requires evidence references")


def validate_recovery_semantics(name, data):
    if name == "Incident":
        state, previous_time = "detected", _time(data["created_at"])
        for step in data["history"]:
            if step["from"] != state or step["to"] not in TRANSITIONS[state]:
                _fail("incident history skips or contradicts a transition", name)
            stamp = _time(step["ts"])
            if stamp < previous_time:
                _fail("incident history timestamps run backwards", name)
            if step["to"] in ("failed", "rescue_required") and step["error"] is None:
                _fail("failed transition requires a structured error", name)
            state, previous_time = step["to"], stamp
        if state != data["state"] or _time(data["updated_at"]) < previous_time:
            _fail("incident state/time differs from history", name)
        if state in ("failed", "rescue_required") and data["error"] is None:
            _fail("failure incident requires an error", name)
        if state == "restored" and (data["error"] is not None or data["recovery_point_id"] is None):
            _fail("restored incident requires a recovery point and no error", name)
        if data["trigger_type"] == "guard_deny" and data["trigger_event_id"] is None:
            _fail("guard_deny requires its actual event ID", name)
    elif name == "Snapshot":
        if data["manifest_hash"] != data["manifest_ref"]["sha256"]:
            _fail("snapshot manifest hash differs from reference", name)
        approved = data["trust_status"] == "approved"
        if approved != (data["approval"]["status"] == "approved"):
            _fail("snapshot trust and approval disagree", name)
        if approved:
            if data["evidence_kind"] != "real" or not data["readonly"]:
                _fail("approved recovery snapshot must be real and readonly", name)
            if not data["approval"]["reviewer"] or not data["approval"]["reviewed_at"]:
                _fail("approved snapshot requires reviewer and time", name)
            if _time(data["approval"]["reviewed_at"]) < _time(data["created_at"]):
                _fail("snapshot approval precedes its creation", name)
        if data["trust_status"] == "rejected" and data["approval"]["status"] != "rejected":
            _fail("rejected snapshot requires rejected approval", name)
    elif name == "RecoveryReport":
        start, finish = _time(data["started_at"]), _time(data["finished_at"])
        if finish < start:
            _fail("report finish precedes start", name)
        timing = data["timing"]
        if timing["finish_monotonic_ns"] < timing["start_monotonic_ns"]:
            _fail("monotonic finish precedes start", name)
        healthy = timing["healthy_monotonic_ns"]
        if healthy is None:
            if data["rto_ms"] is not None:
                _fail("RTO is unknown without a verified new healthy sample", name)
        elif (not timing["start_monotonic_ns"] <= healthy <= timing["finish_monotonic_ns"]
              or data["rto_ms"] != (healthy - timing["start_monotonic_ns"]) // 1_000_000):
            _fail("RTO differs from same-clock healthy-sample timing", name)

        process, protection, health = (data[k] for k in ("process_checks", "protection_checks", "health_checks"))
        groups = [data["file_checks"], data["metadata_checks"], process["verification"],
                  protection["verification"], health["verification"]]
        for check in groups:
            _verification(check)
        if any(c["status"] == "not_checked" for c in groups) and not data["unchecked_items"]:
            _fail("unchecked verification must be listed in unchecked_items", name)
        if process["verification"]["status"] == "passed":
            if process["populated"] != 0 or process["references_released"] is not True:
                _fail("process stop requires populated=0 and released references", name)
        if protection["verification"]["status"] == "passed":
            required = ("old_binding_id", "new_binding_id", "old_generation", "new_generation", "policy_version", "install_receipt_ref")
            if any(protection[k] is None for k in required):
                _fail("rebuilt protection requires binding identities and an install receipt", name)
            if protection["new_generation"] <= protection["old_generation"]:
                _fail("recovery must invalidate the old binding generation", name)
        if health["verification"]["status"] == "passed":
            if any(health[k] is None for k in ("instance_id", "new_sample_ref", "new_sample_sequence", "observed_at")) or healthy is None:
                _fail("health requires a new sampling record and its time", name)
            if health["instance_id"] != data["recovered_instance_id"] or not start <= _time(health["observed_at"]) <= finish:
                _fail("health sample belongs to another instance or recovery interval", name)
        elif healthy is not None:
            _fail("healthy timestamp requires passed health verification", name)

        loss = data["loss_measurement"]
        if loss["status"] == "not_checked":
            if any(data[k] is not None for k in ("rpo_ms", "lost_legitimate_records", "lost_legitimate_bytes")):
                _fail("unknown loss must remain null, not zero", name)
            if not data["unchecked_items"]:
                _fail("unmeasured loss must be listed", name)
        else:
            if any(loss[k] is None for k in ("method", "before_ref", "after_ref")):
                _fail("loss measurement requires method and before/after evidence", name)
            stamps = (loss["recovery_point_last_record_at"], loss["last_legitimate_at"])
            if all(stamps):
                old, new = map(_time, stamps)
                if new < old or new > start or data["rpo_ms"] != _elapsed_ms(old, new):
                    _fail("RPO differs from last legitimate record / recovery point", name)
            elif data["rpo_ms"] is not None:
                _fail("RPO is unknown without both record timestamps", name)
        if any(data[k] is None for k in ("rto_ms", "rpo_ms", "lost_legitimate_records", "lost_legitimate_bytes")) and not data["unchecked_items"]:
            _fail("unknown recovery metrics must be explained in unchecked_items", name)
        if data["outcome"] == "restored":
            if any(c["status"] != "passed" for c in groups) or data["error"] is not None:
                _fail("restored requires all five verification groups passed and no error", name)
            if data["recovered_instance_id"] in (None, data["instance_id"]):
                _fail("restored requires a newly registered instance", name)
            if data["evidence_kind"] == "real" and not data["runtime_verified"]:
                _fail("real restored report requires runtime verification", name)
        elif data["runtime_verified"]:
            _fail("runtime_verified requires a fully restored outcome", name)
        if data["outcome"] in ("failed", "rescue_required") and data["error"] is None:
            _fail("failure report requires a structured error", name)
        if data["evidence_kind"] == "fixture" and data["runtime_verified"]:
            _fail("fixture cannot claim actual Linux recovery", name)


def transition_incident(incident, next_state, *, at, note="", error=None):
    from .models import Incident
    current = Incident(incident)
    raw = current.to_dict()
    raw["history"].append({"from": raw["state"], "to": next_state, "ts": at, "note": note, "error": error})
    raw.update(state=next_state, updated_at=at, error=error)
    return Incident(raw)


def validate_recovery_point(snapshot, incident):
    """Precondition check only; A/C still verify the actual readonly subvolume."""
    from .models import Incident, Snapshot
    snapshot, incident = Snapshot(snapshot), Incident(incident)
    if snapshot.evidence_kind != "real" or incident.evidence_kind != "real":
        _fail("fixture cannot authorize a real restore", code="PRECONDITION_FAILED")
    if (snapshot.kind not in ("baseline", "periodic") or not snapshot.readonly or snapshot.trust_status != "approved"):
        _fail("recovery point must be an approved readonly baseline/periodic snapshot", code="PRECONDITION_FAILED")
    if incident.service_id != snapshot.service_id or incident.recovery_point_id != snapshot.snapshot_id:
        _fail("incident and recovery point differ", code="POLICY_CONFLICT")
    if _time(snapshot.created_at) > _time(incident.created_at):
        _fail("recovery point was created after the incident", code="PRECONDITION_FAILED")
    return snapshot


def validate_recovery_context(incident, snapshot, report):
    """Validate record relationships. Does not prove evidence or execute recovery."""
    from .models import Incident, Snapshot, RecoveryReport
    incident, report = Incident(incident), RecoveryReport(report)
    snapshot = Snapshot(snapshot) if snapshot is not None else None
    if (report.incident_id != incident.incident_id or report.run_id != incident.run_id
            or report.instance_id != incident.instance_id or report.service_id != incident.service_id
            or report.recovery_point_id != incident.recovery_point_id):
        _fail("recovery record identities disagree", code="POLICY_CONFLICT")
    if snapshot is not None and (snapshot.service_id != incident.service_id or snapshot.snapshot_id != report.recovery_point_id):
        _fail("snapshot identity differs from requested recovery point", code="POLICY_CONFLICT")
    if incident.evidence_kind != report.evidence_kind or (snapshot is not None and snapshot.evidence_kind != report.evidence_kind):
        _fail("recovery evidence kinds disagree", code="POLICY_CONFLICT")
    if _time(report.started_at) < _time(incident.created_at) or _time(incident.updated_at) < _time(report.finished_at):
        _fail("incident/report time interval disagrees")
    if report.outcome == "restored":
        if incident.state != "restored" or snapshot is None:
            _fail("restored report requires restored incident and a registered snapshot")
        if report.evidence_kind == "real":
            validate_recovery_point(snapshot, incident)
        elif not snapshot.readonly or snapshot.trust_status != "validated":
            _fail("simulated restore requires a validated readonly fixture point")
        seq = report["health_checks"]["new_sample_sequence"]
        if snapshot.business_sequence is not None and seq <= snapshot.business_sequence:
            _fail("health check must demonstrate a new sample after the recovery point")
    elif report.outcome in ("failed", "rescue_required") and incident.state != report.outcome:
        _fail("failure report and incident state differ")
    elif report.outcome == "incomplete" and incident.state in ("restored", "failed", "rescue_required"):
        _fail("incomplete report cannot describe a terminal incident")
    return report


def validate_recovery_package(root):
    """Check incident/report, an optional snapshot and all referenced payload bytes."""
    from .io import Package
    package = Package(root)
    package.checksums()
    incident = package.json("incident.json", "Incident")
    snapshot = package.json("snapshot.json", "Snapshot") if package.path("snapshot.json").is_file() else None
    report = package.json("recovery_report.json", "RecoveryReport")
    validate_recovery_context(incident, snapshot, report)

    def references(value):
        if isinstance(value, dict):
            if set(value) == {"id", "version", "path", "sha256"}:
                package.reference(value)
            else:
                for child in value.values():
                    references(child)
        elif isinstance(value, list):
            for child in value:
                references(child)
    for value in (incident, snapshot, report):
        references(value)
    return {"status": "passed", "contract_version": "B-recovery-1", "evidence_kind": report["evidence_kind"],
            "outcome": report["outcome"], "runtime_verified": False,
            "unchecked_items": ["Live subvolume, process state, installation and actual sampling were not inspected.",
                                "Loss values require C/F measurement; reference checks do not recompute loss."]}
