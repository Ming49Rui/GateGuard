import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
from gateguard.platform import advisor
from gateguard.platform.power_policy import candidate, resolve
from test_platform import Broker, setup


def basis():
    return dict(source="trial", counts={r["rule_id"]: 2 for r in candidate(True)["rules"]})


def answer(row):
    return dict(id=row["id"], rule_id=row["rule_id"], count=row["count"], risk="low",
                decision="grant", reason="业务依据", impact="业务影响")


@pytest.mark.parametrize("reload_config", [False, True])
def test_human_choice_survives_refresh(tmp_path, monkeypatch, reload_config):
    broker = Broker()
    broker.start_power = broker.start
    broker.data.update(candidate=candidate(), basis=basis())
    _, admin, op = setup(tmp_path, broker)
    url = "/api/runs/" + op.post("/api/runs", json={"service":"power"}).json["run"]["id"]
    body = dict(candidate_sha256=op.get(url).json["run"]["candidate_sha256"])
    api = "/api/advisor/review/" + url.split("/")[-1]
    admin.post("/api/advisor", json=dict(model=advisor.MODELS[0], key="sk-testing-not-real"))
    calls = []

    def fake(config, data):
        calls.append(data)
        assert not any(x in json.dumps(data) for x in ("device.json","operator","voltage_v","run_id"))
        return advisor.validated([answer(r) for r in data["requests"]], data, config["key"]), 50

    monkeypatch.setattr(advisor, "call", fake)
    assert admin.post(api,json=body).status_code == 403
    assert op.post(api,json=body).json["skill_version"] == "generation-v1"
    assert op.post(api,json=body).status_code == 409
    assert len(calls) == 1
    assert "advice" not in admin.get(url).json["run"]
    assert op.post(url+"/submit",json=dict(body,reload_config=1)).status_code == 400
    assert op.post(url+"/submit",json=dict(body,reload_config=reload_config,reason="配置")).status_code == 200
    selected = candidate(reload_config)
    for client in (admin,op):
        run = client.get(url).json["run"]
        assert run["rules"] == selected["rules"] and "advice" not in run
        assert resolve(run["candidate_sha256"]) is reload_config
    payload = dict(candidate_sha256=selected["sha256"])
    if reload_config:
        assert admin.post(url+"/approve",json=payload).status_code == 400
    assert admin.post(url+"/approve",json=dict(payload, reason="确认")).status_code == 200
    broker.data.update(phase="awaiting_publish",review=dict(payload, reviewer="chief",kind="human"),
                       allowed_actions=["publish","stop"],receipts=[dict(request_id="approve",status="completed",message="ok")])
    assert admin.post(url+"/publish",json=payload).status_code == 200


def test_partial_validation():
    data = advisor.draft_input({"basis":basis()})
    a,b,c,d = map(answer, data["requests"][:4])
    items = [a,b,b,dict(c,count=-1),dict(d,decision="omit"),dict(c,id=99)]
    assert [v["id"] for v in advisor.validated(items,data,"secret")] == [1]
    with pytest.raises(ValueError):
        advisor.validated([],data,"secret")
    with pytest.raises(ValueError):
        resolve("a"*64)


def test_history_not_admitted_for_new_tasks():
    from gateguard.platform.experiments import _task_draft
    from gateguard.platform.power_policy import initial_standard,task_candidate
    run=dict(task="collect",dataset="uci235",standard=initial_standard())
    with pytest.raises(ValueError):
        _task_draft(run,task_candidate("uci235","collect"),dict(source="history",counts={}))


@pytest.mark.parametrize("cached", [False, True])
def test_real_config_reads(tmp_path, monkeypatch, cached):
    from gateguard import power
    from gateguard.gateway import Gateway
    root = tmp_path/"run"
    source = Path(__file__).resolve().parents[1]/"data/inputs/pwr-n2-holdout-001/readings.jsonl"
    rows = [json.loads(v) for v in source.read_bytes().splitlines()[:2]]
    gateway = Gateway(root)
    gateway.prepare_layout()
    cfg = gateway.load_config()
    cfg["devices"] = [dict(device_id=f"meter-{i:02d}", bus="modbus-tcp", address=i) for i in (1,2)]
    cfg["poll_order"] = [r["device_id"] for r in rows]
    gateway.config_path.write_text(json.dumps(cfg))
    reads = []
    load = Gateway.load_config

    def tracked(self):
        reads.append(1)
        return load(self)

    monkeypatch.setattr(Gateway, "load_config", tracked)
    monkeypatch.setenv("GG_CACHE_CONFIG", str(int(cached)))
    commands = iter(["2", "finish"])
    monkeypatch.setattr("builtins.input", lambda: next(commands))
    with power.simulator(rows) as port:
        power.worker("collector",root,port,2,True)
    assert len(reads) == (1 if cached else 3)
    assert len((root/"telemetry/readings.jsonl").read_bytes().splitlines()) == 2


def test_generation_envelope(monkeypatch):
    data = advisor.draft_input({"basis":basis()})
    class Mock:
        status = 200

        def __init__(self, host, timeout):
            assert host == "api.deepseek.com"

        def request(self, method, path, payload, headers):
            system, prompt = json.loads(payload)["messages"]
            assert system["content"] == advisor.GENERATION.read_text(encoding="utf8")
            assert json.loads(prompt["content"]) == data

        def getresponse(self):
            return self

        def read(self, n):
            content = json.dumps(dict(items=[answer(data["requests"][-1])]))
            return json.dumps(dict(choices=[dict(finish_reason="stop",message=dict(content=content))])).encode()

        def close(self):
            pass

    monkeypatch.setattr(advisor.http.client, "HTTPSConnection", Mock)
    items, _ = advisor.call(dict(key="sk-not-a-secret",model=advisor.MODELS[0]),data)
    assert len(items) == 1 and items[0]["risk"] == "medium"


def test_runner_binds_approved_selection():
    from gateguard.platform.runner import Runner
    from types import SimpleNamespace
    from io import BytesIO
    stream = BytesIO()
    runner = SimpleNamespace(uses_guard=True,child=SimpleNamespace(stdin=stream))
    status = dict(allowed_actions=["approve"],candidate=candidate())
    Runner._command(runner,status,"approve","chief",candidate(True)["sha256"])
    assert json.loads(stream.getvalue()[8:])["candidate_sha256"] == candidate(True)["sha256"]
    with pytest.raises(ValueError):
        Runner._command(runner,status,"approve","chief","a"*64)
    status.update(allowed_actions=["publish"],candidate=candidate(True))
    with pytest.raises(ValueError):
        Runner._command(runner,status,"publish","chief",candidate()["sha256"])
