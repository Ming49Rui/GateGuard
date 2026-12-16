"""No privileges or VM required. Exercise the broker with a fake workflow."""
import io
import json
import os
import socket
import struct
import sys
import uuid

import pytest

from gateguard.live import atomic_json, now
from gateguard.platform import runner


RUN = uuid.uuid4().hex
SHA = "a" * 64


class Child:
    def __init__(self):
        self.stdin = io.BytesIO()
        self.code = None

    def poll(self):
        return self.code

    def last(self):
        line = self.stdin.getvalue().splitlines()[-1]
        assert line.startswith(b"COMMAND ")
        return json.loads(line[8:])


def emit(root, phase, actions, *, receipt=None, state="running", timestamp=None):
    atomic_json(root / RUN / "experiment/live.json", {
        "view_kind": "live",
        "runtime": {"state": state, "updated_at": timestamp or now(), "event_count": 300},
        "workflow": {"session_id": "linux-lab", "phase": phase,
                     "incident_id": "incident", "recovery_point_id": "point",
                     "allowed_actions": actions + ["stop"], "candidate": {"sha256": SHA},
                     "receipts": [receipt] if receipt else []},
        "events": list(range(300)), "telemetry": list(range(100)), "metadata": {"mode": "enforcing"},
    })


def command(action, sha=SHA, reviewer="组长"):
    return dict(op="command", action=action, run_id=RUN, reviewer=reviewer, candidate_sha256=sha)


def status(service):
    return service.dispatch(dict(op="status", run_id=RUN))


@pytest.fixture
def service(tmp_path, monkeypatch):
    gid = (os.getgid() if sys.platform == "linux" else 0) or 1001
    worker = runner.Runner(tmp_path, 1001, gid)
    monkeypatch.setattr(worker, "_launch", lambda output: Child())
    assert worker.dispatch(dict(op="start", run_id=RUN))["phase"] == "starting"
    return worker


def test_protocol_and_approval_binding(service, tmp_path):
    with pytest.raises(ValueError):
        service.dispatch(dict(op="start", run_id=uuid.uuid4().hex))
    emit(tmp_path, "awaiting_review", ["approve", "reject"])
    for invalid in [command("approve", sha="b" * 64), command("approve", reviewer="a\nb"),
                    command("publish"), command("approve") | {"review_kind": "integration_test"}]:
        with pytest.raises(ValueError):
            service.dispatch(invalid)
    assert not service.child.stdin.getvalue()
    answer = service.dispatch(command("approve"))
    assert service.child.last() == {"request_id": answer["request_id"], "action": "approve",
                                    "candidate_sha256": SHA, "reviewer": "组长"}
    with pytest.raises(ValueError):
        service.dispatch(command("approve"))
    emit(tmp_path, "awaiting_publish", ["publish"], receipt=service.child.last())
    with pytest.raises(ValueError):
        service.dispatch(command("publish", sha=""))
    service.dispatch(command("publish"))
    assert service.child.last()["candidate_sha256"] == SHA
    emit(tmp_path, "awaiting_recovery", ["recover"], receipt=service.child.last())
    service.dispatch(command("recover"))
    assert service.child.last()["incident_id"] == "incident"
    assert service.child.last()["point_id"] == "point"


def test_bounds_allowlist_and_stale_snapshot(service, tmp_path):
    emit(tmp_path, "monitoring", ["sample", "mode", "scenario", "attack_config"])
    view = status(service)
    assert view["runtime"]["mode"] == "enforcing" and view["runtime"]["fresh"]
    assert view["counts"]["events"] == 300
    assert len(view["events"]) == 150 and len(view["telemetry"]) == 60
    assert view["allowed_actions"] == ["sample", "attack_config", "stop"]
    for invalid in [command("mode"), command("scenario"), command("sample") | {"path": "/tmp"},
                    dict(op="status", run_id="../bad"), dict(op="shell", run_id=RUN)]:
        with pytest.raises(ValueError):
            service.dispatch(invalid)
    emit(tmp_path, "monitoring", ["sample"], timestamp="2020-01-01T00:00:00Z")
    assert status(service)["allowed_actions"] == ["stop"]
    assert runner.Runner(tmp_path, 1001, 1001).dispatch(dict(op="status", run_id=RUN))["phase"] == "interrupted"
    service.dispatch(command("stop"))
    assert status(service)["allowed_actions"] == []


@pytest.mark.parametrize("phase,code,expected", [
    ("completed", 0, "completed"), ("stopped", 0, "stopped"), ("completed", 1, "failed"),
    ("failed", 1, "failed"), ("running", -1, "failed"),
])
def test_restart_and_exit_code(service, tmp_path, phase, code, expected):
    emit(tmp_path, phase, [], state=phase)
    service.child.code = code
    result = status(service)
    assert result["phase"] == expected and result["finished"] and not result["allowed_actions"]
    assert status(runner.Runner(tmp_path, 1001, 1001)) == result
    with pytest.raises(ValueError):
        service.dispatch(dict(op="start", run_id=RUN))
    service.dispatch(dict(op="start", run_id=uuid.uuid4().hex))
    assert status(service) == result


def test_launch_fixed_argv_and_new_output(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        runner.Runner(tmp_path, 0, 1001)
    def launch(argv, **kwargs):
        assert argv[:5] == [sys.executable, "-m", "gateguard", "workflow", "run"]
        assert "--stream-json" not in argv and not kwargs.get("shell")
        assert argv[argv.index("--out") + 1] == str(tmp_path / "experiment")
        assert kwargs["stdin"] == runner.subprocess.PIPE and kwargs["stdout"] == runner.subprocess.DEVNULL
        return Child()
    monkeypatch.setattr(runner.subprocess, "Popen", launch)
    runner.Runner(tmp_path, 1001, 1001)._launch(tmp_path / "experiment")


def test_rejected_peer_cannot_read_or_control(service, monkeypatch):
    monkeypatch.setattr(socket, "SO_PEERCRED", 17, raising=False)
    class OtherPeer:
        def settimeout(self, value):
            pass

        def getsockopt(self, *args):
            return struct.pack("3i", 123, 999, 1001)

    runner._handle(OtherPeer(), 1001, service)
    assert not service.child.stdin.getvalue()


def test_socket_framing_and_dispatch(service, monkeypatch):
    # Windows socketpair lacks Linux peer credentials. Stand in for getsockopt
    # only, leaving the actual bounded message exchange intact.
    monkeypatch.setattr(socket, "SO_PEERCRED", 17, raising=False)
    client, server = socket.socketpair()
    with client, server:
        class WebPeer:
            def getsockopt(self, *args):
                return struct.pack("3i", 123, 1001, 1001)

            def __getattr__(self, name):
                return getattr(server, name)

        client.settimeout(2)
        runner._send(client, command("scenario"))
        runner._handle(WebPeer(), 1001, service)
        assert "rejected" in runner._receive(client, 4096)
        runner._send(client, command("stop"))
        runner._handle(WebPeer(), 1001, service)
        assert runner._receive(client, 4096)["request_id"] == service.child.last()["request_id"]
