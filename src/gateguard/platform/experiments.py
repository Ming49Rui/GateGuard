"""Durable experiment hand-off between an applicant, another reviewer and the runner."""
from __future__ import annotations

from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import uuid

from flask import abort, request

from ..contracts.dataset import business_permission
from ..contracts.io import digest
from ..gateway import utc_now
from .power_policy import candidate as power_candidate
from . import advisor
from .accounts import ADMIN, audit, connect, current_user
from .runner import review_kind

END = {"failed", "interrupted", "stopped", "completed", "rejected"}
LABEL = {
    "start": "创建实验", "submit": "提交审批", "approve": "审核通过", "reject": "驳回申请",
    "publish": "发布策略", "sample": "立即采样", "attack_config": "验证配置保护",
    "recover": "执行隔离实验恢复", "stop": "停止实验",
}


def _points(rows):
    return [{"ts": r.get("source_time", r.get("ts")), "voltage_v": r["voltage_v"],
             "current_a": r["current_a"]} for r in rows[-60:]
            if r.get("voltage_v") is not None and r.get("current_a") is not None]


def _rules(candidate):
    """Reject out-of-scope permissions before displaying anything as approvable."""
    path = Path(__file__).resolve().parents[3] / "schemas/specs/collector-v2/specs/business_spec.json"
    business = json.loads(path.read_bytes())
    rows = []
    if business["approval"]["status"] != "approved":
        raise ValueError("职责表尚未批准")
    for rule in candidate["rules"]:
        obj = rule["resource"]
        res, name = obj["resource_id"], obj["relative_path"]
        if obj["match"] != "exact" or not rule["sources"] or rule["effect"] != "allow":
            raise ValueError("无来源或非精确规则")
        for action in rule["actions"]:
            if (rule["subject_id"] != "collector" or action not in ("read", "write")
                    or business_permission(business, "collector", res, name, action) != "allow"):
                raise ValueError("权限超出采集服务职责")
            sources = [s for s in rule["sources"] if s.get("operation") == action or
                       ("operation" not in s and len(rule["actions"]) == 1)]
            runs = len({s["run_id"] for s in sources if isinstance(s.get("run_id"), str) and s["run_id"]})
            rows.append({"resource_id": res, "relative_path": name, "action": action,
                         "runs": runs, "observations": len(sources),
                         "advice": f"采集 · {len(sources)} 条动作依据 · {runs} 次实验"})
    if not rows:
        raise ValueError("没有候选规则")
    return rows


def _event(run, action, detail):
    run["events"].append({"ts": utc_now(), "action": action, "detail": detail})
    run["message"] = detail


def _candidate(run, data):
    sha = data.get("sha256", "")
    if not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("候选摘要格式错误")
    if sha != run["candidate_sha256"]:
        run.pop("advice", None)
        if run.get("service") == "power":
            if data != power_candidate():
                raise ValueError("三服务权限不匹配")
            rules = data["rules"]
        else:
            rules = _rules(data)
        run.update(candidate_sha256=sha, rules=rules, phase="awaiting_submit",
                   reviewer=None, publisher=None, reason=None, approved_sha="", pending=None)
        _event(run, "候选就绪", "请核对规则后提交，其他管理员将负责审批。")


