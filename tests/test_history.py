import json
import re

from gateguard.web.app import create_app


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def saved(root, name, reviewer=None, count=0):
    run = root / name / "run"
    write(run / "metadata.json", {"run_id": name, "target": {},
          "collection_summary": {"event_count": count}})
    if reviewer:
        write(run / "workflow/review.json", {"reviewer": reviewer, "kind": "human"})
    (run / "events.jsonl").write_text("".join(json.dumps({"event_id": str(i), "ts": "2026-12-02", "path": "file", "result": "success", "operation": "read"}) + "\n" for i in range(count)), encoding="utf-8")
    return run


def test_history_filters_reviewers_and_keeps_unreviewed_runs(tmp_path):
    root = tmp_path / "artifacts"
    current = saved(root, "current", "和路遥", 907)
    saved(root, "older", "张三", 2)
    saved(root, "unreviewed")
    client = create_app(current, history_root=root).test_client()
    listing = client.get("/api/experiments").json
    assert len(listing["experiments"]) == 3
    assert listing["experiments"][0]["is_current"]
    assert listing["reviewers"] == ["和路遥", "张三"]
    filtered = client.get("/api/experiments", query_string={"reviewer": " 路遥 "}).json["experiments"]
    assert len(filtered) == 1 and filtered[0]["event_count"] == 907
    assert client.get("/api/experiments?reviewer=missing").json["experiments"] == []
    assert client.get("/experiments").status_code == 200


def test_saved_detail_contains_all_records_and_never_live_controls(tmp_path):
    root = tmp_path / "artifacts"
    run = saved(root, "complete", "reviewer", 907)
    client = create_app(run, action_handler=lambda body: {}, history_root=root).test_client()
    key = client.get("/api/experiments").json["experiments"][0]["id"]
    response = client.get("/experiments/" + key + "/events")
    assert response.status_code == 200
    html = response.data.decode()
    boot = json.loads(re.search(r'<script id="run-data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert len(boot["events"]) == 907
    assert boot["control_enabled"] is False and boot["control_token"] is None
    assert boot["live_enabled"] is False and boot["runtime"] is None
    assert 'id="events-next"' in html and 'id="workflow-panel"' not in html
    assert client.post("/experiments/" + key).status_code == 405
    assert client.get("/experiments/not-a-registered-id").status_code == 404


def test_current_review_is_available_before_evidence_download(tmp_path):
    root = tmp_path / "artifacts"
    run = root / "new" / "run"
    run.mkdir(parents=True)
    live = {"metadata": {"run_id": "new"}, "workflow": {"phase": "testing", "review": {"reviewer": "李四", "kind": "human"}}, "runtime": {"event_count": 34, "state": "running"}}
    client = create_app(run, live_provider=lambda: live, history_root=root).test_client()
    row = client.get("/api/experiments?reviewer=李").json["experiments"][0]
    assert row["is_current"] and row["reviewer"] == "李四"
    assert row["phase"] == "testing" and not row["evidence_saved"]


def test_archive_snapshot_is_never_presented_as_live(tmp_path):
    root = tmp_path / "artifacts"
    current = saved(root, "current")
    old = root / "interrupted"
    (old / "run").mkdir(parents=True)
    write(old / "live.json", {"view_kind": "live", "live_enabled": True, "runtime": {"state": "running", "active": True}, "metadata": {}, "events": [], "target": {}, "checksums": {}, "rules": [], "workflow": {"review": {"reviewer": "tester", "kind": "integration_test"}}})
    client = create_app(current, history_root=root).test_client()
    rows = client.get("/api/experiments?reviewer=tester").json["experiments"]
    assert len(rows) == 1 and rows[0]["review_kind"] == "integration_test"
    html = client.get("/experiments/" + rows[0]["id"]).data.decode()
    boot = json.loads(re.search(r'<script id="run-data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert boot["runtime"] is None and not boot["live_enabled"]
