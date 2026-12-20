"""Browser API acceptance including request separation and asynchronous Linux replies."""
from pathlib import Path
import json
import pytest

from gateguard.platform.accounts import bootstrap_admin, bootstrap_classroom
from gateguard.platform.app import create_app


PASSWORD = "a-fixture-password"


def login(app, username):
    c = app.test_client()
    res = c.post("/api/login", json={"username":username,"password":PASSWORD})
    assert res.status_code == 200
    c.environ_base["HTTP_X_CSRF_TOKEN"] = res.json["csrf"]
    return c


def setup(state, runner=None):
    bootstrap_admin(state/"platform.sqlite3", "chief", PASSWORD)
    app = create_app(state, runner=runner)
    app.testing = True
    admin = login(app, "chief")
    for name, services in [("operator", ["collector"]), ("unassigned", [])]:
        assert admin.post("/api/users", json={"username":name,"password":PASSWORD,
                          "role":"rooter","services":services}).status_code == 201
    return app, admin, login(app, "operator")


def test_old_tab_cannot_receive_new_accounts_runs_or_start(tmp_path):
    _, _, browser = setup(tmp_path)
    login_result = browser.post("/api/login", json={"username":"chief", "password":PASSWORD})
    assert login_result.status_code == 200
    for res in (browser.get("/api/runs"), browser.post("/api/runs", json={})):
        assert res.status_code == 403 and res.json["session_changed"]
        assert "runs" not in res.json
    browser.environ_base["HTTP_X_CSRF_TOKEN"] = login_result.json["csrf"]
    assert "运维员" in browser.get("/api/runs").json["start_block"]


def test_eligible_reviewers_are_live_and_never_include_owner(tmp_path):
    app, admin, op = setup(tmp_path)
    assert "运维员" in admin.get("/api/runs").json["start_block"]
    assert admin.post("/api/runs", json={}).status_code == 409
    assert not op.get("/api/runs").json["start_block"]
    admin.post("/api/users", json=dict(username="second", password=PASSWORD, role="superooter"))
    uid = next(u["id"] for u in admin.get("/api/users").json["users"] if u["username"]=="second")
    path, body = start(admin)
    def change(status):
        assert admin.post(f"/api/users/{uid}", json={"status":status}).status_code == 200
    change("disabled")
    assert admin.post(path+"/submit",json=body).status_code == 409
    change("active")
    assert admin.post(path+"/submit",json=body).json["run"]["eligible_reviewers"] == ["second"]
    change("disabled")
    assert admin.get(path).json["run"]["eligible_reviewers"] == []
    change("active")
    assert login(app,"second").post(path+"/approve",json=body).status_code == 200


def test_fault_demo_requires_named_admin_and_fixed_case(tmp_path):
    class Broker:
        def drill(self, kind):
            return {"kind": kind}

    broker = Broker()
    app, other_admin, operator = setup(tmp_path, broker)
    assert app.test_client().get("/api/drill").status_code == 401
    for user in (operator, other_admin):
        assert user.get("/api/drill").status_code == 403
        assert user.post("/api/drill", json={"kind": "both"}).status_code == 403
    state = tmp_path/"separate"
    state.mkdir()
    bootstrap_admin(state/"platform.sqlite3", "superrooter", PASSWORD)
    admin = login(create_app(state, runner=broker), "superrooter")
    assert admin.get("/api/drill").status_code == 200
    for body in ({"kind":"both", "pid":1}, {"kind":"other"}, {}):
        assert admin.post("/api/drill", json=body).status_code == 400
    for kind in ("guard", "runner", "both"):
        assert admin.post("/api/drill", json={"kind":kind}).json == {"kind":kind}
    admin.environ_base.pop("HTTP_X_CSRF_TOKEN")
    assert admin.post("/api/drill", json={"kind":"both"}).status_code == 403


def start(c):
    r = c.post("/api/runs", json={})
    assert r.status_code == 201, r.json
    return "/api/runs/"+r.json["run"]["id"], {"candidate_sha256":r.json["run"]["candidate_sha256"]}


def test_classroom_migration_and_review(tmp_path):
    for state in (tmp_path/"original", tmp_path/"migrated"):
        db = state/"platform.sqlite3"
        assert bootstrap_classroom(db)
        app = create_app(state)
        op, admin = app.test_client(), app.test_client()
        for client, name, role in (
            (op, "rooter", "rooter"),
            (admin, "superrooter", "superooter"),
        ):
            response = client.post("/api/login", json=dict(username=name, password=name))
            assert response.status_code == 200
            user = response.json["user"]
            assert user["role"] == role and user["services"] == ["collector"]
            client.environ_base["HTTP_X_CSRF_TOKEN"] = response.json["csrf"]
        assert op.post("/api/password", json=dict(old_password="rooter", password="short")).status_code == 400
        path, body = start(op)
        assert op.post(path+"/submit", json=body).json["run"]["phase"] == "awaiting_review"
        assert op.post(path+"/approve", json=body).status_code == 403
        assert admin.post(path+"/approve", json=body).json["run"]["phase"] == "awaiting_publish"
        assert admin.post(path+"/publish", json=body).json["run"]["phase"] == "completed"
        assert admin.post("/api/password", json=dict(
            old_password="superrooter", password=PASSWORD)).status_code == 200
        assert not bootstrap_classroom(db)
        assert admin.post("/api/login", json=dict(
            username="superrooter", password="superrooter")).status_code == 401
        login(create_app(state), "superrooter")