def _refresh(run, runner):
    """Derive visible state from the latest reply. Never infer publication from a queued command."""
    if run["mode"] != "linux" or run["phase"] in END:
        return
    run.update(protection=False, available=[])
    try:
        status = runner.status(run["id"])
    except (ValueError, OSError):
        run["message"] = "防护服务连接中断，无法确认实验状态。"
        return
    runtime = status.get("runtime") or {}
    run["available"] = status["allowed_actions"]
    run["telemetry"] = _points(status.get("telemetry", []))
    run["counts"] = status.get("counts", {})
    if status.get("recovery_summary"):
        run["recovery"] = status["recovery_summary"]
    if run["service"] == "power":
        run["stages"] = status.get("stages", [])
        if status.get("initial_epoch"):
            run.update(initial_epoch=status["initial_epoch"], guard_epoch=status["guard_epoch"])
        if run.get("dataset") == "uci235":
            run["demand"] = status.get("demand")
            run["telemetry"] = [dict(ts=r["source_time"], voltage_v=r["voltage_v"],
                                     current_a=r["current_a"], active_power_kw=r["active_power_kw"])
                                for r in status.get("telemetry", []) if r.get("source_type") == "public_replay"]
        run["message"] = status.get("error") or runtime.get("message", "")
    run["session_id"] = status.get("session_id")
    phase = status["phase"]
    pending = run.get("pending")
    if pending:
        receipt = next((r for r in reversed(status.get("receipts", [])) if r["request_id"] == pending["id"]), None)
        if receipt and receipt["status"] in ("completed", "rejected"):
            run["pending"] = None
            if receipt["status"] == "rejected":
                _event(run, "操作失败", receipt["message"])
                if pending["action"] == "approve":
                    run["reviewer"] = None
                if pending["action"] == "publish":
                    run["phase"] = "awaiting_publish"
                    run["publisher"] = None
            else:
                _event(run, LABEL[pending["action"]], receipt["message"])
                if pending["action"] == "publish":
                    run["installed"] = True
    if status.get("guard_failure"):
        run.update(guard_failure=True, available=[], protection=False,
                   message=status.get("error") or runtime["message"])
        if not status.get("finished"):
            return
    if status.get("finished"):
        if phase == "stopped" and run.get("rejected"):
            phase = "rejected"
        run.update(phase=phase if phase in END else "failed", pending=None)
        _event(run, "结束", status.get("error") or runtime.get("message") or "本次实验已结束")
        return
    if not runtime.get("fresh"):
        run.update(available=[a for a in run["available"] if a == "stop"],
                   message=runtime.get("message") or "等待 Linux 实验状态")
        return
    if phase == "awaiting_review" and status.get("candidate"):
        try:
            _candidate(run, status["candidate"])
        except (KeyError, ValueError, TypeError):
            run.update(phase="collecting", candidate_sha256="", rules=[], available=["stop"],
                       message="候选未通过本地权限上限检查，请停止实验。")
            return
    elif phase == "awaiting_publish" and run.get("reviewer"):
        review = status.get("review") or {}
        if (review.get("candidate_sha256") == run["candidate_sha256"] and
                review.get("reviewer") == run["reviewer"] and review.get("kind") == review_kind(run["reviewer"])):
            run.update(phase="awaiting_publish", approved_sha=run["candidate_sha256"])
        else:
            run.update(available=["stop"], message="审核回执与本次申请不符，请停止实验。")
            return
    elif phase in ("testing", "recovering", "finishing"):
        run["phase"] = phase if phase != "finishing" else "publishing"
    elif phase in ("monitoring", "awaiting_recovery"):
        run["phase"] = phase
    elif not run["candidate_sha256"]:
        run["phase"] = "collecting"
    run["protection"] = bool(runtime.get("active") and runtime.get("mode") == "enforcing" and run["installed"])
    if run["phase"] not in ("awaiting_submit", "awaiting_review"):
        run["message"] = runtime.get("message") or run["message"]


def _actions(run, user):
    phase = run["phase"]
    if phase in END or "collector" not in user["services"]:
        return []
    admin = user["role"] == ADMIN
    owner = user["id"] == run["owner_id"]
    linux = run["mode"] == "linux"
    actions = []
    if not run.get("pending"):
        if phase == "awaiting_submit" and owner:
            actions = ["submit"]
        if phase == "awaiting_review" and admin and not owner:
            actions = ["approve", "reject"]
        if (phase == "awaiting_publish" and admin and not owner and run["approved_sha"]
                and run["approved_sha"] == run["candidate_sha256"]):
            actions = ["publish"]
        if phase == "awaiting_recovery" and admin and run["protection"]:
            actions = ["recover"]
        if phase == "monitoring" and run["protection"]:
            actions = ["sample"] + (["attack_config"] if admin else [])
    if owner or admin:
        actions.append("stop")
    if linux:
        actions = [a for a in actions if ("approve" if a == "submit" else a) in run["available"]]
    return actions


