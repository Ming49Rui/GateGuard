import copy
from test_platform import setup, login, PASSWORD
from gateguard.platform import power_policy as pp


class Jobs:
    def __init__(self):
        self.active = None
        self.rows = {}

    def prepare_task(self,rid,dataset,task,standard):
        if self.active:
            raise ValueError("busy")
        bundle = pp.task_candidate(dataset,task,standard)
        self.rows[rid] = dict(phase="prepared",candidate=bundle,
            basis=dict(source="trial",counts={r["rule_id"]:2 for r in bundle["rules"]}),
            allowed_actions=[],runtime=dict(fresh=False),finished=True)
        return {}

    def status(self,rid):
        return copy.deepcopy(self.rows[rid])

    def execute_task(self,rid,dataset,task,standard,rules,sha,reviewer):
        if self.active:raise ValueError("busy")
        assert pp.selected_candidate(dataset,task,rules,standard)["sha256"]==sha
        self.active = rid
        self.rows[rid].update(phase="testing",finished=False,runtime=dict(fresh=True,active=True,mode="enforcing"),
                             allowed_actions=["stop"])
        return {}

    def finish(self):
        self.rows[self.active].update(phase="completed",finished=True)
        self.active=None


def test_multi_drafts_and_serial_execution(tmp_path):
    jobs=Jobs()
    app,admin,a=setup(tmp_path,jobs)
    assert admin.post("/api/users",json=dict(username="second",password=PASSWORD,
                      role="rooter",services=["collector"])).status_code==201
    b=login(app,"second")
    def create(client):
        reply=client.post("/api/runs",json=dict(service="power",dataset="synthetic",task="collect"))
        assert reply.status_code==201,reply.json
        return "/api/runs/"+reply.json["run"]["id"]
    u,v=create(a),create(b)
    assert u!=v
    for client,url in [(a,u),(b,v)]:
        run=client.get(url).json["run"]
        assert run["phase"]=="awaiting_submit"
        ids=[r["rule_id"] for r in run["options"] if r["required"]]
        payload=dict(candidate_sha256=run["candidate_sha256"],selected=ids,reason="test")
        if client is a:
            missing=dict(payload,selected=[])
            omitted=client.post(url+"/submit",json=missing)
            assert omitted.status_code==200
            r=omitted.json["run"]
            assert r["missing_required"] and r["rules"]==[]
            assert admin.post(url+"/approve",json=dict(missing,candidate_sha256=r["candidate_sha256"])).status_code==400
            payload["candidate_sha256"]=r["candidate_sha256"]
        else:
            assert client.post(url+"/submit",json=payload).status_code==200
            payload["candidate_sha256"]=client.get(url).json["run"]["candidate_sha256"]
        r=admin.post(url+"/approve",json=payload)
        assert r.status_code==200,r.json
        assert r.json["run"]["phase"]=="awaiting_publish"
    one,two=admin.get(u).json["run"],admin.get(v).json["run"]
    assert admin.post(u+"/publish",json=dict(candidate_sha256="a"*64)).status_code==409
    assert admin.post(u+"/publish",json=dict(candidate_sha256=one["candidate_sha256"])).status_code==200
    assert jobs.active==one["id"]
    assert admin.post(v+"/publish",json=dict(candidate_sha256=two["candidate_sha256"])).json["run"]["phase"]=="queued_publish"
    assert jobs.active==one["id"]
    third=create(b)
    assert b.get(third).json["run"]["phase"]=="queued"
    jobs.finish()
    admin.get("/api/runs")
    assert jobs.active==two["id"]
    assert admin.get(u).json["run"]["phase"]=="completed"
    jobs.finish()
    admin.get("/api/runs")
    assert b.get(third).json["run"]["phase"]=="awaiting_submit"
