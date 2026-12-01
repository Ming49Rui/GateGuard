"""Local incident state machine scaffold (C).

This is deliberately *not* a second shared model.  B has not yet published
Incident/RecoveryReport; these dataclasses are local placeholders used to
freeze the transition logic and tests.  When B publishes the contract, this
module should become an adapter rather than a parallel schema.

The state names follow 08:
detected -> isolating -> isolated -> evidence_saved -> stopping -> stopped
-> recovering -> verifying -> restored | failed | rescue_required
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class IncidentState(str, Enum):
    DETECTED = "detected"
    ISOLATING = "isolating"
    ISOLATED = "isolated"
    EVIDENCE_SAVED = "evidence_saved"
    STOPPING = "stopping"
    STOPPED = "stopped"
    RECOVERING = "recovering"
    VERIFYING = "verifying"
    RESTORED = "restored"
    FAILED = "failed"
    RESCUE_REQUIRED = "rescue_required"


TRANSITIONS: dict[IncidentState, set[IncidentState]] = {
    IncidentState.DETECTED: {IncidentState.ISOLATING, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.ISOLATING: {IncidentState.ISOLATED, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.ISOLATED: {IncidentState.EVIDENCE_SAVED, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.EVIDENCE_SAVED: {IncidentState.STOPPING, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.STOPPING: {IncidentState.STOPPED, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.STOPPED: {IncidentState.RECOVERING, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.RECOVERING: {IncidentState.VERIFYING, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.VERIFYING: {IncidentState.RESTORED, IncidentState.FAILED, IncidentState.RESCUE_REQUIRED},
    IncidentState.RESTORED: set(),
    IncidentState.FAILED: {IncidentState.RESCUE_REQUIRED},
    IncidentState.RESCUE_REQUIRED: set(),
}


class InvalidTransition(ValueError):
    pass


@dataclass
class Incident:
    incident_id: str
    run_id: str
    service_id: str
    instance_id: str
    state: IncidentState = IncidentState.DETECTED
    evidence_refs: list[str] = field(default_factory=list)
    recovery_point_id: str | None = None
    error: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)

    def transition(self, next_state: IncidentState | str, *, note: str = "", error: str | None = None) -> "Incident":
        target = IncidentState(next_state)
        if target not in TRANSITIONS[self.state]:
            raise InvalidTransition(f"{self.state.value} -> {target.value} is not allowed")
        self.history.append(
            {
                "from": self.state.value,
                "to": target.value,
                "note": note,
                "error": error,
            }
        )
        self.state = target
        if error is not None:
            self.error = error
        return self

    def as_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "run_id": self.run_id,
            "service_id": self.service_id,
            "instance_id": self.instance_id,
            "state": self.state.value,
            "evidence_refs": list(self.evidence_refs),
            "recovery_point_id": self.recovery_point_id,
            "error": self.error,
            "history": list(self.history),
            "local_scaffold": True,
        }
