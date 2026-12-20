"""Read-only advice. This module has no runner or approval interface."""
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
from threading import Lock
import time

from flask import abort, request

from .accounts import ADMIN, audit
from .power_policy import FILES, POLICY, candidate, STANDARD
from ..gateway import utc_now

MODELS = ("deepseek-flash", "deepseek-v4-pro")
SKILL = Path(__file__).with_name("review_skill") / "SKILL.md"
RISK = ("low", "medium", "high")
NAMES = {"config": "设备配置", "telemetry": "原始采样", "logs": "采集日志",
         "analysis": "分析摘要", "reports": "报告"}


GENERATION = SKILL.with_name("generation.md")


def draft_input(run):
    basis = run["basis"]
    if run.get("task"):
        # No account, run ID, file path, free-text policy notes or historical events.
        rows = [dict(id=i,rule_id=r["rule_id"],role=r["subject"],stage=r["stage"],
                     resource=r["resource_id"],action=r["action"],required=r["required"],
                     count=basis["counts"][r["rule_id"]])
                for i,r in enumerate(run["options"],1)]
        return dict(standard=STANDARD, task=run["task"], dataset=run["dataset"],
                    source="trial", requests=rows)
    rows = []
    for i, rule in enumerate(candidate(True)["rules"], 1):
        key = rule["rule_id"]
        rows.append(dict(id=i, rule_id=key, role=rule["subject"], stage=rule["stage"],
                         resource=rule["resource_id"], action=rule["action"],
                         required=i <= len(candidate()["rules"]), count=basis["counts"][key]))
    return dict(standard=STANDARD, source=basis["source"], requests=rows)


def validated(items, data, secret):
    if not isinstance(items, list):
        raise ValueError("items")
    rows = {r["id"]:r for r in data["requests"]}
    valid, seen = {}, set()
    for item in items:
        if not isinstance(item, dict) or type(item.get("id")) is not int:
            continue
        i = item["id"]
        if i in seen:
            valid.pop(i, None)
            continue
        seen.add(i)
        row = rows.get(i)
        if not row or set(item) != {"id","rule_id","count","risk","decision","reason","impact"}:
            continue
        if (item["rule_id"] != row["rule_id"] or type(item["count"]) is not int
                or item["count"] != row["count"] or item["risk"] not in RISK
                or item["decision"] not in ("grant", "omit")
                or (row["required"] and item["decision"] != "grant")
                or (not row["required"] and not row["count"] and item["decision"] == "grant")):
            continue
        if not all(isinstance(t, str) and 0 < len(t.strip()) <= len(t) <= 100
                   and t.isprintable() and secret not in t for t in (item["reason"],item["impact"])):
            continue
        if item["risk"] == "low" and (not row["count"] or (not row["required"] and item["decision"] == "grant")):
            item["risk"] = "medium"
        valid[i] = dict(item, suggestion=("建议授予" if item["decision"] == "grant" else "建议不授予")
                        + " · " + item["impact"])
    if not valid:
        raise ValueError("no verified suggestions")
    return [valid[i] for i in sorted(valid)]


def prepare(run):
    power = run["service"] == "power"
    allowed = {role: {key: [("read", "write")[bit]] for key, bit in rules.items()}
               for role, (rules, _) in POLICY.items() if power or role == "collector"}
    if not power:
        allowed["collector"]["telemetry"].append("read")
    rows = []
    for index, rule in enumerate(run["rules"], 1):
        role = rule.get("subject", "unknown" if power else "collector")
        runs = rule.get("runs", 0)
        evidence = "fixed" if power else ("repeated" if runs >= 2 else "single" if runs == 1 else "missing")
        key, action = rule["resource_id"], rule["action"]
        rows.append(dict(id=index, evidence=evidence, role=role if role in POLICY else "unknown",
                         resource=key if key in FILES and rule["relative_path"] == FILES[key] else "unknown",
                         action=action if action in ("read", "write") else "unknown"))
    return dict(allowed=allowed, requests=rows)


