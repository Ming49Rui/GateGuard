"""Atomic, bounded live views of a real lab session (not a Dataset)."""
from datetime import datetime, timezone
from copy import deepcopy
import json
import os
from pathlib import Path
import time


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    # Windows readers/virus scanners may temporarily deny delete-sharing.
    # Keep the previous complete view until the replacement succeeds.
    deadline = time.monotonic() + 3
    while True:
        try:
            os.replace(temp, path)
            break
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.025)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def read_live(path):
    deadline = time.monotonic() + 1
    while True:
        try:
            return live_view(json.loads(Path(path).read_text(encoding="utf-8")))
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.025)


def live_view(value):
    data = deepcopy(value)
    if data.get("view_kind") != "live" or not isinstance(data.get("runtime"), dict):
        raise ValueError("invalid live view")
    runtime = data["runtime"]
    received = runtime.get("received_at", runtime.get("updated_at"))
    age = max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(received.replace("Z", "+00:00"))).total_seconds())
    runtime["age_seconds"] = round(age, 1)
    runtime["fresh"] = age < 5 and runtime.get("state") == "running"
    if runtime.get("state") == "running" and age >= 5:
        runtime.update(state="disconnected", active=None, message="超过 5 秒未收到更新，当前保护状态无法确认")
    return data


class Publisher:
    def __init__(self, lab, pace=0, stream=False):
        self.lab, self.pace, self.stream = lab, pace, stream
        self.revision, self.timeline = 0, []
        self.sampling_total, self.telemetry, self.health = 0, [], None

    def emit(self, phase, message, *, state="running", delay=True):
        lab = self.lab
        message = {"isolating": "正在冻结目标进程", "isolated": "已确认目标进程被冻结",
            "evidence_saved": "损坏文件证据已保存", "stopping": "正在停止旧进程并释放文件引用",
            "stopped": "已确认旧进程退出，进程组为空", "recovering": "正在从只读快照恢复文件",
            "verifying": "新绑定和内核保护已安装，正在验证新采样",
            "restored": "新进程已产生采样，恢复步骤完成"}.get(phase, message)
        self.revision += 1
        self.timeline.append({"phase": phase, "message": message, "ts": now()})
        daemon = lab.guard._daemon
        active = daemon is not None and daemon.poll() is None
        mode = "unknown"
        if active:
            try:
                mode = lab.guard.status()["mode"]
            except Exception:
                active = False
        def load(name, default=None):
            path = lab.run / name
            return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default
        if phase == "damaged":
            self.health = {"status": "unhealthy"}
        events = lab.events[-150:]
        event_ids = {e["event_id"] for e in events}
        operation_ids = {e["operation_id"] for e in events}
        target = getattr(lab, "target", {})
        data = {"view_kind": "live", "live_enabled": True, "run_dir": str(lab.run),
            "metadata": {"run_id": lab.run_id, "scenario_id": "live-linux-demo", "mode": mode,
                "target": target, "notes": "真实内核实验，电力数值为合成输入；演示包含人为停顿，耗时不能用于性能结论。"},
            "target": target, "launch": target.get("launch_info", {}), "evidence_kind": "real", "fixture": False,
            "events": events, "outcomes": [o for o in lab.outcomes if o["operation_id"] in operation_ids],
            "decisions": [d for d in lab.decisions if d["event_id"] in event_ids],
            "profile": getattr(lab, "profile", None), "rules": getattr(lab, "profile", {}).get("rules", []),
            "telemetry": self.telemetry[-60:], "gateway_health": self.health,
            "workflow": lab.controller.view() if hasattr(lab, "controller") else None,
            "initial": load("initial_files.json", {}), "final": load("final_files.json", {}),
            "damage": load("damage_files.json"), "snapshot": load("snapshot.json"),
            "incident": load("incident.json"), "recovery": load("recovery_report.json"), "manifest": {},
            "checksums": {"status": "collecting" if state == "running" else "pending_download", "checked": 0, "failed": []},
            "runtime": {"state": state, "active": active and mode == "enforcing", "mode": mode,
                "phase": phase, "message": message, "updated_at": now(), "revision": self.revision,
                "event_count": len(lab.events), "operation_count": len(lab.outcomes),
                "blocked_count": sum(d["enforced"] and d["verdict"] == "deny" for d in lab.decisions),
                "sample_count": self.sampling_total, "audit_lost": lab.lost,
                "pace_seconds": self.pace, "timeline": self.timeline[-100:]}}
        atomic_json(lab.root / "live.json", data)
        if self.stream:
            print("LIVE " + json.dumps(data, ensure_ascii=False, separators=(",", ":")), flush=True)
        if delay and self.pace:
            time.sleep(self.pace)
