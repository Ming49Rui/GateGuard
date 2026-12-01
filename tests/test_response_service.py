from __future__ import annotations

from gateguard.response.service import Response


def test_recovery_job_is_idempotent_and_blocked(tmp_path):
    response = Response(tmp_path / "state")
    job = response.recover(
        incident_id="inc-1",
        point_id="snap-1",
        request_id="req-1",
        live_root="/tmp/live",
        snapshot="/tmp/snap",
    )
    assert job.state == "blocked"
    assert job.dry_run is True
    assert len(job.steps) == 7
    assert "CAPABILITY_UNSUPPORTED" in job.error

    again = response.recover(
        incident_id="inc-1",
        point_id="snap-1",
        request_id="req-1",
        live_root="/tmp/live",
        snapshot="/tmp/snap",
    )
    assert again.job_id == job.job_id

    loaded = response.status(job.job_id)
    assert loaded is not None
    assert loaded.request_id == "req-1"
    assert loaded.state == "blocked"


def test_unknown_job_returns_none(tmp_path):
    response = Response(tmp_path / "state")
    assert response.status("job-missing") is None