def local(run):
    if run.get("task") and not run.get("basis"):
        return []
    if run.get("task"):
        from ..policy.engine import Policy
        findings = Policy.learn_trial(run["options"],run["basis"])
        actual = {r["rule_id"]:r for r in run["rules"]}
        for base,finding in zip(run["options"],findings):
            r = actual.get(base["rule_id"])
            if r and r["action"] != base["action"]:
                finding.update(risk="high",reason="人工选择了基线以外的动作，无该动作的试跑证据",
                               suggestion="人工终审核实业务影响并记录调整依据")
            elif base["required"] and not r:
                finding.update(risk="high",reason="未授权必要动作，业务可能无法运行",
                               suggestion="人工核实并接受业务失败的可能性")
        return findings
    if run.get("basis"):
        rows = draft_input(run)["requests"]
        return [dict(id=r["id"], risk="medium" if not r["count"] or not r["required"] else "low",
                     reason=("启动" if r["stage"] == "init" else "运行") + " · 成功访问事件 " + str(r["count"]) + " 次",
                     suggestion=("必要权限" if r["count"] else "必要权限缺少记录，请核实") if r["required"]
                     else "可选 · 不授予时沿用启动配置") for r in rows[:len(run["rules"])]]
    data = prepare(run)
    results = []
    for row in data["requests"]:
        key, role, action = row["resource"], row["role"], row["action"]
        ok = action in data["allowed"].get(role, {}).get(key, [])
        what = ("读取" if action == "read" else "写入" if action == "write" else "操作") + NAMES.get(key, "未知文件")
        if not ok:
            risk, reason, tip = "high", "超出职责或无法确定对象", "驳回，核对角色、文件和动作"
        elif row["evidence"] in ("single", "missing"):
            reason = "仅在一次实验中观察到" if row["evidence"] == "single" else "缺少可归属到该动作的实验依据"
            risk, tip = "medium", "补采独立实验，核实是否为必要操作"
        else:
            reason = "符合固定实验权限" if row["evidence"] == "fixed" else "符合职责且有多次实验依据"
            risk, tip = "low", "确认业务需要后保留"
        results.append(dict(id=row["id"], risk=risk, reason=what + "，" + reason, suggestion=tip))
    return results


