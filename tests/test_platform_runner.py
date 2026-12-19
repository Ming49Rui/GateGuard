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


class FakeGuard:
    pid = 313

    def __init__(self):
        self.dead = self.closed = False

    def poll(self):
        return -9 if self.dead else None

    def close(self):
        self.closed = True


def test_guard_failure_retains_links_until_exit(service, tmp_path, monkeypatch):
    from gateguard.platform import resident
    old = service.resident = FakeGuard()
    service.uses_guard = True
    emit(tmp_path, "awaiting_publish", ["publish"])
    old.dead = True
    assert status(service)["guard_failure"]
    with pytest.raises(ValueError):
        service.dispatch(command("publish"))
    service.maintain()
    assert not old.closed
    # A stale success snapshot must never override the observed failure.
    emit(tmp_path, "completed", [], state="completed")
    service.child.code = 0
    monkeypatch.setattr(resident, "Resident", FakeGuard)
    service.maintain()
    result = status(service)
    assert old.closed and service.resident is not old
    assert result["phase"] == "failed" and result["guard_pid"] == old.pid
    assert result["counts"]["audit_lost"] is None and not result["allowed_actions"]
    assert not result["runtime"]["active"] and "重新审批" in result["error"]


def test_guard_retry_bounded_and_no_run_on_failure(tmp_path, monkeypatch):
    from gateguard.platform import resident
    service = runner.Runner(tmp_path, 1001, 1001)
    now_s = 100
    monkeypatch.setattr(runner.time, "monotonic", lambda: now_s)
    attempts = []

    def fail():
        attempts.append(now_s)
        raise OSError("guard unavailable")

    monkeypatch.setattr(resident, "Resident", fail)
    for i, delay in enumerate([2, 4, 8, 16, 30, 30], 1):
        service.maintain()
        assert service.retry_at == now_s + delay
        service.maintain()
        with pytest.raises(RuntimeError):
            service.dispatch(dict(op="start_public", run_id=RUN))
        assert len(attempts) == i and not (tmp_path/RUN).exists()
        now_s += delay
    monkeypatch.setattr(resident, "Resident", FakeGuard)
    service.maintain()
    now_s += 6
    service.maintain()
    assert service.failures == 0 and service.resident
    service.resident.dead = True
    service.maintain()
    assert not service.resident.dead


def test_idle_guard_loss_does_not_stop_independent_workflow(service, tmp_path, monkeypatch):
    from gateguard.platform import resident
    old = service.resident = FakeGuard()
    old.dead = True
    monkeypatch.setattr(resident, "Resident", FakeGuard)
    emit(tmp_path, "monitoring", ["sample"])
    service.maintain()
    assert old.closed and status(service)["phase"] == "monitoring"
    assert "sample" in status(service)["allowed_actions"]


def test_recovery_blocks_on_incomplete_cleanup(tmp_path, monkeypatch):
    from gateguard.platform.resident import Protection
    broker = runner.Runner(tmp_path, 1001, 1001)
    lease = Protection(tmp_path, RUN, uuid.uuid4().hex)
    atomic_json(lease.marker, {"run_id": RUN, "token": lease.token})
    def busy(self):
        raise TimeoutError("still populated")
    monkeypatch.setattr(Protection, "drain", busy)
    with pytest.raises(TimeoutError):
        broker.recover_power()
    assert lease.marker.exists()
    monkeypatch.setattr(Protection, "finish", lambda self: self.marker.unlink())
    monkeypatch.setattr(Protection, "drain", lambda self: None)
    broker.recover_power()
    broker.recover_power()
    recovered = status(broker)
    assert recovered["phase"] == "interrupted" and recovered["runner_interrupted"]
    assert not recovered["allowed_actions"] and recovered["counts"]["audit_lost"] is None


def test_drill_rejects_active_run_and_untrusted_arguments(service):
    for args in ({"kind":"both"}, {"kind":"both","pid":1}, {"kind":"anything"}):
        with pytest.raises(ValueError):
            service.dispatch(dict(op="drill", **args))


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


def test_prepared_job_releases_runner_and_preserves_evidence(service, tmp_path):
    spec = dict(dataset="uci235",task="collect",standard={"version":"test"})
    service.task_spec = spec
    service.job = dict(kind="prepare")
    emit(tmp_path,"prepared",[],state="prepared")
    live_path = tmp_path/RUN/"experiment/live.json"
    live = json.loads(live_path.read_bytes())
    live["workflow"]["basis"] = dict(source="trial",counts={"x":3})
    atomic_json(live_path,live)
    service.child.code = 0
    service.reap()
    assert service.active is None
    prepared = json.loads((tmp_path/RUN/"prepared.json").read_bytes())
    assert prepared["spec"] == spec
    assert prepared["result"]["basis"]["counts"]["x"] == 3
    result = status(service)
    assert result["phase"] == "prepared" and result["finished"]


def test_execute_requires_own_trial_and_matching_approval(tmp_path,monkeypatch):
    from gateguard.platform.power_policy import initial_standard,task_candidate,selected_candidate
    worker = runner.Runner(tmp_path,1001,1001)
    spec = dict(dataset="uci235",task="collect",standard=initial_standard())
    folder = tmp_path/RUN
    folder.mkdir()
    (folder/"prepared.json").write_text(json.dumps(dict(spec=spec,result=dict(basis={"source":"trial"}))))
    (folder/"result.json").write_text(json.dumps(dict(phase="prepared")))
    rules = [r for r in task_candidate(**spec)["rules"] if r["required"]]
    sha = selected_candidate(**spec,rules=rules)["sha256"]
    req = dict(op="execute_task",run_id=RUN,**spec,rules=rules,candidate_sha256=sha,reviewer="chief")
    calls=[]
    monkeypatch.setattr(worker,"_start",lambda *a,**kw:calls.append(kw) or {"phase":"starting"})
    assert worker.dispatch(req)["phase"] == "starting"
    assert calls[0]["job"]["basis"] == {"source":"trial"}
    assert calls[0]["job"]["candidate"]["sha256"] == sha
    for bad in (dict(req,candidate_sha256="0"*64),dict(req,dataset="ett"),dict(req,reviewer="")):
        with pytest.raises(ValueError):
            worker.dispatch(bad)
    (folder/"execution").mkdir()
    with pytest.raises(ValueError):
        worker.dispatch(req)
