"""Isolated Linux acceptance using real Runner, workers and private Web DB. Never contacts AI."""
import argparse
import json
import os
from pathlib import Path
import pwd
import secrets
import tempfile
import time

from gateguard.platform.accounts import bootstrap_admin
from gateguard.platform.app import create_app
from gateguard.platform.runner import Runner, RunnerClient
from gateguard.platform.power_policy import TASKS, DATASETS


def verify(state,runner,dataset,task,refresh):
    class Local(RunnerClient):
        def _call(self, **request):
            return runner.dispatch(request)

    password = secrets.token_urlsafe(24)+"aA1"
    bootstrap_admin(state/"platform.sqlite3","gg-acceptance",password)
    app = create_app(state,runner=Local(""))
    app.testing = True

    def post(client,path,body,expected=200):
        reply = client.post(path,json=body)
        assert reply.status_code==expected,(path,reply.status_code,reply.json.get("error"))
        return reply.json

    def login(name):
        client = app.test_client()
        data = post(client,"/api/login",dict(username=name,password=password))
        client.environ_base["HTTP_X_CSRF_TOKEN"] = data["csrf"]
        return client

    admin = login("gg-acceptance")
    post(admin,"/api/users",dict(username="operator",password=password,role="rooter",services=["collector"]),201)
    owner = login("operator")
    run = post(owner,"/api/runs",dict(service="power",dataset=dataset,task=task),201)["run"]
    url = "/api/runs/"+run["id"]

    def wait(phase):
        deadline = time.monotonic()+90
        while time.monotonic()<deadline:
            view = admin.get(url).json["run"]
            if view["phase"]==phase:
                return view
            if view["phase"] in ("failed","interrupted","stopped","rejected"):
                break
            time.sleep(.25)
        raise RuntimeError((phase,view["phase"],view["message"]))

    draft = wait("awaiting_submit")
    assert draft["basis"]["source"]=="trial" and "advice" not in draft
    options = draft["options"]
    assert {r["subject"] for r in options}==set(TASKS[task])
    ids = [r["rule_id"] for r in options if r["required"] or refresh]
    request = dict(candidate_sha256=draft["candidate_sha256"],selected=ids,reason="isolated acceptance")
    post(owner,url+"/submit",dict(request,selected=ids+["not_registered"]),400)
    submitted = post(owner,url+"/submit",request)["run"]
    request["candidate_sha256"] = submitted["candidate_sha256"]
    post(owner,url+"/approve",request,403)
    post(admin,url+"/approve",request)
    signed = wait("awaiting_publish")
    assert signed["candidate_sha256"]==request["candidate_sha256"]
    post(admin,url+"/publish",dict(candidate_sha256="0"*64),409)
    post(admin,url+"/publish",dict(candidate_sha256=signed["candidate_sha256"]))
    final = wait("completed")
    assert final["installed"] and final["reviewer"]==final["publisher"]=="gg-acceptance"
    counts = final["counts"]
    assert counts["samples"]==(90 if dataset=="kelmarsh" else 96),counts
    assert counts["audit_lost"]==0 and counts["events"]>0
    stages = final["stages"]
    assert len(stages)==len({s["pid"] for s in stages})==len(TASKS[task]),stages
    assert all(s["processed"]==s["total"] and s["denied"]>=1 for s in stages),stages
    if task=="diagnose":
        diag = final["diagnostic"]
        assert counts["blocked"]>=7 and diag["pid"] in {s["pid"] for s in stages},diag
        assert diag["before"]==diag["after"]=="denied" and diag["during"]=="allowed",diag
        assert diag["held"] in ("allowed","denied")
    else:
        assert counts["blocked"]==len(stages)
    assert owner.get(url).json["run"]["phase"]=="completed"
    print(json.dumps(dict(dataset=dataset,task=task,counts=counts,selected=ids,
                          diagnostic=final.get("diagnostic"),observations=draft["basis"]["counts"])),flush=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset",choices=DATASETS)
    parser.add_argument("task",choices=TASKS)
    parser.add_argument("--refresh",action="store_true")
    args = parser.parse_args()
    nobody = pwd.getpwnam("nobody")
    with tempfile.TemporaryDirectory(prefix="gg-acceptance-") as folder:
        os.chmod(folder,0o711)
        runner = Runner(Path(folder),nobody.pw_uid,nobody.pw_gid)
        try:
            verify(Path(folder),runner,args.dataset,args.task,args.refresh)
        finally:
            if runner.child:
                runner.child.stdin.close()
                runner.child.wait()
                runner.reap()
            runner.release()
