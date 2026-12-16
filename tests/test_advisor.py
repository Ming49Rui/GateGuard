import json
import os

import pytest

from gateguard.platform import advisor
from test_platform import setup, start


@pytest.mark.parametrize("role,key,action,risk", [
    ("collector","config","read","low"), ("collector","config","write","high"),
    ("analyzer","telemetry","read","low"), ("analyzer","telemetry","write","high"),
    ("reporter","telemetry","read","high"), ("reporter","reports","write","low"),
])
def test_local(role, key, action, risk):
    run = {"service":"power","rules":[dict(subject=role,resource_id=key,action=action,
                                           relative_path=advisor.FILES[key])]}
    assert advisor.local(run)[0]["risk"] == risk


def test_advice_only(tmp_path, monkeypatch):
    _, admin, operator = setup(tmp_path)
    url = "/api/advisor"
    secret = "sk-fake-credential-only"
    cfg = dict(model=advisor.MODELS[0], key=secret)
    assert operator.get(url).status_code == 403
    assert operator.post(url,json=cfg).status_code == 403
    assert admin.post(url+"/test",json={}).status_code == 409
    assert admin.post(url,json=cfg).json["configured"]
    assert secret not in admin.get(url).text
    if os.name == "posix":
        assert (tmp_path/"deepseek.json").stat().st_mode & 0o777 == 0o600
    path, body = start(operator)
    operator.post(path+"/submit",json=body)
    review = url+"/review/"+path.split("/")[-1]
    assert operator.post(review,json=body).status_code == 403
    assert admin.post(review,json={}).status_code == 409

    class Mock:
        status = 200
        bad = False
        def __init__(self, host, timeout):
            assert host == "api.deepseek.com"
        def request(self, method, endpoint, payload, headers):
            assert endpoint == "/chat/completions" and headers["Authorization"] == "Bearer "+secret
            data = json.loads(json.loads(payload)["messages"][1]["content"])
            assert all(x not in payload for x in (secret,"operator","device.json","voltage_v","record_id"))
            self.items = [dict(id=r["id"], risk="low", reason="符合职责", suggestion="保留")
                          for r in data["requests"]]
        def getresponse(self):
            return self
        def read(self, n):
            content = json.dumps({"items": [] if self.bad else self.items})
            return json.dumps({"choices":[dict(finish_reason="stop",message=dict(content=content))]}).encode()
        def close(self):
            pass

    monkeypatch.setattr(advisor.http.client,"HTTPSConnection",Mock)
    assert admin.post(url+"/test",json={}).status_code == 200
    before = admin.get(path).json["run"]
    assert admin.post(review,json=body).status_code == 200
    after = admin.get(path).json["run"]
    assert after["advice"]["sha256"] == body["candidate_sha256"]
    for field in ("rules","phase","allowed_actions","reviewer","publisher"):
        assert before[field] == after[field]
    Mock.bad = True
    assert admin.post(review,json=body).status_code == 502
    Mock.status = 429
    assert admin.post(review,json=body).status_code == 502
    assert admin.post(path+"/approve",json=body).status_code == 200
    assert admin.post(review,json=body).status_code == 409
    assert secret not in admin.get("/api/audit").text
    assert not admin.post(url,json={"clear": True}).json["configured"]