def _reviewers(conn, owner_id):
    return [row["username"] for row in conn.execute(
        "SELECT username,services FROM users WHERE role=? AND status='active' AND id<>? ORDER BY username",
        (ADMIN, owner_id)) if "collector" in json.loads(row["services"])]


def _start_block(conn, user):
    if "collector" not in user["services"]:
        return "未分配采集服务"
    if not _reviewers(conn, user["id"]):
        if user["role"] == ADMIN:
            return "没有其他可审核的超级管理员。请使用已授权的运维员账号发起实验，再用当前账号审核。"
        return "暂无可审核的超级管理员，请联系管理员。"
    return ""


def _view(conn, run, user):
    waiting = run["phase"] == "awaiting_review"
    return {**{k:v for k,v in run.items() if k not in ("owner_id", "pending", "available", "approved_sha")},
            "pending_action": (run.get("pending") or {}).get("action"),
            "eligible_reviewers": _reviewers(conn, run["owner_id"]) if waiting else [],
            "local_review": advisor.local(run), "allowed_actions": _actions(run, user)}


def _save(db, run):
    run["updated_at"] = utc_now()
    db.execute("INSERT INTO experiments(id,mode,active,payload) VALUES(?,?,?,?) "
               "ON CONFLICT(id) DO UPDATE SET active=excluded.active, payload=excluded.payload",
               (run["id"], run["mode"], run["phase"] not in END, json.dumps(run, ensure_ascii=False)))


