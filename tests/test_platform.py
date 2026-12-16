"""Browser API acceptance including request separation and asynchronous Linux replies."""
from pathlib import Path
import json
import pytest

from gateguard.platform.accounts import bootstrap_admin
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


def start(c):
    r = c.post("/api/runs", json={})
    assert r.status_code == 201, r.json
    return "/api/runs/"+r.json["run"]["id"], {"candidate_sha256":r.json["run"]["candidate_sha256"]}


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
    assert op.post(path+"/submit",json=body).status_code==200
    admin.post(path+"/approve",json=body)
    assert admin.post(path+"/publish",json=body).status_code==403
    runner.data.update(phase="awaiting_publish",review=dict(**body,reviewer="chief",kind="human"),
                       receipts=[dict(request_id="approve",status="completed",message="ok")],
                       allowed_actions=["publish","stop"])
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
