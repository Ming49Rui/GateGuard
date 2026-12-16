"""Operator-controlled end-to-end experiment, using the real B/F contracts."""
from __future__ import annotations
import copy
import json
from pathlib import Path
import queue
import sys
import threading
import time
import uuid

from .contracts import checked, Profile
from .contracts.dataset import business_permission, LearningDataset
from .contracts.io import digest, write_json
from .data.export import DatasetBuilder, file_truth
from .gateway import utc_now
from .linuxlab import Lab
from .policy import Policy

ACTIONS = {"approve", "reject", "publish", "recover", "attack_config", "sample", "mode", "scenario", "stop"}


class WorkflowStopped(Exception):
    pass


def approve_candidate(candidate, candidate_sha256, actual_bytes, validation, business, reviewer, *, kind="human"):
    if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 100:
        raise ValueError("请填写审核人")
    if kind not in ("human", "integration_test"):
        raise ValueError("invalid review kind")
    if digest(actual_bytes) != candidate_sha256 or json.loads(actual_bytes) != candidate:
        raise ValueError("候选规则已变化，请重新查看后审核")
    checked("Profile", candidate)
    if candidate["backend_requirements"].get("fixture_only") is not False or business["approval"]["status"] != "approved":
        raise ValueError("真实发布需要明确非 fixture 候选和已批准的职责依据")
    if candidate["status"] != "candidate" or candidate["approval"]["status"] != "pending":
        raise ValueError("only an unapproved candidate can be reviewed")
    if validation["coverage"] != 1.0 or any(validation["counts"][k] for k in ("deny", "unsupported")):
        raise ValueError("正常验证未全部通过，不能发布")
    if set(candidate["scope"]["resources"]) != {"config", "telemetry", "logs", "reports"}:
        raise ValueError("candidate must retain all four protected roots")
    for rule in candidate["rules"]:
        resource = rule["resource"]
        if resource["match"] != "exact" or not rule["sources"]:
            raise ValueError("only source-backed exact rules can be approved")
        for action in rule["actions"]:
            if business_permission(business, rule["subject_id"], resource["resource_id"], resource["relative_path"], action) != "allow":
                raise ValueError("candidate exceeds the approved business duties")
    approved = copy.deepcopy(candidate)
    approved.update(status="approved", approval={"status": "approved", "reviewer": reviewer.strip(), "reviewed_at": utc_now()},
        validation_report=validation)
    approved["backend_requirements"].update(backend="bpf_lsm", map_abi_version=1)
    for rule in approved["rules"]:
        rule["review_status"] = "approved"
    checked("Profile", approved)
    review = {"candidate_sha256": candidate_sha256, "reviewer": reviewer.strip(), "reviewed_at": utc_now(),
        "kind": kind, "note": "Integration-test approval is not a human production signature." if kind == "integration_test" else "Operator approved the displayed exact candidate in this isolated session."}
    return approved, review


