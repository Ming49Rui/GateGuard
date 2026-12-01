from __future__ import annotations

import json

from gateguard.web.app import create_app


def test_panel_is_read_only(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "metadata.json").write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "scenario_id": "scenario-1",
                "mode": "learning",
                "target": {
                    "service_id": "collector",
                    "instance_id": "collector-1",
                    "cgroup_path": "/sys/fs/cgroup/gateguard-fixture/collector-1",
                    "cgroup_id": None,
                    "launch_info": {
                        "launcher": "fixture",
                        "live_root": "/tmp/live",
                        "evidence_kind": "fixture",
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    (run / "manifest.json").write_text("{}", encoding="utf-8")
    for name in ("events.jsonl", "outcomes.jsonl", "decisions.jsonl"):
        (run / name).write_text("", encoding="utf-8")
    for name in ("initial_files.json", "final_files.json"):
        (run / name).write_text(json.dumps({"files": []}), encoding="utf-8")

    app = create_app(run)
    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 200
    assert b"FIXTURE" in response.data
    assert client.post("/").status_code == 405
    assert client.get("/healthz").json["read_only"] is True