def call(config, data):
    skill = GENERATION if data.get("standard") == STANDARD else SKILL
    payload = dict(model=config["model"], stream=False, thinking={"type": "disabled"},
                   response_format={"type": "json_object"}, max_tokens=3000 if data.get("task") else 1800,
                   messages=[dict(role="system", content=skill.read_text(encoding="utf8")),
                             dict(role="user", content=json.dumps(data))])
    conn = http.client.HTTPSConnection("api.deepseek.com", timeout=18)
    try:
        conn.request("POST", "/chat/completions", json.dumps(payload),
                     {"Authorization": "Bearer " + config["key"], "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("provider unavailable")
        raw = response.read(65537)
        if len(raw) > 65536 or config["key"].encode() in raw:
            raise ValueError("invalid response")
        result = json.loads(raw)
        choice = result["choices"][0]
        if choice["finish_reason"] != "stop":
            raise ValueError("incomplete")
        items = json.loads(choice["message"]["content"])["items"]
        if skill == GENERATION:
            tokens = result.get("usage", {}).get("total_tokens")
            checked = validated(items, data, config["key"])
            usage = tokens if type(tokens) is int else None
            if data.get("task"):
                from .evaluation import raw_summary
                return checked, usage, raw_summary(items, data["requests"])
            return checked, usage
        if not isinstance(items, list) or len(items) != len(data["requests"]):
            raise ValueError("count")
        for idx, item in enumerate(sorted(items, key=lambda x: x["id"]), 1):
            if (set(item) != {"id", "risk", "reason", "suggestion"} or type(item["id"]) is not int
                    or item["id"] != idx or item["risk"] not in RISK):
                raise ValueError("format")
            for text in (item["reason"], item["suggestion"]):
                if (not isinstance(text, str) or not 1 <= len(text.strip()) <= len(text) <= 100
                        or not text.isprintable() or config["key"] in text):
                    raise ValueError("text")
        tokens = result.get("usage", {}).get("total_tokens")
        return sorted(items, key=lambda x: x["id"]), tokens if type(tokens) is int else None
    finally:
        conn.close()


def register(app, db_path, transaction, mode, save):
    path = db_path.parent / "deepseek.json"
    lock = Lock()

    def admin(user):
        if user["role"] != ADMIN:
            abort(403, "仅超级管理员可操作")

    def config():
        return json.loads(path.read_bytes()) if path.exists() else {"model": MODELS[0], "key": ""}

    @app.route("/api/advisor", methods=["GET", "POST"])
    def settings():
        with transaction() as (db, user):
            admin(user)
            cfg = config()
            if request.method == "POST":
                body = request.get_json()
                if body == {"clear": True}:
                    path.unlink(missing_ok=True)
                    cfg = config()
                else:
                    if (not isinstance(body, dict) or set(body) != {"key", "model"} or body["model"] not in MODELS
                            or not isinstance(body["key"], str) or not re.fullmatch(r"sk-[\w-]{12,180}", body["key"], re.ASCII)):
                        abort(400, "请检查模型与密钥格式")
                    cfg = body
                    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as temp:
                        json.dump(cfg, temp)
                    os.replace(temp.name, path)
                audit(db, user, "advisor.config", cfg["model"] if cfg["key"] else "clear")
            return dict(model=cfg["model"], configured=bool(cfg["key"]), models=list(MODELS))

    def read_run(db, run_id, body, user):
        row = db.execute("SELECT payload FROM experiments WHERE id=? AND mode=? AND active=1",
                         (run_id, mode)).fetchone()
        if not row:
            abort(409, "实验已结束或不存在")
        run = json.loads(row["payload"])
        if run["service"] == "power":
            if user["id"] != run["owner_id"] or user["role"] != "rooter" or "collector" not in user["services"]:
                abort(403, "仅申请运维员可以生成建议")
            if run.get("task"):
                from .standards import current
                key = run["task"]
                if current(db)["tasks"][key] != run["standard"]["tasks"][key]:
                    abort(409,"标准已更新，请重新试跑")
            if not run.get("basis") or run.get("advice"):
                abort(409, "缺少运行依据或本申请已有建议")
        else:
            admin(user)
            if user["id"] == run["owner_id"] or "collector" not in user["services"]:
                abort(403, "请由其他管理员复核")
        if (run["phase"] != ("awaiting_submit" if run["service"] == "power" else "awaiting_review") or run.get("pending") or not run["rules"]
                or body != {"candidate_sha256": run["candidate_sha256"]}):
            abort(409, "请刷新后核对候选权限")
        return run

    @app.post("/api/advisor/test")
    @app.post("/api/advisor/review/<run_id>")
    def consult(run_id=None):
        if not lock.acquire(False):
            abort(409, "模型正在处理其他请求")
        try:
            body = request.get_json()
            with transaction() as (db, user):
                if run_id:
                    run = read_run(db, run_id, body, user)
                else:
                    admin(user)
                cfg = config()
                if not cfg["key"]:
                    abort(409, "未配置密钥，可直接人工审核")
                if run_id:
                    data = draft_input(run) if run.get("basis") else prepare(run)
                else:
                    data = dict(allowed={"collector": {"config": ["read"]}},
                                requests=[dict(id=1, role="collector", resource="config", action="read", evidence="fixed")])
                audit(db, user, "advisor.request", run_id or "test")
            start = time.monotonic()
            try:
                items, tokens, *summary = call(cfg, data)
            except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError,
                    TypeError, AttributeError, RecursionError):
                abort(502, "模型不可用或回答格式异常，请检查配置或继续人工审核")
            result = dict(model=cfg["model"], ts=utc_now(), elapsed_ms=int((time.monotonic()-start)*1000),
                          tokens=tokens, items=items)
            if summary:
                result["raw_summary"] = summary[0]
            with transaction() as (db, actor):
                if not run_id:
                    admin(actor)
                if actor["id"] != user["id"] or cfg != config():
                    abort(409, "登录或配置已变化")
                if run_id:
                    run = read_run(db, run_id, body, actor)
                    if run.get("basis"):
                        result["skill_version"] = "generation-v2" if run.get("task") else "generation-v1"
                        if run.get("task"):
                            proposed = [i["rule_id"] for i in items if i["decision"]=="grant"]
                            result["proposed_ids"] = proposed
                            result["missing_required"] = [r["rule_id"] for r in run["options"]
                                                          if r["required"] and r["rule_id"] not in proposed]
                    if (draft_input(run) if run.get("basis") else prepare(run)) != data:
                        abort(409, "权限已变化")
                    result["sha256"] = run["candidate_sha256"]
                    run["advice"] = result
                    save(db, run)
                audit(db, actor, "advisor.result", (run_id or "test") + " " + cfg["model"])
            return result
        finally:
            lock.release()
