"""Approval and control boundaries; these pure tests never load kernel policy."""
import copy
import json
from pathlib import Path
import re

import pytest

from gateguard.contracts.io import digest, json_bytes
from gateguard.workflow import approve_candidate
from gateguard.web.app import create_app
from gateguard.response.service import Response

ROOT = Path(__file__).resolve().parents[1]


def inputs():
    candidate = json.loads((ROOT / "schemas/fixtures/install-v1/profile.json").read_text(encoding="utf-8"))
    candidate["backend_requirements"]["fixture_only"] = False
    business = json.loads((ROOT / "schemas/specs/collector-v2/specs/business_spec.json").read_text(encoding="utf-8"))
    validation = {"coverage": 1.0, "counts": {"allow": 4, "deny": 0, "unsupported": 0, "skipped": 0}}
    return candidate, business, validation


def test_approval_is_bound_to_displayed_candidate_and_preserves_original():
    candidate, business, validation = inputs(); before = copy.deepcopy(candidate)
    raw = json_bytes(candidate)
    approved, review = approve_candidate(candidate, digest(raw), raw, validation, business,
        "integration-verifier", kind="integration_test")
    assert candidate == before and candidate["status"] == "candidate"
    assert approved["status"] == "approved"
    assert all(rule["review_status"] == "approved" for rule in approved["rules"])
    assert review["kind"] == "integration_test"
    with pytest.raises(ValueError, match="变化"):
        approve_candidate(candidate, "0"*64, raw, validation, business, "reviewer")


def test_unapproved_business_or_fixture_cannot_be_released():
    candidate, business, validation = inputs()
    business["approval"]["status"] = "pending"
    raw = json_bytes(candidate)
    with pytest.raises(ValueError):
        approve_candidate(candidate, digest(raw), raw, validation, business, "reviewer")


def test_review_cannot_expand_business_permissions_or_drop_protected_scope():
    candidate, business, validation = inputs()
    config = next(r for r in candidate["rules"] if r["resource"]["resource_id"] == "config")
    config["actions"].append("write"); raw = json_bytes(candidate)
    with pytest.raises(ValueError, match="duties"):
        approve_candidate(candidate, digest(raw), raw, validation, business, "reviewer")
    candidate, business, validation = inputs();candidate["scope"]["resources"].remove("reports");raw = json_bytes(candidate)
    with pytest.raises(ValueError, match="four"):
        approve_candidate(candidate, digest(raw), raw, validation, business, "reviewer")


def test_normal_validation_failure_blocks_approval():
    candidate, business, validation = inputs();validation["coverage"] = .75; raw = json_bytes(candidate)
    with pytest.raises(ValueError, match="验证"):
        approve_candidate(candidate, digest(raw), raw, validation, business, "reviewer")


def test_control_requires_token_origin_and_local_host(tmp_path):
    calls = []
    def handler(body):
        calls.append(body); return {"status": "queued"}
    client = create_app(tmp_path, action_handler=handler).test_client()
    html = client.get("/").data.decode()
    boot = json.loads(re.search(r'<script id="run-data" type="application/json">(.*?)</script>', html, re.S).group(1))
    token = boot["control_token"]
    assert client.post("/api/action", json={"action": "stop"}).status_code == 403
    assert client.post("/api/action", json={"action": "stop"}, headers={"X-GateGuard-Token": token, "Origin": "https://unrelated.example"}).status_code == 403
    assert client.get("/", headers={"Host": "unrelated.example"}).status_code == 403
    assert not calls
    assert client.post("/api/action", json={"action": "stop"}, headers={"X-GateGuard-Token": token}).status_code == 202
    assert calls == [{"action": "stop"}]


def test_legacy_recovery_queues_without_claiming_success(tmp_path):
    session = tmp_path / "session"; (session / "control").mkdir(parents=True)
    (session / "session.json").write_text(json.dumps({"kind": "isolated_workflow", "session_id": "test-session"}))
    response = Response(tmp_path / "state")
    job = response.recover(incident_id="incident", point_id="point", request_id="req-1", dry_run=False, session_dir=session)
    assert job.state == "queued" and all(s.status == "pending" for s in job.steps)
    assert len(list((session / "control").glob("*.json"))) == 1
    assert response.recover(incident_id="incident", point_id="point", request_id="req-1", dry_run=False, session_dir=session).job_id == job.job_id
    with pytest.raises(ValueError):
        response.recover(incident_id="different", point_id="point", request_id="req-1", dry_run=False, session_dir=session)