class Controller:
    def __init__(self, lab):
        self.lab = lab; self.inbox = queue.Queue(); self.phase = "collecting"
        self.receipts, self.seen = [], {}
        self.allowed = ["stop"]; self.candidate = None; self.review = None
        self.queue_dir = lab.root / "control"; self.queue_dir.mkdir(mode=0o700)
        write_json(lab.root / "session.json", {"session_id": lab.run_id, "kind": "isolated_workflow", "control": str(self.queue_dir)})
        def reader():
            for line in sys.stdin:
                if line.startswith("COMMAND "):
                    try:
                        self.inbox.put(json.loads(line[8:]))
                    except ValueError:
                        pass
        threading.Thread(target=reader, daemon=True).start()

    def view(self):
        return {"phase": self.phase, "allowed_actions": self.allowed, "candidate": self.candidate,
            "review": self.review, "receipts": self.receipts[-20:], "session_id": self.lab.run_id,
            "incident_id": self.lab.run_id + ":incident",
            "recovery_point_id": getattr(self.lab, "snapshot", {}).get("snapshot_id"),
            "recovery_summary": getattr(self.lab, "recovery_summary", None),
            "binding_generation": getattr(self.lab, "bindings", {}).get("generation")}

    def receipt(self, cmd, status, message):
        item = {"request_id": cmd.get("request_id"), "action": cmd.get("action"), "status": status, "message": message, "ts": utc_now()}
        self.receipts.append(item)
        self.lab.save("workflow/commands.json", self.receipts)

    def next(self):
        for path in sorted(self.queue_dir.glob("*.json")):
            self.inbox.put(json.loads(path.read_text(encoding="utf-8"))); path.unlink()
        try:
            cmd = self.inbox.get_nowait()
        except queue.Empty:
            return None
        if not isinstance(cmd, dict) or cmd.get("action") not in ACTIONS or not isinstance(cmd.get("request_id"), str):
            return None
        key = cmd["request_id"]
        fingerprint = digest(json.dumps(cmd, sort_keys=True).encode())
        if key in self.seen:
            if self.seen[key] != fingerprint:
                self.receipt(cmd, "rejected", "request_id 已用于不同请求")
            return None
        self.seen[key] = fingerprint
        if cmd["action"] == "stop":
            self.receipt(cmd, "completed", "正在停止本会话")
            raise WorkflowStopped()
        if cmd["action"] not in self.allowed:
            self.receipt(cmd, "rejected", "当前阶段不允许此操作")
            return None
        return cmd

    def wait(self, action, phase, message):
        self.phase = phase; self.allowed = [action, "stop"] + (["reject"] if action == "approve" else [])
        deadline = time.monotonic() + 900
        next_sample = time.monotonic() + 2
        while time.monotonic() < deadline:
            cmd = self.next()
            if cmd:
                if action == "recover" and (cmd.get("incident_id", self.lab.run_id + ":incident") != self.lab.run_id + ":incident"
                        or cmd.get("point_id", self.lab.snapshot["snapshot_id"]) != self.lab.snapshot["snapshot_id"]):
                    self.receipt(cmd, "rejected", "事故或恢复点不属于本次会话")
                    continue
                if cmd["action"] == "reject":
                    self.receipt(cmd, "completed", "已拒绝本次候选规则")
                    raise WorkflowStopped()
                return cmd
            if action == "recover":
                if self.lab.journal.fault():
                    return None
                if time.monotonic() >= next_sample:
                    if not self.lab.confirm_sample():
                        return None
                    next_sample = time.monotonic() + 2
            self.lab.publish(phase, message, delay=False)
            time.sleep(.8)
        raise TimeoutError("等待操作超过 15 分钟，已停止本实验")


