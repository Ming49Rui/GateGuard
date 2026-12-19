import pytest
from test_multi_approval import Jobs
from test_platform import setup
from gateguard.platform import power_policy as pp


def test_humans_choose_actions_and_omissions(tmp_path):
    jobs=Jobs()
    _,admin,op=setup(tmp_path,jobs)
    r=op.post("/api/runs",json=dict(service="power",dataset="synthetic",task="collect")).json["run"]
    url="/api/runs/"+r["id"]
    r=op.get(url).json["run"]
    ids=[x["rule_id"] for x in r["options"]]
    body=dict(candidate_sha256=r["candidate_sha256"],selected=ids,
              operations={ids[0]:"write"},reason="人工确认调整")
    assert op.post(url+"/submit",json=dict(body,operations={"unknown":"write"})).status_code==400
    assert op.post(url+"/submit",json=dict(body,operations={ids[0]:"execute"})).status_code==400
    submitted=op.post(url+"/submit",json=body)
    assert submitted.status_code==200,submitted.json
    r=submitted.json["run"]
    assert r["rules"][0]["action"]=="write" and r["warnings"]
    assert r["local_review"][0]["risk"]=="high"
    body["candidate_sha256"]=r["candidate_sha256"]
    reviewed=admin.post(url+"/approve",json=body)
    assert reviewed.status_code==200,reviewed.json
    sha=reviewed.json["run"]["candidate_sha256"]
    assert admin.post(url+"/publish",json=dict(candidate_sha256="a"*64)).status_code==409
    assert admin.post(url+"/publish",json=dict(candidate_sha256=sha)).status_code==200


def test_empty_selection_is_publishable(tmp_path):
    _,admin,op=setup(tmp_path,Jobs())
    r=op.post("/api/runs",json=dict(service="power",dataset="synthetic",task="collect")).json["run"]
    url="/api/runs/"+r["id"]
    r=op.get(url).json["run"]
    body=dict(candidate_sha256=r["candidate_sha256"],selected=[],reason="人工确认不授权")
    r=op.post(url+"/submit",json=body).json["run"]
    body["candidate_sha256"]=r["candidate_sha256"]
    result=admin.post(url+"/approve",json=body)
    assert result.status_code==200,result.json
    assert result.json["run"]["missing_required"] and result.json["run"]["rules"]==[]


def test_boundaries_still_validate_identity():
    full=pp.task_candidate("synthetic","collect")["rules"]
    altered=[dict(full[0],action="write")]
    assert pp.selected_candidate("synthetic","collect",altered)["rules"]==altered
    for bad in [dict(altered[0],relative_path="../../secret"),dict(altered[0],subject="other"),
                dict(altered[0],action="execute")]:
        with pytest.raises(ValueError):pp.selected_candidate("synthetic","collect",[bad])
