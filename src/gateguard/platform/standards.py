"""Versioned task policies. Only published data is used to start a trial."""
import json
from flask import request, abort
from .accounts import ADMIN, audit
from ..gateway import utc_now
from .power_policy import initial_standard, task_candidate, selected_candidate, validate_standard, catalog, DATASETS, TASKS


def init(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS standards(version TEXT PRIMARY KEY,payload TEXT NOT NULL)")
    initial = initial_standard()
    conn.execute("INSERT OR IGNORE INTO standards VALUES(?,?)", (initial["version"], json.dumps(dict(
        version=initial["version"], actor="system", reason="内置首版", created_at=utc_now(), standard=initial))))


def current(conn):
    return json.loads(conn.execute("SELECT payload FROM standards ORDER BY rowid DESC LIMIT 1").fetchone()[0])["standard"]


def compare(old,new):
    def index(s):
        return {(k,r["rule_id"]): r for k,rows in s["tasks"].items() for r in rows}
    a,b = index(old), index(new)
    return [f"{task} / {key} · {r['grade']} → {b[task,key]['grade']} · {b[task,key]['basis']}"
            for (task,key),r in a.items() if r != b[task,key]]


def dry_test(standard):
    # Deterministic in-memory preflight. No kernel program or target service runs here.
    validate_standard(standard)
    tested = 0
    for dataset in DATASETS:
        for task in TASKS:
            full = task_candidate(dataset,task,standard)["rules"]
            minimal = [r for r in full if r["required"]]
            for valid in [full,minimal]:
                selected_candidate(dataset,task,valid,standard)
                tested += 1
            for bad in [[dict(minimal[0],action="execute")], minimal + [dict(minimal[0],relative_path="unexpected")]]:
                try:
                    selected_candidate(dataset,task,bad,standard)
                except ValueError:
                    tested += 1
                else:
                    raise ValueError("权限校验测试失败")
    return tested


def register(app, transaction):
    @app.route("/api/standards",methods=["GET","POST"])
    def standards():
        with transaction() as (db,user):
            old = current(db)
            if request.method == "GET":
                versions = [json.loads(r[0]) for r in db.execute("SELECT payload FROM standards ORDER BY rowid DESC")]
                return dict(active=old,versions=versions,catalog=catalog())
            if user["role"] != ADMIN:
                abort(403,"仅允许超级管理员变更权限标准")
            data = request.get_json()
            if (not isinstance(data,dict) or set(data)!={"base","standard","publish","reason"}
                    or type(data["publish"]) is not bool or not isinstance(data["reason"],str)
                    or len(data["reason"])>500):
                abort(400,"请检查标准导入格式")
            if old["version"] != data["base"]:
                abort(409,"标准版本已变化，请重新预览")
            spec = data["standard"]
            try:
                tested = dry_test(spec)
            except ValueError as e:
                abort(400,str(e))
            version = spec["version"]
            if db.execute("SELECT 1 FROM standards WHERE version=?",(version,)).fetchone():
                abort(409,"版本已存在，恢复历史内容时请使用新版本号")
            changes = compare(old,spec)
            if data["publish"]:
                reason = data["reason"].strip()
                if not reason:
                    abort(400,"请填写变更原因")
                db.execute("INSERT INTO standards VALUES(?,?)",(version,json.dumps(dict(
                    version=version, actor=user["username"], reason=reason, created_at=utc_now(), standard=spec))))
                audit(db,user,"standard.publish",version+" · "+reason)
            return dict(version=version,changes=changes,tested=tested)
