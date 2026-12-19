import copy
import json
import pytest

from gateguard.platform import advisor, power_policy as pp
from test_platform import Broker,setup


class TaskRunner(Broker):
    def start_task(self,rid,dataset,task,standard):
        self.standard = standard
        bundle = pp.task_candidate(dataset,task,standard)
        self.data.update(candidate=bundle,basis=dict(source="trial",counts={r["rule_id"]:3 for r in bundle["rules"]}))
        return self.data

    def command(self,run_id,action,reviewer,sha,rules=None):
        if action=="approve":
            assert pp.selected_candidate("synthetic","daily",rules,self.standard)["sha256"] == sha
            self.data.update(phase="awaiting_publish",review=dict(candidate_sha256=sha,reviewer=reviewer,kind="human"),
                             allowed_actions=["publish","stop"],
                             receipts=[dict(request_id=action,status="completed",message="approved")])
        return super().command(run_id,action,reviewer,sha)


def begin(path,task="daily"):
    runner=TaskRunner()
    _,admin,op=setup(path,runner)
    rid=op.post("/api/runs",json=dict(service="power",dataset="synthetic",task=task)).json["run"]["id"]
    url="/api/runs/"+rid
    run=op.get(url).json["run"]
    return runner,admin,op,url,run


def change(admin,task):
    spec=admin.get("/api/standards").json["active"]
    spec["version"]="v2"
    next(r for r in spec["tasks"][task] if r["grade"]=="optional")["grade"]="deny"
    return dict(base="1.0",standard=spec,reason="restrict",publish=True)


def test_standard(tmp_path):
    _,admin,op=setup(tmp_path,TaskRunner())
    body=change(admin,"daily")
    api="/api/standards"
    assert op.post(api,json=body).status_code==403
    bad=copy.deepcopy(body)
    bad["standard"]["tasks"]["daily"][0]["grade"]="deny"
    assert admin.post(api,json=bad).status_code==400
    assert admin.post(api,json=dict(body,publish=False)).json["tested"]==48
    assert admin.get(api).json["active"]["version"]=="1.0"
    assert admin.post(api,json=body).status_code==200
    assert admin.post(api,json=body).status_code==409
    versions=op.get(api).json["versions"]
    assert len(versions)==2
    restore=versions[-1]["standard"]
    restore["version"]="v3"
    assert admin.post(api,json=dict(body,standard=restore,base="v2")).status_code==200


@pytest.mark.parametrize("task",pp.TASKS)
def test_trial_scope(tmp_path, task, monkeypatch):
    runner,admin,op,url,r=begin(tmp_path,task)
    assert set(v["subject"] for v in r["options"]) == set(pp.TASKS[task])
    data=advisor.draft_input(r)
    assert "jsonl" not in json.dumps(data) and r["id"] not in json.dumps(data)
    assert data["task"]==task and data["source"]=="trial"
    row=data["requests"][0]
    item=dict(id=row["id"],rule_id=row["rule_id"],count=3,risk="low",decision="grant",reason="启动",impact="启动失败")
    monkeypatch.setattr(advisor,"call",lambda cfg,src:(advisor.validated([item],src,cfg["key"]),4))
    admin.post("/api/advisor",json=dict(model=advisor.MODELS[0],key="sk-test-no-connection"))
    api="/api/advisor/review/"+r["id"]
    body=dict(candidate_sha256=r["candidate_sha256"])
    result=op.post(api,json=body).json
    assert result["skill_version"]=="generation-v2" and result["missing_required"]
    assert result["proposed_ids"]==[row["rule_id"]]
    assert op.post(api,json=body).status_code==409
    assert "advice" not in admin.get(url).json["run"]
    assert op.post(url+"/submit",json=dict(body,selected=result["proposed_ids"])).status_code==400


@pytest.mark.parametrize("affected",[False,True])
def test_standard_after_approval(tmp_path,affected):
    runner,admin,op,url,run=begin(tmp_path)
    all_ids=[r["rule_id"] for r in run["options"]]
    minimal=[r["rule_id"] for r in run["options"] if r["required"]]
    body=dict(candidate_sha256=run["candidate_sha256"],selected=minimal,reason="normal")
    for selection in [minimal+["injected"],all_ids+all_ids]:
        assert op.post(url+"/submit",json=dict(body,selected=selection)).status_code==400
    submitted=op.post(url+"/submit",json=body).json["run"]
    sha=submitted["candidate_sha256"]
    assert sha!=run["candidate_sha256"]
    assert op.post(url+"/approve",json=dict(body,candidate_sha256=sha)).status_code==403
    approve=dict(candidate_sha256=sha,selected=all_ids)
    assert admin.post(url+"/approve",json=approve).status_code==400
    assert admin.post(url+"/approve",json=dict(approve,reason="reload")).status_code==200
    result=admin.get(url).json["run"]
    assert result["phase"]=="awaiting_publish" and result["candidate_sha256"]!=sha
    assert admin.post(url+"/publish",json=dict(candidate_sha256=sha)).status_code==409
    assert admin.post("/api/standards",json=change(admin,"daily" if affected else "collect")).status_code==200
    response=admin.post(url+"/publish",json=dict(candidate_sha256=result["candidate_sha256"]))
    assert response.status_code==(403 if affected else 200)


def test_local_evidence_changes_suggestion():
    from gateguard.policy.engine import Policy
    options = pp.task_candidate("uci235","collect")["rules"]
    counts = {r["rule_id"]:0 for r in options}
    basis = dict(source="trial",counts=counts)
    local = Policy.learn_trial(options,basis)
    assert local[0]["risk"]=="medium" and local[-1]["decision"]=="omit"
    counts[options[-1]["rule_id"]] = 300
    assert Policy.learn_trial(options,basis)[-1]["decision"]=="grant"
    with pytest.raises(ValueError):
        Policy.learn_trial(options,dict(basis,source="history"))
    counts["probe"] = 1
    with pytest.raises(ValueError):
        Policy.learn_trial(options,basis)