class WorkflowLab(Lab):
    def prepare(self):
        super().prepare()
        self.controller = Controller(self)

    def bind_install(self, generation):
        receipt = super().bind_install(generation)
        if hasattr(self, "learned_profile") or generation != 1:
            return receipt
        self.save("bootstrap/profile.json", self.profile)
        self.save("bootstrap/install.json", receipt)
        self.guard.set_mode("permissive")
        builder = DatasetBuilder(self)
        self.business = builder.business
        operations = [("read", "config"), ("read", "telemetry"), ("write", "telemetry"), ("write", "logs")]
        for index, (split, family) in enumerate((("train", "startup"), ("validation", "steady"), ("test", "restart"))):
            if split == "test":
                self.process.stop()
                super().bind_install(self.bindings["generation"] + 1)
                self.guard.set_mode("permissive")
            run_id = f"{self.run_id}-{split}"
            initial = file_truth(self, run_id, "initial"); samples = []
            pattern = operations * 2 if split == "train" else list(reversed(operations)) if split == "validation" else operations
            for op, resource in pattern:
                result, audit = self.operation(op, resource, f"collect-{split}")
                operation_id = self.outcomes[-1]["operation_id"]
                if result["result"] != "success":
                    raise RuntimeError("正常采集读写失败，停止生成候选规则")
                samples.append((operation_id, result, audit))
            builder.add(run_id, split, samples, initial, file_truth(self, run_id, "final"), family=self.run_id + ":" + family)
        config, quality = builder.finish()
        self.publish("learning", "真实数据已标准化并通过质检；正在调用 B 学习候选规则")
        learned = Policy.learn(builder.root, config, self.root / "learning")
        candidate_path = learned.profile_path
        candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
        validation = Policy.validate_replay(candidate, builder.root, "validation").to_dict()
        candidate_hash = digest(candidate_path.read_bytes())
        self.controller.candidate = {"sha256": candidate_hash, "profile_id": candidate["profile_id"],
            "rules": candidate["rules"], "validation": validation, "quality": quality.to_dict(),
            "dataset_path": str(builder.root), "candidate_path": str(candidate_path),
            "held_out_runs": builder.splits["test"], "scope": candidate["scope"]}
        self.profile = candidate
        while True:
            cmd = self.controller.wait("approve", "awaiting_review", "候选规则已生成，等待组长核对并审核")
            try:
                approved, review = approve_candidate(candidate, cmd.get("candidate_sha256"), candidate_path.read_bytes(),
                    validation, builder.business, cmd.get("reviewer"), kind=cmd.get("review_kind", "human"))
                break
            except ValueError as exc:
                self.controller.receipt(cmd, "rejected", str(exc))
        self.controller.review = review; self.save("workflow/review.json", review)
        self.save("workflow/approved-profile.json", approved)
        self.controller.receipt(cmd, "completed", "已审核指定候选规则，尚未发布")
        self.profile = approved; self.learned_profile = approved
        cmd = self.controller.wait("publish", "awaiting_publish", "审核已通过，等待发布到当前真实进程")
        if cmd.get("candidate_sha256") != candidate_hash:
            raise ValueError("发布请求与已审核候选不一致")
        bundle = Policy.compile(approved, self.caps, self.bindings).to_dict()
        receipt = self.guard.install(self.guard.prepare_install(bundle, self.bindings, self.caps)).to_dict()
        if not receipt["installed"]:
            raise RuntimeError("学习规则安装失败")
        self.guard.set_mode("enforcing"); self.bundle = bundle
        self.save("workflow/published-bundle.json", bundle); self.save("workflow/install-receipt.json", receipt)
        self.controller.receipt(cmd, "completed", "已收到真实内核安装回执，并启用限权")
        held_out = LearningDataset(builder.root)
        test_rows = held_out.run_rows(builder.splits["test"][0], full_validation=True)
        verdicts = [Policy.judge(row, approved).verdict for row in test_rows]
        if not verdicts or any(v != "allow" for v in verdicts):
            raise RuntimeError("发布后的独立正常测试未通过")
        self.save("workflow/held-out-test.json", {"passed": True, "rows": len(verdicts), "verdicts": verdicts,
            "note": "Read only after candidate approval and publication; no test behavior used by learning."})
        self.controller.phase = "testing"; self.controller.allowed = ["stop"]
        self.publish("published", "学习得到的规则已发布，正在运行真实控制/限权对照验证")
        return receipt

    def before_recovery(self):
        cmd = self.controller.wait("recover", "awaiting_recovery", "正在核对采样完整性，发现异常将自动恢复。可注入一次隔离故障进行验证。")
        if cmd is None:
            self.controller.phase = "recovering"
            self.controller.allowed = []
            return False
        if cmd.get("incident_id", self.run_id + ":incident") != self.run_id + ":incident" or cmd.get("point_id", self.snapshot["snapshot_id"]) != self.snapshot["snapshot_id"]:
            raise ValueError("恢复请求与本次事故/快照不一致")
        self.recovery_command = cmd
        self.controller.receipt(cmd, "accepted", "开始在本实验区注入独立数据损坏并恢复")
        self.controller.phase = "recovering"; self.controller.allowed = ["stop"]

    def monitor_commands(self):
        if getattr(self, "recovery_command", None):
            self.controller.receipt(self.recovery_command, "completed", "恢复报告已通过核验，新进程正在受保护采样")
            self.recovery_command = None
        self.controller.phase = "monitoring"
        self.controller.allowed = ["attack_config", "sample", "mode", "scenario", "stop"]
        cmd = self.controller.next()
        if not cmd:
            return
        try:
            action = cmd["action"]
            if action == "mode":
                self.guard.set_mode(cmd["mode"])
                result = {"mode": self.guard.status()["mode"]}
            elif action == "scenario":
                manifest = checked("ScenarioManifest", cmd["manifest"])
                if manifest["service_id"] != "collector":
                    raise ValueError("场景必须针对 collector")
                from .linuxlab import FILES
                for operation in manifest["operations"]:
                    if operation["operation"] not in ("read", "write") or FILES.get(operation["resource_id"]) != operation["relative_path"]:
                        raise ValueError("当前场景执行只支持已登记文件的基本读写")
                    from .contracts.dataset import check_basis
                    check_basis(operation["basis_ref"], operation["expected_permission"], self.business,
                        "collector", operation["resource_id"], operation["relative_path"], operation["operation"])
                self.guard.set_mode(cmd.get("mode", "enforcing"))
                result = [self.operation(op["operation"], op["resource_id"], "operator-scenario")[0] for op in manifest["operations"]]
                self.save(f"scenarios/{cmd['request_id']}.json", {"manifest": manifest, "outcomes": result})
            else:
                result = self.operation("sample" if action == "sample" else "write", None if action == "sample" else "config", "operator-action")[0]
            self.controller.receipt(cmd, "completed", json.dumps(result, ensure_ascii=False)[:300])
        except (ValueError, KeyError, RuntimeError) as exc:
            self.controller.receipt(cmd, "rejected", str(exc))

    def before_cases(self, mode):
        if not hasattr(self, "evaluation_builder"):
            self.evaluation_builder = DatasetBuilder(self, "evaluation")
        self.case_run_id = self.run_id + "-" + mode
        self.case_initial = file_truth(self, self.case_run_id, "initial")
        self.case_samples = []

    def on_case(self, op, resource, result, audit):
        self.case_samples.append((self.outcomes[-1]["operation_id"], result, audit))

    def after_cases(self, mode):
        self.evaluation_builder.add(self.case_run_id, "test", self.case_samples, self.case_initial,
            file_truth(self, self.case_run_id, "final"), family=self.run_id + ":paired-security-cases",
            comparison=self.run_id + ":control-enforcing-pair")
        if mode == "enforcing":
            _, report = self.evaluation_builder.finish()
            self.save("workflow/evaluation-dataset-validation.json", report.to_dict())

    def workflow_acceptance(self, passed):
        self.save("workflow/acceptance.json", {"passed": passed, "learned_policy_used": True,
            "candidate_sha256": self.controller.candidate["sha256"], "review": self.controller.review,
            "dataset_validated": True, "held_out_test": True, "kernel_enforcement_and_restore": passed})

    def close(self):
        if hasattr(self, "controller"):
            self.controller.allowed = []
            self.controller.phase = self.session_state
        super().close()

    def execute(self):
        passed = super().execute()
        self.workflow_acceptance(passed)
        self.controller.phase = "completed"; self.controller.allowed = []
        return passed


