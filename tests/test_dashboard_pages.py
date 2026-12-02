import json
import re

from gateguard.web.app import create_app, PAGES


def test_pages_have_distinct_content_and_navigation(tmp_path):
    client = create_app(tmp_path).test_client()
    for page, (title, _, _) in PAGES.items():
        response = client.get("/" if page == "overview" else "/console/" + page)
        assert response.status_code == 200
        html = response.data.decode()
        assert f'data-page="{page}"' in html
        assert title in html and 'href="/experiments"' in html
        assert ('id="event-rows"' in html) == (page == "events")
        assert ('id="recovery-steps"' in html) == (page == "recovery")
        assert ('id="sample-chart"' in html) == (page == "live")
    assert client.get("/console/not-a-page").status_code == 404


def test_archive_pages_never_receive_control_token(tmp_path):
    run = tmp_path / "artifacts" / "test" / "run"
    run.mkdir(parents=True)
    (run / "metadata.json").write_text(json.dumps({"run_id": "test"}), encoding="utf-8")
    client = create_app(run, action_handler=lambda body: {"status": "queued"}).test_client()
    key = client.get("/api/experiments").json["experiments"][0]["id"]
    for page in PAGES:
        response = client.get(f"/experiments/{key}/{page}")
        assert response.status_code == 200
        html = response.data.decode()
        boot = json.loads(re.search(r'<script id="run-data" type="application/json">(.*?)</script>', html, re.S).group(1))
        assert boot["historical"] and not boot["control_enabled"]
        assert boot["control_token"] is None and boot["runtime"] is None
        assert 'data-action="recover"' not in html
    assert client.get(f"/experiments/{key}/not-a-page").status_code == 404


def test_live_and_recovery_pages_keep_controls_and_initial_facts(tmp_path):
    client = create_app(tmp_path, action_handler=lambda body: {"status": "queued"}).test_client()
    live = client.get("/console/live").data.decode()
    assert 'id="reviewer-name"' in live and 'data-action="approve"' in live
    recovery = client.get("/console/recovery").data.decode()
    assert 'data-action="recover"' in recovery
    assert client.get("/console/events").status_code == 200
