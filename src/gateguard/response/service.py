"""Recovery job orchestration scaffold (C).

The job/status shape is local until B publishes Incident/RecoveryReport.  The
service only *plans* recovery steps; it refuses to execute destructive actions
without A's freeze/terminate/wait primitives and B's report contract.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STEPS = [
    ("freeze", "A: freeze target cgroup and confirm frozen=1"),
    ("stop", "C: stop service and wait for populated=0"),
    ("release", "C: release files/cwd/mmap/listeners"),
    ("switch", "C: switch live to the checked baseline subvolume"),
    ("rebind", "A/B: create new instance/Bindings and reinstall protection"),
    ("start", "C: start service only after protection is installed"),
    ("health", "C: check new samples/files/metadata and emit RecoveryReport"),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class RecoveryStep:
    name: str
    detail: str
    status: str = "blocked"
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "detail": self.detail, "status": self.status, "error": self.error}


@dataclass
class RecoveryJob:
    job_id: str
    incident_id: str
    point_id: str
    request_id: str
    state: str
    steps: list[RecoveryStep] = field(default_factory=list)
    error: str | None = None
    created_at: str = field(default_factory=_now)
    live_root: str | None = None
    snapshot: str | None = None
    dry_run: bool = True
    runtime_session: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "3.1",
            "kind": "c_recovery_job",
            "job_id": self.job_id,
            "incident_id": self.incident_id,
            "point_id": self.point_id,
            "request_id": self.request_id,
            "state": self.state,
            "steps": [step.as_dict() for step in self.steps],
            "error": self.error,
            "created_at": self.created_at,
            "live_root": self.live_root,
            "snapshot": self.snapshot,
            "dry_run": self.dry_run,
            "runtime_session": self.runtime_session,
            "local_scaffold": self.runtime_session is None,
        }


class Response:
    """Plan/idempotency/status only; no destructive action."""

    def __init__(self, state_dir: str | Path | None = None):
        self.state_dir = Path(
            state_dir or (Path.home() / ".local" / "state" / "gateguard" / "recovery")
        ).expanduser()

    def _jobs(self) -> list[RecoveryJob]:
        if not self.state_dir.is_dir():
            return []
        jobs = []
        for path in sorted(self.state_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            jobs.append(
                RecoveryJob(
                    job_id=data["job_id"],
                    incident_id=data["incident_id"],
                    point_id=data["point_id"],
                    request_id=data["request_id"],
                    state=data["state"],
                    steps=[RecoveryStep(**step) for step in data.get("steps", [])],
                    error=data.get("error"),
                    created_at=data.get("created_at", ""),
                    live_root=data.get("live_root"),
                    snapshot=data.get("snapshot"),
                    dry_run=data.get("dry_run", True),
                    runtime_session=data.get("runtime_session"),
                )
            )
        return jobs

    def _write(self, job: RecoveryJob) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        path = self.state_dir / f"{job.job_id}.json"
        path.write_text(json.dumps(job.as_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def recover(
        self,
        *,
        incident_id: str,
        point_id: str,
        request_id: str,
        live_root: str | None = None,
        snapshot: str | None = None,
        dry_run: bool = True,
        session_dir: str | Path | None = None,
    ) -> RecoveryJob:
        for existing in self._jobs():
            if existing.request_id == request_id:
                if existing.incident_id != incident_id or existing.point_id != point_id:
                    raise ValueError("request_id already belongs to another recovery")
                return existing

        job = RecoveryJob(
            job_id=f"job-{uuid.uuid4().hex[:12]}",
            incident_id=incident_id,
            point_id=point_id,
            request_id=request_id,
            state="blocked",
            steps=[RecoveryStep(name, detail) for name, detail in STEPS],
            error=(
                "CAPABILITY_UNSUPPORTED: this legacy plan endpoint does not own a live "
                "runtime session. Use 'gateguard lab run' for integrated stop/restore "
                "acceptance in a fresh sandbox; arbitrary existing service recovery is not exposed here."
            ),
            live_root=live_root,
            snapshot=snapshot,
            dry_run=dry_run,
            runtime_session=str(Path(session_dir).resolve()) if session_dir and not dry_run else None,
        )
        if job.runtime_session:
            from gateguard.workflow import send_command
            send_command(job.runtime_session, "recover", request_id=request_id,
                incident_id=incident_id, point_id=point_id)
            job.state = "queued"; job.error = None
            for step in job.steps:
                step.status = "pending"
        self._write(job)
        return job

    def status(self, job_id: str) -> RecoveryJob | None:
        path = self.state_dir / f"{job_id}.json"
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        job = RecoveryJob(
            job_id=data["job_id"],
            incident_id=data["incident_id"],
            point_id=data["point_id"],
            request_id=data["request_id"],
            state=data["state"],
            steps=[RecoveryStep(**step) for step in data.get("steps", [])],
            error=data.get("error"),
            created_at=data.get("created_at", ""),
            live_root=data.get("live_root"),
            snapshot=data.get("snapshot"),
            dry_run=data.get("dry_run", True),
            runtime_session=data.get("runtime_session"),
        )
        if job.runtime_session:
            root = Path(job.runtime_session) / "run"
            commands_path = root / "workflow/commands.json"
            if commands_path.is_file():
                for command in json.loads(commands_path.read_text(encoding="utf-8")):
                    if command["request_id"] == job.request_id and command["status"] == "rejected":
                        job.state = "failed"; job.error = command["message"]
                        self._write(job)
            if (root / "recovery_report.json").is_file():
                from gateguard.contracts.recovery import validate_recovery_context
                incident = json.loads((root / "incident.json").read_text(encoding="utf-8"))
                snapshot = json.loads((root / "snapshot.json").read_text(encoding="utf-8"))
                report = json.loads((root / "recovery_report.json").read_text(encoding="utf-8"))
                validate_recovery_context(incident, snapshot, report)
                if report["incident_id"] != job.incident_id or report["recovery_point_id"] != job.point_id:
                    raise ValueError("recovery report identities differ from job")
                job.state = report["outcome"]
                if job.state == "restored":
                    for step in job.steps:
                        step.status = "passed"
                self._write(job)
        return job
