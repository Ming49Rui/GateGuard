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
from .power_policy import candidate as power_candidate, valid_counts
from . import advisor, standards, power_policy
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


def _task_draft(run, data, basis):
    spec = run["standard"]
    expected = power_policy.task_candidate(run["dataset"],run["task"],spec)
    if data != expected or not isinstance(basis,dict) or basis.get("source")!="trial":
        raise ValueError("本次试跑依据不匹配")
    rules = expected["rules"]
    from ..policy.engine import Policy
    learned = Policy.learn_trial(rules,basis)
    local_ids = [item["rule_id"] for item in learned if item["decision"]=="grant"]
    if run.get("basis") == basis and run["candidate_sha256"]:
        return
    run.pop("advice",None)
    run.update(options=rules,rules=rules,basis=basis,local_ids=local_ids,phase="awaiting_submit",
               candidate_sha256=expected["sha256"],reviewer=None,publisher=None,
               approved_sha="",reason=None,pending=None)
    _event(run,"试跑完成","请根据本次采集记录决定实际申请的权限。")


def apply_choice(run, selected, reason, action, operations=None):
    if not isinstance(selected,list) or not all(isinstance(i,str) for i in selected):
        abort(400,"请逐项确认权限")
    operations = {} if operations is None else operations
    if (not isinstance(operations,dict) or not set(operations)<=set(selected)
            or any(v not in ("read","write") for v in operations.values())):
        abort(400,"无效的人工授权动作")
    rules = [dict(r,action=operations.get(r["rule_id"],r["action"]))
             for r in run["options"] if r["rule_id"] in selected]
    if len(rules)!=len(selected):
        abort(400,"未知或重复的权限")
    try:
        bundle = power_policy.selected_candidate(run["dataset"],run["task"],rules,run["standard"])
    except ValueError as e:
        abort(400,str(e))
    if not reason.strip() and (any(not r["required"] or not run["basis"]["counts"][r["rule_id"]] for r in rules)
            or any(r["required"] and r not in rules for r in run["options"])
            or (action=="approve" and rules!=run["rules"]) or (action=="submit" and not run.get("advice"))):
        abort(400,"请补充本次人工核实或调整依据")
    run.update(rules=rules,candidate_sha256=bundle["sha256"],
               warnings=power_policy.choice_warnings(run["options"],rules),
               missing_required=[r["rule_id"] for r in run["options"] if r["required"] and r not in rules])
    if action=="submit":
        run.update(submission_note=reason.strip(),submitted_rules=rules)


