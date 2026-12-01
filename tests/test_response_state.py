from __future__ import annotations

import pytest

from gateguard.response.state import Incident, IncidentState, InvalidTransition


def test_happy_path_reaches_restored():
    incident = Incident(
        incident_id="inc-1",
        run_id="run-1",
        service_id="collector",
        instance_id="collector-1",
    )
    for state in (
        IncidentState.ISOLATING,
        IncidentState.ISOLATED,
        IncidentState.EVIDENCE_SAVED,
        IncidentState.STOPPING,
        IncidentState.STOPPED,
        IncidentState.RECOVERING,
        IncidentState.VERIFYING,
        IncidentState.RESTORED,
    ):
        incident.transition(state)
    assert incident.state is IncidentState.RESTORED
    assert len(incident.history) == 8


def test_skipping_steps_is_rejected():
    incident = Incident(
        incident_id="inc-2",
        run_id="run-1",
        service_id="collector",
        instance_id="collector-1",
    )
    with pytest.raises(InvalidTransition):
        incident.transition(IncidentState.RESTORED)


def test_failure_can_escalate_to_rescue():
    incident = Incident(
        incident_id="inc-3",
        run_id="run-1",
        service_id="collector",
        instance_id="collector-1",
    )
    incident.transition(IncidentState.ISOLATING)
    incident.transition(IncidentState.FAILED, error="freeze failed")
    incident.transition(IncidentState.RESCUE_REQUIRED, note="manual rescue")
    assert incident.error == "freeze failed"
