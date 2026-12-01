from __future__ import annotations

import json
import platform
from pathlib import Path

from gateguard.cli import main


def test_dataset_validate_missing_returns_data_error(tmp_path, capsys):
    code = main(["dataset", "validate", "--dataset", str(tmp_path / "missing")])
    assert code == 2
    out = capsys.readouterr().out
    assert "DATA_INVALID" in out or "SCHEMA_UNSUPPORTED" in out


def test_web_rejects_non_loopback(tmp_path, capsys):
    run = tmp_path / "run"
    run.mkdir()
    code = main(["web", "serve", "--run", str(run), "--host", "0.0.0.0"])
    assert code == 4
    assert "PRECONDITION_FAILED" in capsys.readouterr().out


def test_scenario_enforcing_is_precondition_failure(tmp_path, capsys):
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    out = tmp_path / "out"
    target = Path("examples/power_gateway/target.json")
    code = main(
        [
            "scenario",
            "run",
            "--manifest",
            str(manifest),
            "--out",
            str(out),
            "--target",
            str(target),
            "--mode",
            "enforcing",
        ]
    )
    assert code == (4 if platform.system() == "Linux" else 3)
    assert ("PolicyBundle" if platform.system() == "Linux" else "PLATFORM_UNSUPPORTED") in capsys.readouterr().out


def test_incident_recover_dry_run_and_status(tmp_path, capsys):
    state = tmp_path / "state"
    code = main(
        [
            "incident",
            "recover",
            "--incident",
            "inc-1",
            "--point",
            "snap-1",
            "--request",
            "req-1",
            "--state-dir",
            str(state),
        ]
    )
    assert code == 0
    job = json.loads(capsys.readouterr().out)
    assert job["state"] == "blocked"
    assert job["dry_run"] is True

    code = main(["incident", "status", "--job", job["job_id"], "--state-dir", str(state)])
    assert code == 0
    loaded = json.loads(capsys.readouterr().out)
    assert loaded["job_id"] == job["job_id"]