def test_classroom_never_adds_accounts_to_existing_system(tmp_path):
    app, admin, _ = setup(tmp_path)
    assert not bootstrap_classroom(tmp_path/"platform.sqlite3")
    assert {u["username"] for u in admin.get("/api/users").json["users"]} == {
        "chief", "operator", "unassigned"}


def test_separate_actors_and_history(tmp_path):
    app, admin, op = setup(tmp_path)
    path, body = start(op)
    assert app.test_client().get(path).status_code==401
    outsider = login(app,"unassigned")
    assert outsider.get(path).status_code==404
    assert outsider.post("/api/runs",json={}).status_code==403
    assert outsider.get("/api/runs").json["runs"] == []
    assert admin.post("/api/runs",json={}).status_code==409
    assert admin.post(path+"/approve",json=body).status_code==403
    assert op.post(path+"/submit",json=body).json["run"]["phase"]=="awaiting_review"
    assert op.post(path+"/approve",json=body).status_code==403
    assert admin.post(path+"/approve",json={**body,"reviewer":"fake"}).status_code==400
    assert admin.post(path+"/approve",json={"candidate_sha256":"bad"}).status_code==409
    reviewed = admin.post(path+"/approve",json=body).json["run"]
    assert reviewed["phase"]=="awaiting_publish" and reviewed["reviewer"]=="chief"
    assert not reviewed["protection"]
    assert op.post(path+"/publish",json=body).status_code==403
    assert admin.post(path+"/publish",json=body).json["run"]["phase"]=="completed"
    assert admin.post(path+"/publish",json=body).status_code==403
    assert op.post("/api/logout",json={}).status_code==200
    reopened = login(create_app(tmp_path),"operator").get(path).json["run"]
    assert reopened["applicant"]=="operator" and reopened["publisher"]=="chief"
    assert not reopened["protection"] and reopened["mode"]=="offline"
    assert "模拟" in reopened["message"] and len(reopened["rules"])==4
    log=admin.get("/api/audit").json["events"]
    assert any(x["action"]=="approve" and x["username"]=="chief" for x in log)


def test_admin_cannot_decide_own_request_and_changed_bytes_block_publication(tmp_path):
    _,admin,op=setup(tmp_path)
    assert admin.post("/api/users",json=dict(username="second",password=PASSWORD,role="superooter")).status_code==201
    path,body=start(admin)
    assert admin.post(path+"/submit",json=body).status_code==200
    assert admin.post(path+"/approve",json=body).status_code==403
    assert admin.post(path+"/stop",json=body).status_code==200
    path,body=start(op)
    op.post(path+"/submit",json=body)
    assert admin.post(path+"/reject",json=body).status_code==400
    assert admin.post(path+"/reject",json={**body,"reason":"需要补充依据"}).json["run"]["phase"]=="rejected"
    path,body=start(op)
    op.post(path+"/submit",json=body)
    assert admin.post(path+"/approve",json=body).status_code==200
    (tmp_path/"offline"/path.split("/")[-1]/"profile.json").write_text("{}")
    assert admin.post(path+"/publish",json=body).status_code==409


class Broker:
    def __init__(self):
        profile=json.loads((Path(__file__).resolve().parents[1]/"schemas/fixtures/install-v1/profile.json").read_bytes())
        self.data=dict(candidate={**profile,"sha256":"a"*64},phase="awaiting_review",
                       runtime=dict(fresh=True),allowed_actions=["approve","reject","stop"])
    def start(self, run_id):
        return self.data
    def status(self,run_id):
        return self.data
    def command(self,run_id,action,reviewer,sha):
        return dict(request_id=action,allowed_actions=["stop"])


def test_linux_receipt_required(tmp_path):
    runner=Broker()
    _,admin,op=setup(tmp_path,runner)
    path,_=start(op)
    body={"candidate_sha256":"a"*64}
    assert admin.get("/api/runs").json["viewer_id"] != op.get("/api/runs").json["viewer_id"]
    assert admin.get(path).json["run"]["allowed_actions"] == ["stop"]
    assert op.get(path).json["run"]["allowed_actions"] == ["submit","stop"]
    assert op.post(path+"/submit",json=body).status_code==200
    assert admin.get(path).json["run"]["allowed_actions"] == ["approve","reject","stop"]
    admin.post(path+"/approve",json=body)
    assert admin.get(path).json["run"]["pending_action"] == "approve"
    assert admin.post(path+"/publish",json=body).status_code==403
    runner.data.update(phase="awaiting_publish",review=dict(**body,reviewer="chief",kind="human"),
                       receipts=[dict(request_id="approve",status="completed",message="ok")],
                       allowed_actions=["publish","stop"])
    ready = admin.get(path).json["run"]
    assert ready["pending_action"] is None and ready["allowed_actions"] == ["publish","stop"]
    assert op.get(path).json["run"]["allowed_actions"] == ["stop"]
    assert admin.post(path+"/publish",json=body).status_code==200
    runner.data.update(phase="awaiting_recovery",runtime=dict(fresh=True,active=True,mode="enforcing"),
                       allowed_actions=["recover","stop"])
    assert not admin.get(path).json["run"]["protection"]
    runner.data["receipts"].append(dict(request_id="publish",status="completed",message="ok"))
    assert admin.get(path).json["run"]["protection"]
    assert op.post(path+"/recover",json=body).status_code==403
    runner.data["runtime"]["fresh"]=False
    assert not admin.get(path).json["run"]["protection"]
    assert admin.post(path+"/recover",json=body).status_code==403
