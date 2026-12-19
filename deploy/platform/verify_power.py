"""Run in an isolated root-owned test tree with the Ubuntu platform venv."""
from pathlib import Path
import secrets
import json
import time
import tempfile

from gateguard.platform.accounts import bootstrap_admin
from gateguard.platform.app import create_app
from gateguard.platform.runner import Runner, RunnerClient


def verify(state, recovery=None, public=False):
    runner = Runner(state, 65534, 65534)
    class Local(RunnerClient):
        # This test exercises the previous direct three-worker harness.
        # verify_tasks.py covers the new, standard-bound execution path.
        start_task = None

        def _call(self, **request):
            return runner.dispatch(request)

    password = secrets.token_urlsafe(24) + "aA1"
    bootstrap_admin(state/"platform.sqlite3", "gg-acceptance", password)
    app = create_app(state, runner=Local(""))
    app.testing = True

    def login(name):
        client = app.test_client()
        response = client.post("/api/login", json=dict(username=name, password=password))
        client.environ_base["HTTP_X_CSRF_TOKEN"] = response.json["csrf"]
        return client

    admin = login("gg-acceptance")
    assert admin.post("/api/users", json=dict(username="operator", password=password,
                                             services=["collector"])).status_code == 201
    owner = login("operator")
    payload = {} if recovery else {"service":"power"}
    if public:
        payload["dataset"] = "uci235"
    url = "/api/runs/" + owner.post("/api/runs", json=payload).json["run"]["id"]
    samples = set()

    def wait(phase):
        for _ in range(120):
            run = admin.get(url).json["run"]
            samples.add(run.get("counts", {}).get("samples", 0))
            if run["phase"] == phase:
                return run
            if run["phase"] == "failed":
                break
            time.sleep(.3)
        raise RuntimeError((run["phase"], run["message"]))

    run = wait("awaiting_submit")
    assert run["rules"]
    if not recovery:
        assert len(run["rules"]) == 8
    body = dict(candidate_sha256=run["candidate_sha256"])
    submit = body if recovery else dict(body,reload_config=True,reason="verify configuration refresh")
    assert owner.post(url+"/submit", json=submit).status_code == 200
    assert owner.post(url+"/approve", json=body).status_code == 403
    assert admin.post(url+"/approve", json=dict(body,reason="verified")).status_code == 200
    wait("awaiting_publish")
    assert admin.post(url+"/publish", json={"candidate_sha256":"0"*64}).status_code == 409
    assert admin.post(url+"/publish", json=body).status_code == 200
    if recovery:
        ready = wait("awaiting_recovery")
        folder = state/ready["id"]/"experiment"
        if recovery == "inject":
            assert admin.post(url+"/recover", json={}).status_code == 200
        else:
            # Independently damage only the temporary fixture, without a recovery command.
            (folder/"run/evidence/periodic-manifest.json").write_text("{}")
            (folder/"sandbox/live/telemetry/readings.jsonl").write_text("broken\n")
        final = wait("monitoring")
        assert admin.post(url+"/stop", json={}).status_code == 200
        saved = wait("stopped")
        summary = saved["recovery"]
        assert summary["state"] == "restored" and summary["lost"] == 0 and summary["replayed"] > 0
        assert summary["point"] == ("periodic" if recovery == "inject" else "baseline")
        acceptance = json.loads((folder/"run/acceptance.json").read_bytes())
        report = json.loads((folder/"run/recovery_report.json").read_bytes())
        assert acceptance["passed"] and acceptance["audit_lost"] == 0
        assert report["runtime_verified"] and report["lost_legitimate_records"] == 0
        print(json.dumps(dict(summary, scenario=recovery, snapshot_gap_ms=report["rpo_ms"],
                              audit_lost=acceptance["audit_lost"], passed=acceptance["cases_passed"],
                              total=acceptance["cases_total"])), flush=True)
        return
    final = wait("completed")
    assert any(0 < n < 96 for n in samples)
    assert final["counts"]["samples"] == 96 and final["counts"]["blocked"] == 3
    assert len(final["stages"]) == 3 and final["installed"]
    assert owner.get("/api/runs").json["runs"][0]["stages"] == final["stages"]
    assert len({s["pid"] for s in final["stages"]}) == 3
    assert all(s["processed"] == 96 and s["overlap_ms"] > 0 for s in final["stages"])
    result = json.loads((state/final["id"]/"experiment/evidence.json").read_bytes())
    roles = result["evidence"]
    assert final["guard_epoch"] == final["initial_epoch"] + 1 == result["epoch"]
    assert runner.resident.pid == result["guard_pid"]
    runner.release()
    assert len({s["cgroup_id"] for s in roles.values()}) == 3
    if public:
        assert not result["synthetic"] and result["quality"] == {"valid":96}
        assert final["demand"] == result["demand"] and final["demand"]["energy_kwh"] == 56.5076
        assert len(final["telemetry"]) == 96 and "5.1257 kW" in result["report"]
        assert owner.get("/api/runs").json["runs"][0]["demand"] == final["demand"]
    else:
        assert result["quality"] == {"valid":83, "missing":8, "invalid":5}
        assert "219.668 V" in result["report"]
    print(json.dumps(result))
    print("PASS", final["counts"], len(samples))


if __name__ == "__main__":
    import argparse
    import os
    parser = argparse.ArgumentParser()
    parser.add_argument("--recovery", choices=("inject", "fallback"))
    parser.add_argument("--public", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as d:
        os.chmod(d, 0o711)
        verify(Path(d), args.recovery, args.public)
