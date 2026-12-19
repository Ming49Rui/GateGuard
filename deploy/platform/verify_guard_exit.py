"""Exercise disposable Runner instances only. Requires a trusted root-owned Linux tree."""
import argparse
import json
import os
from pathlib import Path
import pwd
import tempfile
import time
import secrets

from gateguard.linuxlab import cgroup_id
from gateguard.platform.accounts import bootstrap_admin
from gateguard.platform.app import create_app
from gateguard.platform.runner import Runner, RunnerClient


def check(value, message):
    if not value:
        raise RuntimeError(message)


def exercise(state, cycles=1):
    nobody = pwd.getpwnam("nobody")
    runner = Runner(state, nobody.pw_uid, nobody.pw_gid)
    rows = []
    failed = []

    class Local(RunnerClient):
        # This test exercises the previous direct three-worker harness.
        # verify_tasks.py covers the new, standard-bound execution path.
        start_task = None

        def _call(self, **request):
            runner.maintain()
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
    check(admin.post("/api/users", json=dict(username="operator", password=password,
                                             services=["collector"])).status_code == 201, "user setup")
    owner = login("operator")

    def status():
        return admin.get(url).json["run"]

    def wait_for(phase, minimum=0):
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            view = status()
            if view["phase"] == phase and view["counts"]["samples"] >= minimum:
                return view
            check(view["phase"] not in ("failed", "stopped", "completed", "interrupted"),
                  (phase, view.get("message"), view["phase"]))
            time.sleep(.05)
        raise TimeoutError(phase)

    def command(client, action, expected=200):
        body = dict(candidate_sha256=sha,reason="guard recovery test")
        if action == "submit":
            body["reload_config"] = True
        response = client.post(url + "/" + action, json=body)
        check(response.status_code == expected, (action, response.status_code))

    def crash(phase, stages=()):
        guard = runner.resident
        workers = [s["pid"] for s in stages]
        groups = [Path("/sys/fs/cgroup") / Path(Path(f"/proc/{pid}/cgroup").read_text()
                  .strip().split("::")[-1]).name for pid in workers]
        check(all(p.name.startswith("gg-shared-") and p.exists() for p in groups), "invalid cgroup")
        start = time.monotonic()
        guard.proc.kill()
        guard.proc.wait(timeout=5)
        runner.maintain()
        if phase != "idle":
            check(not status()["allowed_actions"], "stale command permitted")
            view = wait_for("failed")
            result = runner.dispatch(dict(op="status", run_id=key))
            check(result["guard_pid"] == guard.pid and view["guard_failure"], "missing incident")
            check(not view["protection"] and view["counts"]["audit_lost"] is None, "false assurance")
            check("Guard" in view["message"] and "Guard" in view["events"][-1]["detail"], "missing reason")
            failed.append(key)
        deadline = start + 15
        while not runner.resident and time.monotonic() < deadline:
            time.sleep(.1)
            runner.maintain()
        new = runner.resident
        check(new and new.pid != guard.pid and new.poll() is None, "replacement failed")
        new.clear()
        check(not guard.links and len(new.links) == 2, "link lifecycle failed")
        check(all(not p.exists() for p in groups), "stale cgroup")
        check(all(not Path(f"/proc/{p}").exists() for p in workers), "stale worker")
        rows.append(dict(phase=phase, pid=guard.pid, replacement=new.pid,
                         ready_ms=round((time.monotonic()-start)*1000, 1),
                         result="failed" if phase != "idle" else "ready",
                         workers_removed=len(workers), cgroups_removed=len(groups)))

    try:
        runner.warm()
        crash("idle")
        completed = []
        for point in ("awaiting_review", "awaiting_publish", "testing") + ("completed",) * cycles:
            started = time.monotonic()
            response = owner.post("/api/runs", json=dict(service="power", dataset="uci235"))
            check(response.status_code == 201, response.status_code)
            key = response.json["run"]["id"]
            url = "/api/runs/" + key
            view = wait_for("awaiting_submit")
            check(not view["reviewer"] and "publish" not in view["allowed_actions"], "review reused")
            sha = view["candidate_sha256"]
            command(owner, "submit")
            wait_for("awaiting_review")
            command(owner, "approve", 403)
            if point == "awaiting_review":
                crash(point)
                continue
            command(admin, "approve")
            wait_for("awaiting_publish")
            if point == "awaiting_publish":
                crash(point)
                continue
            command(admin, "publish")
            if point == "testing":
                live = wait_for("testing", 8)
                check(len(live["stages"]) == 3, "expected three workers")
                crash(point, live["stages"])
                continue
            result = wait_for("completed", 96)
            check(result["counts"]["blocked"] == 3 and result["counts"]["audit_lost"] == 0,
                  "missing rejection or incomplete audit")
            check(len(result["stages"]) == 3 and all(not Path(f"/proc/{s['pid']}").exists()
                  for s in result["stages"]), "worker leak")
            data = json.loads((state/key/"experiment/evidence.json").read_bytes())
            check(data["guard_pid"] == runner.resident.pid == rows[-1]["replacement"], "unexpected restart")
            for info in data["evidence"].values():
                check(not any(cgroup_id(p) == info["cgroup_id"]
                              for p in Path("/sys/fs/cgroup").glob("gg-shared-*")), "cgroup leak")
            proc = Path("/proc") / str(runner.resident.pid)
            rss = int((proc/"status").read_text().split("VmRSS:")[1].split()[0])
            completed.append(dict(cycle=len(completed)+1, seconds=round(time.monotonic()-started, 3),
                                  guard_pid=runner.resident.pid, guard_rss_kib=rss,
                                  fds=len(list((proc/"fd").iterdir())), epoch=data["epoch"],
                                  **result["counts"]))
            if cycles > 1:
                print(json.dumps(completed[-1]), flush=True)
            history = {r["id"]:r for r in owner.get("/api/runs").json["runs"]}
            check(all(history[old]["phase"] == "failed" and history[old]["guard_failure"]
                      and not history[old]["allowed_actions"] for old in failed), "history changed")
        check(len(history) == len(failed)+cycles, "history size mismatch")
        return dict(cases=rows, fresh_run=result["counts"], previous_failures=len(failed),
                    completed_cycles=len(completed), fresh_review=result["reviewer"],
                    self_approval_http=403, kernel=os.uname().release)
    finally:
        if runner.child:
            runner.child.stdin.close()
            runner.child.wait(timeout=45)
            runner.reap()
        runner.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycles", type=int, default=1)
    args = parser.parse_args()
    if args.cycles < 1:
        parser.error("positive cycle count required")
    os.umask(0o022)
    with tempfile.TemporaryDirectory(prefix="gg-exit-") as folder:
        os.chmod(folder, 0o711)
        print(json.dumps(exercise(Path(folder), args.cycles)), flush=True)
