from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

from gateguard.live import atomic_json, now, read_live
from gateguard.live_remote import RemoteSession
from gateguard.web.app import create_app


def session(tmp_path):
    return RemoteSession(SimpleNamespace(out=str(tmp_path / "live")), "password-must-not-be-saved")


def test_live_api_reads_updates_without_restarting_server(tmp_path):
    remote = session(tmp_path)
    client = create_app(remote.run_dir, live_path=remote.view_path).test_client()
    assert client.get("/").status_code == 200
    assert client.get("/api/run").json["runtime"]["state"] == "connecting"
    remote.last["runtime"].update(active=True, event_count=10)
    remote.update("running", "first batch")
    response = client.get("/api/run")
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json["runtime"]["event_count"] == 10
    remote.last["runtime"]["event_count"] = 20
    remote.update()
    assert client.get("/api/run").json["runtime"]["event_count"] == 20
    assert client.post("/api/run").status_code == 405
    assert "password-must-not-be-saved" not in remote.view_path.read_text(encoding="utf-8")


def test_stale_stream_cannot_claim_current_protection(tmp_path):
    remote = session(tmp_path)
    remote.last["runtime"].update(state="running", active=True,
        received_at=(datetime.now(timezone.utc)-timedelta(seconds=10)).isoformat().replace("+00:00", "Z"))
    atomic_json(remote.view_path, remote.last)
    runtime = read_live(remote.view_path)["runtime"]
    assert runtime["state"] == "disconnected"
    assert runtime["active"] is None
    assert runtime["fresh"] is False


def test_disconnect_and_completion_are_distinct(tmp_path):
    remote = session(tmp_path)
    remote.last["runtime"]["active"] = True
    remote.update("disconnected", "SSH lost")
    assert read_live(remote.view_path)["runtime"]["active"] is None
    remote.last["runtime"]["active"] = False
    remote.update("completed", "worker stopped and guard unloaded")
    runtime = read_live(remote.view_path)["runtime"]
    assert runtime["state"] == "completed" and runtime["active"] is False


def test_historical_panel_does_not_automatically_claim_live(tmp_path):
    (tmp_path / "metadata.json").write_text("{}", encoding="utf-8")
    data = create_app(tmp_path).test_client().get("/api/run").json
    assert data["runtime"] is None
    assert data["live_enabled"] is False


def test_transient_windows_sharing_violation_does_not_interrupt_stream(tmp_path, monkeypatch):
    import os
    import gateguard.live as live
    replace = os.replace
    calls = []
    def intermittent(source, target):
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError("Windows reader temporarily holds file")
        return replace(source, target)
    monkeypatch.setattr(live.os, "replace", intermittent)
    atomic_json(tmp_path / "live.json", {"revision": 42})
    assert len(calls) == 2
    assert json.loads((tmp_path / "live.json").read_text())["revision"] == 42


def test_persistent_storage_contention_does_not_disconnect_ssh_view(tmp_path, monkeypatch):
    remote = session(tmp_path)
    import gateguard.live_remote as bridge
    def busy(*args):
        raise PermissionError("storage in use")
    monkeypatch.setattr(bridge, "atomic_json", busy)
    remote.last["runtime"].update(active=True, event_count=50)
    remote.update("running", "new kernel records")
    client = create_app(remote.run_dir, live_provider=remote.view).test_client()
    data = client.get("/api/run").json
    assert data["runtime"]["state"] == "running"
    assert data["runtime"]["active"] is True
    assert data["runtime"]["event_count"] == 50