def _candidate(run, data, basis=None):
    if run.get("task"):
        return _task_draft(run,data,basis)
    if run["service"] == "power":
        if (data != power_candidate() or not isinstance(basis, dict)
                or basis.get("source") not in ("trial", "history") or not valid_counts(basis.get("counts"))):
            raise ValueError("三服务运行依据或权限上限不匹配")
        if run.get("basis") == basis and run.get("candidate_sha256"):
            return
        run["basis"] = basis
        run["candidate_sha256"] = ""
        data = power_candidate(True)  # all choices for initial review, not the approved policy
    sha = data.get("sha256", "")
    if not re.fullmatch("[0-9a-f]{64}", sha):
        raise ValueError("候选摘要格式错误")
    if sha != run["candidate_sha256"]:
        run.pop("advice", None)
        if run.get("service") == "power":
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
    if run.get("detached") or run["phase"] in ("queued","queued_publish"):
        return
    run.update(protection=False, available=[])
    try:
        status = runner.status(run["id"])
    except (ValueError, OSError):
        run["message"] = "防护服务连接中断，无法确认实验状态。"
        return
    if status["phase"] == "prepared":
        _task_draft(run,status["candidate"],status["basis"])
        run.update(detached=True,available=[])
        return
    runtime = status.get("runtime") or {}
    run["available"] = status["allowed_actions"]
    run["telemetry"] = _points(status.get("telemetry", []))
    run["counts"] = status.get("counts", {})
    if status.get("recovery_summary"):
        run["recovery"] = status["recovery_summary"]
    if run["service"] == "power":
        run["stages"] = status.get("stages", [])
        if run.get("task"):
            run["diagnostic"] = status.get("diagnostic")
            run["telemetry"] = status.get("telemetry",[])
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
            _candidate(run, status["candidate"], status.get("basis"))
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
    if run.get("standard_notice") and phase in ("queued","queued_publish","awaiting_submit","awaiting_review","awaiting_publish"):
        return [a for a in actions if a=="stop"]
    if linux and not run.get("detached") and phase not in ("queued","queued_publish"):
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
    hidden = {"owner_id", "pending", "available", "approved_sha"}
    if run["service"] == "power" and (user["id"] != run["owner_id"] or run["phase"] != "awaiting_submit"):
        hidden.add("advice")
    return {**{k:v for k,v in run.items() if k not in hidden},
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
        DROP INDEX IF EXISTS single_active;
        """)

    @contextmanager
    def transaction():
        with closing(connect(db_path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            user = current_user(conn)
            if not user:
                abort(401, "请重新登录")
            yield conn, user

    with closing(connect(db_path)) as db, db:
        standards.init(db)
    standards.register(app,transaction)
    advisor.register(app, db_path, transaction, mode, _save)

    def load(conn, row):
        run = json.loads(row["payload"])
        if row["active"] and run["mode"] == "linux":
            before = run.copy()
            _refresh(run, runner)
            if run.get("task"):
                spec = standards.current(conn)
                if spec["tasks"][run["task"]] != run["standard"]["tasks"][run["task"]]:
                    run["standard_notice"] = "标准已变化，请结束后重新试跑。运行中实验仍按原版本执行。"
                    if run["phase"] in ("awaiting_submit","awaiting_review","awaiting_publish"):
                        run["available"] = ["stop"]
                else:
                    run.pop("standard_notice",None)
            if run != before:
                _save(conn, run)
        return run

    def pump(conn):
        if not callable(getattr(runner,"prepare_task",None)):
            return
        rows = conn.execute("SELECT active,payload FROM experiments WHERE mode=? AND active=1 ORDER BY rowid",(mode,)).fetchall()
        for row in rows:
            load(conn,row)
        queued = conn.execute("SELECT active,payload FROM experiments WHERE mode=? AND active=1 ORDER BY rowid",(mode,)).fetchall()
        for row in queued:
            run = json.loads(row["payload"])
            if run["phase"] not in ("queued","queued_publish"):
                continue
            if run.get("standard_notice"):
                continue
            try:
                if run["phase"]=="queued":
                    runner.prepare_task(run["id"],run["dataset"],run["task"],run["standard"])
                    run.update(phase="starting",detached=False)
                else:
                    if run["approved_sha"]!=run["candidate_sha256"]:
                        raise ValueError("审批摘要失效")
                    runner.execute_task(run["id"],run["dataset"],run["task"],run["standard"],
                                        run["rules"],run["approved_sha"],run["reviewer"])
                    run.update(phase="publishing",detached=False,installed=True)
                _save(conn,run)
            except (ValueError,OSError) as exc:
                run["message"]="等待空闲执行资源 · "+str(exc)
                _save(conn,run)
            break

    @app.get("/api/evaluations")
    def evaluations():
        from .evaluation import examples, report
        with transaction() as (conn, user):
            if "collector" not in user["services"]:
                abort(403, "未分配采集服务")
            reports = []
            for row in conn.execute("SELECT payload FROM experiments WHERE mode=? ORDER BY rowid DESC", (mode,)):
                run = json.loads(row["payload"])
                own = run["owner_id"] == user["id"]
                if run["phase"] in END:
                    if not own and user["role"] != ADMIN:
                        continue
                elif not (own and run["phase"] == "awaiting_submit"):
                    continue
                entry = report(run)
                if entry:
                    reports.append(entry)
            return {"reports": reports, "examples": examples()}

    @app.get("/api/runs")
    @app.get("/api/runs/<run_id>")
    def list_runs(run_id=None):
        with transaction() as (conn, user):
            pump(conn)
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
        dynamic = (isinstance(body,dict) and set(body)=={"service","dataset","task"}
                   and body["service"]=="power" and body["dataset"] in power_policy.DATASETS
                   and body["task"] in tuple(power_policy.TASKS))
        power = (dynamic or public or body == {"service": "power"}) and runner is not None
        if power and not dynamic and callable(getattr(runner,"start_task",None)):
            # Historical HTTP entry points use the current standard and fresh trial too.
            dynamic = True
            body = dict(task="daily", dataset="uci235" if public else "synthetic")
        if body != {} and not power:
            abort(400, "只能启动已登记的采集服务")
        with transaction() as (conn, user):
            if "collector" not in user["services"]:
                abort(403, "未分配采集服务")
            row = conn.execute("SELECT active,payload FROM experiments WHERE mode=? AND active=1", (mode,)).fetchone()
            if row and not (dynamic and callable(getattr(runner,"prepare_task",None))) and load(conn, row)["phase"] not in END:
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
                if dynamic:
                    run.update(task=body["task"],dataset=body["dataset"],standard=standards.current(conn))
                if public:
                    run["dataset"] = "uci235"
            _event(run, "开始", user["username"] + (" 创建电力实验" if power else " 创建采集实验"))
            try:
                if runner:
                    if dynamic:
                        def start_run(run_id):
                            if callable(getattr(runner,"prepare_task",None)):
                                run.update(phase="queued",detached=True)
                                return {"allowed_actions":[]}
                            return runner.start_task(run_id,run["dataset"],run["task"],run["standard"])
                    else:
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
                abort(503, "启动失败，请检查运行服务和数据文件。ETT 与 Kelmarsh 需先在实验机导入。")
            _save(conn, run)
            pump(conn)
            row = conn.execute("SELECT active,payload FROM experiments WHERE id=?",(run["id"],)).fetchone()
            run = load(conn,row)
            audit(conn, user, "start", f"{mode} · {run['id']}")
            return {"run": _view(conn, run, user)}, 201

    @app.post("/api/runs/<run_id>/<action>")
    def operate(run_id, action):
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) - {"candidate_sha256", "reason", "reload_config","selected","operations"}:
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
            if ("selected" in body or "operations" in body) and (not run.get("task") or action not in ("submit","approve")):
                abort(400,"当前不可调整权限")
            if run.get("task") and action in ("submit","approve"):
                apply_choice(run,body.get("selected"),reason,action,body.get("operations"))
            if "reload_config" in body and (run.get("task") or action != "submit" or not run.get("basis")):
                abort(400, "当前不能修改权限")
            if action == "submit":
                if run.get("basis") and not run.get("task"):
                    reload_config = body.get("reload_config")
                    if type(reload_config) is not bool:
                        abort(400, "请明确是否允许采集期间重新读取配置")
                    items = run.get("advice", {}).get("items", [])
                    if (not items or reload_config or any(not r["count"] and r["required"]
                            for r in advisor.draft_input(run)["requests"])) and not reason.strip():
                        abort(400, "请填写本次授权或人工核实依据")
                    selected = power_candidate(reload_config)
                    run.update(candidate_sha256=selected["sha256"], rules=selected["rules"],
                               submission_note=reason.strip(), reload_config=reload_config)
                if not _reviewers(conn, run["owner_id"]):
                    abort(409, "没有其他可审核的超级管理员，请先安排审核人或结束实验后改用运维员发起。")
                run.update(phase="awaiting_review", reason=reason.strip())
            elif action in ("approve","reject"):
                if action == "approve" and not run.get("task") and run.get("basis") and not reason.strip() and any(
                        r["risk"] == "medium" for r in advisor.local(run)):
                    abort(400, "中风险权限请填写审核理由")
                run.update(reviewer=user["username"], reason=reason.strip(), review_kind=review_kind(user["username"]))
                if not runner or run.get("detached"):
                    run.update(phase="awaiting_publish" if action == "approve" else "rejected", approved_sha=run["candidate_sha256"])
                elif action == "reject":
                    run["rejected"] = True
            elif action == "publish":
                run.update(publisher=user["username"], phase="queued_publish" if run.get("detached") else "publishing" if runner else "completed")
            elif action == "stop" and (not runner or run.get("detached") or run["phase"] in ("queued","queued_publish")):
                run["phase"] = "stopped"
            label = LABEL[action]
            if runner and action != "submit" and not run.get("detached") and run["phase"] not in ("queued","queued_publish","stopped","rejected"):
                try:
                    kwargs = {"rules":run["rules"]} if action=="approve" and run.get("task") else {}
                    result = runner.command(run_id, action, user["username"], run["candidate_sha256"],**kwargs)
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
            pump(conn)
            run = load(conn,conn.execute("SELECT active,payload FROM experiments WHERE id=?",(run_id,)).fetchone())
            audit(conn, user, action, f"{mode} · {run_id} · {run['candidate_sha256']} · {detail}")
            return {"run": _view(conn, run, user)}
