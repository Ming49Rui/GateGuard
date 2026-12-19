"""Disposable Linux multi-applicant approval and sequential execution acceptance."""
import json
import os
from pathlib import Path
import pwd
import secrets
import tempfile
import time
from gateguard.platform.accounts import bootstrap_admin
from gateguard.platform.app import create_app
from gateguard.platform.runner import Runner,RunnerClient


def verify(state,runner):
    class Local(RunnerClient):
        def _call(self,**request):
            return runner.dispatch(request)
    password=secrets.token_urlsafe(24)+"aA1"
    bootstrap_admin(state/"platform.sqlite3","gg-acceptance",password)
    app=create_app(state,runner=Local(""))
    app.testing=True
    def post(c,path,body,code=200):
        reply=c.post(path,json=body)
        assert reply.status_code==code,(path,reply.status_code,reply.json)
        return reply.json
    def login(name):
        c=app.test_client()
        data=post(c,"/api/login",dict(username=name,password=password))
        c.environ_base["HTTP_X_CSRF_TOKEN"]=data["csrf"]
        return c
    admin=login("gg-acceptance")
    clients=[]
    for name in ("operator-one","operator-two"):
        post(admin,"/api/users",dict(username=name,password=password,role="rooter",services=["collector"]),201)
        clients.append(login(name))
    def create(c):
        r=post(c,"/api/runs",dict(service="power",dataset="synthetic",task="collect"),201)["run"]
        return "/api/runs/"+r["id"]
    def wait(url,phase):
        deadline=time.monotonic()+80
        while time.monotonic()<deadline:
            r=admin.get(url).json["run"]
            if r["phase"]==phase:return r
            assert r["phase"] not in ("failed","interrupted"),r
            time.sleep(.2)
        raise RuntimeError((phase,r))
    def approve(c,url,missing=False):
        r=wait(url,"awaiting_submit")
        ids=[v["rule_id"] for v in r["options"] if v["required"]]
        body=dict(candidate_sha256=r["candidate_sha256"],reason="isolated review",selected=[] if missing else ids)
        r=post(c,url+"/submit",body)["run"]
        body["candidate_sha256"]=r["candidate_sha256"]
        post(c,url+"/approve",body,403)
        if missing:
            post(admin,url+"/approve",body,400)
            body["selected"]=ids
        signed=post(admin,url+"/approve",body)["run"]
        assert signed["phase"]=="awaiting_publish"
        return signed
    a,b=create(clients[0]),create(clients[1])
    aa=approve(clients[0],a,True)
    bb=approve(clients[1],b)
    assert admin.get(a).json["run"]["candidate_sha256"]==aa["candidate_sha256"]
    post(admin,a+"/publish",dict(candidate_sha256="0"*64),409)
    post(admin,a+"/publish",dict(candidate_sha256=aa["candidate_sha256"]))
    post(admin,b+"/publish",dict(candidate_sha256=bb["candidate_sha256"]))
    third=create(clients[1])
    for url in (a,b):
        r=wait(url,"completed")
        assert r["counts"]["samples"]==96 and r["counts"]["blocked"]==1 and r["counts"]["audit_lost"]==0,r
        print(json.dumps(dict(id=r["id"],applicant=r["applicant"],counts=r["counts"])),flush=True)
    cc=approve(clients[1],third)
    assert cc["id"] not in (aa["id"],bb["id"])
    post(clients[1],third+"/stop",{})
    assert admin.get(third).json["run"]["phase"]=="stopped"
    print("PASS two applicants, independent approvals, queued execution, third draft, missing-required gate",flush=True)


if __name__=="__main__":
    nobody=pwd.getpwnam("nobody")
    with tempfile.TemporaryDirectory(prefix="gg-multi-") as folder:
        os.chmod(folder,0o711)
        runner=Runner(Path(folder),nobody.pw_uid,nobody.pw_gid)
        try:verify(Path(folder),runner)
        finally:
            if runner.child:
                runner.child.stdin.close()
                runner.child.wait(timeout=15)
                runner.reap()
            runner.release()