def run_workflow(output, uid, gid, reviewer, **options):
    lab = WorkflowLab(output, uid, gid, reviewer, **options)
    try:
        return 0 if lab.execute() else 1
    except WorkflowStopped:
        lab.session_state = "stopped"
        complete = lab._cases is not None and (lab.run / "recovery_report.json").is_file()
        if complete:
            from .linuxlab import records
            passed = lab.save_acceptance(lab._cases, records(lab.live))
            lab.workflow_acceptance(passed)
        lab.save("workflow/stopped.json", {"stopped_at": utc_now(), "completed_pipeline": complete})
        return 0
    except BaseException as exc:
        lab.session_state = "failed"
        if lab.run.is_dir():
            lab.save("failure.json", {"error": type(exc).__name__, "message": str(exc), "runtime_verified": False})
        raise
    finally:
        lab.close()


def send_command(session, action, **fields):
    from .live import atomic_json
    root = Path(session).resolve()
    meta = json.loads((root / "session.json").read_text(encoding="utf-8"))
    directory = root / "control"
    if meta.get("kind") != "isolated_workflow" or directory.resolve() != directory or not directory.is_dir():
        raise ValueError("not an active registered workflow session")
    request_id = fields.pop("request_id", None) or uuid.uuid4().hex
    if not isinstance(request_id, str) or not request_id or len(request_id) > 100 or action not in ACTIONS:
        raise ValueError("invalid workflow command")
    atomic_json(directory / (digest(request_id.encode()) + ".json"), {"request_id": request_id, "action": action, **fields})
    return {"request_id": request_id, "status": "queued", "session_id": meta["session_id"]}
