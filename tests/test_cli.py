from __future__ import annotations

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


def test_scenario_enforcing_is_unsupported(tmp_path, capsys):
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
    assert code == 3
    assert "CAPABILITY_UNSUPPORTED" in capsys.readouterr().out
