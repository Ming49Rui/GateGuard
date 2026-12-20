from gateguard.platform import advisor
from gateguard.platform.evaluation import examples, raw_summary, score
from test_dynamic_tasks import begin


def test_fixed_replay_and_missing_permission():
    daily, collect, diagnose = examples()
    assert daily["local"]["total"] == 93 and daily["checked"]["total"] == 100
    assert daily["checked"]["rates"][2] is None
    assert collect["local"] == collect["checked"]
    assert diagnose["checked"]["missing"] == 1
    assert diagnose["checked"]["total"] < diagnose["local"]["total"]
    assert diagnose["human"]["total"] == 100
    assert daily["raw"]["process"] == daily["checked"]["process"] == 90
    assert daily["local"]["process"] == 83.7
    assert daily["human"]["process"] == 100
    assert daily["raw"]["total"] == daily["human"]["total"]


def test_wrong_manual_action_is_one_edit():
    options = [dict(rule_id="config", required=True, action="read")]
    result = score(options, {"config": dict(decision="grant", action="write")})
    assert result["extra"] == result["missing"] == result["edits"] == 1
    assert result["total"] == 0
    wrong = score(options, {"config": dict(decision="grant", action="write")}, approved=True)
    assert wrong["process"] == 10 and wrong["points"] == 0


def test_empty_and_high_risk():
    options = [dict(rule_id="read", required=True, action="read"),
               dict(rule_id="refresh", required=False, action="read")]
    assert score(options, {})["total"] == 6.2
    safe = {"read": {"decision": "grant"}}
    assert score(options, safe, ["refresh"])["total"] == 80
    safe["refresh"] = dict(decision="omit", risk="high")
    assert score(options, safe, ["refresh"])["total"] == 100


def test_evaluation_visibility_and_raw_filter(tmp_path, monkeypatch):
    runner, admin, op, url, run = begin(tmp_path)
    runner.data.update(phase="prepared")
    op.get(url)
    api = "/api/evaluations"
    assert not op.get(api).json["reports"]

    def fake(cfg, data):
        rows = data["requests"]
        items = [dict(id=r["id"], rule_id=r["rule_id"], count=r["count"], risk="medium",
                      decision="grant", reason="需要", impact="失败") for r in rows]
        items[-1]["reason"] = "untrusted" * 30
        items.append(dict(id=999, rule_id="secret-unknown"))
        return advisor.validated(items, data, cfg["key"]), 42, raw_summary(items, rows)

    monkeypatch.setattr(advisor, "call", fake)
    admin.post("/api/advisor", json=dict(model=advisor.MODELS[0], key="sk-test-no-connection"))
    body = dict(candidate_sha256=run["candidate_sha256"])
    assert op.post("/api/advisor/review/"+run["id"], json=body).status_code == 200
    result = op.get(api).json["reports"][0]
    assert result["human"] is None
    assert result["returned"] == 9 and result["valid"] == 7
    assert result["raw"]["extra"] == 1 and result["checked"]["extra"] == 0
    assert "untrusted" not in str(result) and "secret-unknown" not in str(result)
    assert not admin.get(api).json["reports"]
    selected = [r["rule_id"] for r in run["options"] if r["required"]]
    assert op.post(url+"/submit", json=dict(body, selected=selected, reason="核对")).status_code == 200
    assert not admin.get(api).json["reports"] and not op.get(api).json["reports"]
    sha = admin.get(url).json["run"]["candidate_sha256"]
    assert admin.post(url+"/reject", json=dict(candidate_sha256=sha, reason="退回")).status_code == 200
    assert admin.get(api).json["reports"][0]["raw"] == result["raw"]
    assert admin.get(api).json["reports"][0]["human"] is None