def register_experiments(app, db_path, runner=None):
    mode = "linux" if runner else "offline"
    with closing(connect(db_path)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS experiments(
            id TEXT PRIMARY KEY, mode TEXT NOT NULL, active INTEGER NOT NULL, payload TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS single_active ON experiments(mode) WHERE active=1;
        """)

    @contextmanager
    def transaction():
        with closing(connect(db_path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            user = current_user(conn)
            if not user:
                abort(401, "请重新登录")
            yield conn, user

    advisor.register(app, db_path, transaction, mode, _save)

    def load(conn, row):
        run = json.loads(row["payload"])
        if row["active"] and run["mode"] == "linux":
            before = run.copy()
            _refresh(run, runner)
            if run != before:
                _save(conn, run)
        return run

    @app.get("/api/runs")
    @app.get("/api/runs/<run_id>")
    def list_runs(run_id=None):
        with transaction() as (conn, user):
            runs = []
            if "collector" in user["services"]:
                rows = conn.execute("SELECT active,payload FROM experiments WHERE mode=? "
                                    "AND (? IS NULL OR id=?) ORDER BY rowid DESC", (mode, run_id, run_id)).fetchall()
                runs = [_view(conn, load(conn, row), user) for row in rows]
            if run_id:
                if not runs:
                    abort(404, "找不到实验")
                return {"run": runs[0]}
            return {"runs": runs, "mode": mode, "viewer_id": user["id"], "start_block": _start_block(conn, user)}

    @app.post("/api/runs")
    def start():
        body = request.get_json(silent=True)
        public = body == {"service":"power", "dataset":"uci235"}
        power = (public or body == {"service": "power"}) and runner is not None
        if body != {} and not power:
            abort(400, "只能启动已登记的采集服务")
        with transaction() as (conn, user):
            if "collector" not in user["services"]:
                abort(403, "未分配采集服务")
            row = conn.execute("SELECT active,payload FROM experiments WHERE mode=? AND active=1", (mode,)).fetchone()
            if row and load(conn, row)["phase"] not in END:
                abort(409, "已有实验正在运行，请先结束当前实验")
            block = _start_block(conn, user)
            if block:
                abort(409, block)
            now = utc_now()
            run = dict(id=uuid.uuid4().hex, owner_id=user["id"], applicant=user["username"],
                       service="collector", mode=mode, phase="starting", created_at=now,
                       candidate_sha256="", approved_sha="", rules=[], reviewer=None, publisher=None,
                       reason=None, telemetry=[], events=[], protection=False, installed=False, available=[])
            if power:
                run["service"] = "power"
                if public:
                    run["dataset"] = "uci235"
            _event(run, "开始", user["username"] + (" 创建三服务实验" if power else " 创建采集实验"))
            try:
                if runner:
                    start_run = runner.start_public if public else runner.start_power if power else runner.start
                    run["available"] = start_run(run["id"])["allowed_actions"]
                else:
                    from ..demo import create_demo
                    folder = db_path.parent / "offline" / run["id"]
                    demo = create_demo(folder)
                    profile = Path(demo["profile"]).read_bytes()
                    _candidate(run, {**json.loads(profile), "sha256": digest(profile)})
                    run["telemetry"] = _points(json.loads((folder / "run/telemetry-preview.json").read_bytes()))
            except (ValueError, OSError) as exc:
                app.logger.warning("Cannot start experiment: %s", exc)
                abort(503, "启动失败，请检查运行服务和实验目录")
            _save(conn, run)
            audit(conn, user, "start", f"{mode} · {run['id']}")
            return {"run": _view(conn, run, user)}, 201

    @app.post("/api/runs/<run_id>/<action>")
    def operate(run_id, action):
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"candidate_sha256", "reason"}:
            abort(400, "操作参数无效")
        reason = body.get("reason") or ""
        if not isinstance(reason, str) or len(reason) > 500 or (action == "reject" and not reason.strip()):
            abort(400, "请填写有效的处理意见（最多 500 字）")
        with transaction() as (conn, user):
            row = conn.execute("SELECT active,payload FROM experiments WHERE id=? AND mode=?", (run_id, mode)).fetchone()
            if not row or "collector" not in user["services"]:
                abort(404, "找不到实验")
            run = load(conn, row)
            if action not in _actions(run, user):
                abort(403, "当前身份或实验阶段不允许此操作")
            if action in ("submit","approve","publish","reject"):
                sha = run["candidate_sha256"]
                if not sha or body.get("candidate_sha256") != sha:
                    abort(409, "候选规则版本已变化，请刷新")
                if not runner:
                    raw = (db_path.parent / "offline" / run_id / "profile.json").read_bytes()
                    if digest(raw) != sha or run["rules"] != _rules(json.loads(raw)):
                        abort(409, "候选文件已变化，请重新创建实验")
            if action == "submit":
                if not _reviewers(conn, run["owner_id"]):
                    abort(409, "没有其他可审核的超级管理员，请先安排审核人或结束实验后改用运维员发起。")
                run.update(phase="awaiting_review", reason=reason.strip())
            elif action in ("approve","reject"):
                run.update(reviewer=user["username"], reason=reason.strip(), review_kind=review_kind(user["username"]))
                if not runner:
                    run.update(phase="awaiting_publish" if action == "approve" else "rejected", approved_sha=sha)
                elif action == "reject":
                    run["rejected"] = True
            elif action == "publish":
                run.update(publisher=user["username"], phase="publishing" if runner else "completed")
            elif action == "stop" and not runner:
                run["phase"] = "stopped"
            label = LABEL[action]
            if runner and action != "submit":
                try:
                    result = runner.command(run_id, action, user["username"], run["candidate_sha256"])
                except (ValueError, OSError):
                    abort(409, "运行服务未接受请求，请刷新实验状态")
                run.update(pending={"id":result["request_id"], "action":action},
                           available=result["allowed_actions"])
                label += "（等待回执）"
            if not runner and action == "publish":
                label = "完成模拟发布，未安装内核策略"
            detail = user["username"] + " · " + label + ((" · " + reason.strip()) if reason.strip() else "")
            _event(run, action, detail)
            _save(conn, run)
            audit(conn, user, action, f"{mode} · {run_id} · {run['candidate_sha256']} · {detail}")
            return {"run": _view(conn, run, user)}
