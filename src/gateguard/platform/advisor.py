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
from .power_policy import FILES, POLICY
from ..gateway import utc_now

MODELS = ("deepseek-flash", "deepseek-v4-pro")
SKILL = Path(__file__).with_name("review_skill") / "SKILL.md"
RISK = ("low", "medium", "high")
NAMES = {"config": "设备配置", "telemetry": "原始采样", "logs": "采集日志",
         "analysis": "分析摘要", "reports": "报告"}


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
    payload = dict(model=config["model"], stream=False, thinking={"type": "disabled"},
                   response_format={"type": "json_object"}, max_tokens=1800,
                   messages=[dict(role="system", content=SKILL.read_text(encoding="utf8")),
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

    def read_run(db, run_id, body):
        row = db.execute("SELECT payload FROM experiments WHERE id=? AND mode=? AND active=1",
                         (run_id, mode)).fetchone()
        if not row:
            abort(409, "实验已结束或不存在")
        run = json.loads(row["payload"])
        if (run["phase"] != "awaiting_review" or run.get("pending") or not run["rules"]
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
                admin(user)
                cfg = config()
                if not cfg["key"]:
                    abort(409, "未配置密钥，可直接人工审核")
                if run_id:
                    run = read_run(db, run_id, body)
                    if user["id"] == run["owner_id"] or "collector" not in user["services"]:
                        abort(403, "请由其他管理员复核")
                    data = prepare(run)
                else:
                    data = dict(allowed={"collector": {"config": ["read"]}},
                                requests=[dict(id=1, role="collector", resource="config", action="read", evidence="fixed")])
                audit(db, user, "advisor.request", run_id or "test")
            start = time.monotonic()
            try:
                items, tokens = call(cfg, data)
            except (OSError, http.client.HTTPException, ValueError, KeyError, IndexError,
                    TypeError, AttributeError, RecursionError):
                abort(502, "模型不可用或回答格式异常，请检查配置或继续人工审核")
            result = dict(model=cfg["model"], ts=utc_now(), elapsed_ms=int((time.monotonic()-start)*1000),
                          tokens=tokens, items=items)
            with transaction() as (db, actor):
                admin(actor)
                if actor["id"] != user["id"] or cfg != config():
                    abort(409, "登录或配置已变化")
                if run_id:
                    run = read_run(db, run_id, body)
                    if prepare(run) != data:
                        abort(409, "权限已变化")
                    result["sha256"] = run["candidate_sha256"]
                    run["advice"] = result
                    save(db, run)
                audit(db, actor, "advisor.result", (run_id or "test") + " " + cfg["model"])
            return result
        finally:
            lock.release()
