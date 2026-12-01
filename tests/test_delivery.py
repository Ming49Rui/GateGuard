"""Delivery checks focus on source truth, read-only UI and runtime failures."""
import json
from types import SimpleNamespace

import pytest

from gateguard.demo import create_demo
from gateguard.enforcing import GuardAdapter, install_from_artifacts
from gateguard.guard import GuardError
from gateguard.web.app import create_app


def test_offline_demo_never_claims_real_enforcement_or_recovery(tmp_path):
    result = create_demo(tmp_path / "demo")
    client = create_app(result["run_dir"], result["profile"]).test_client()
    page = client.get("/")
    assert page.status_code == 200 and b"FIXTURE" in page.data
    data = client.get("/api/run").json
    assert data["fixture"] is True
    assert data["recovery"] is None
    assert all(not decision["enforced"] for decision in data["decisions"])
    assert data["checksums"]["status"] == "ok"
    assert client.post("/api/run").status_code == 405
    with pytest.raises(FileExistsError):
        create_demo(tmp_path / "demo")


def test_panel_detects_tampering_and_unsafe_checksum_paths(tmp_path):
    result = create_demo(tmp_path / "demo")
    from pathlib import Path
    run = Path(result["run_dir"])
    (run / "events.jsonl").write_text("", encoding="utf-8")
    client = create_app(run).test_client()
    assert client.get("/api/run").json["checksums"]["status"] == "failed"
    (run / "checksums.sha256").write_text("0" * 64 + "  ../secret.txt\n", encoding="utf-8")
    assert client.get("/api/run").json["checksums"]["status"] == "failed"


def test_invalid_run_is_reported_without_server_error(tmp_path):
    (tmp_path / "metadata.json").write_text("{broken", encoding="utf-8")
    client = create_app(tmp_path).test_client()
    assert client.get("/").status_code == 422
    assert client.get("/api/run").status_code == 422


def test_failed_install_never_switches_mode():
    class FailedGuard:
        def prepare_install(self, *args):
            return object()
        def install(self, prepared):
            return SimpleNamespace(installed=False, reason="verifier rejected program")
        def set_mode(self, mode):
            pytest.fail("set_mode must not run after failed install")
    compiled = SimpleNamespace(bundle={}, bindings={}, capabilities={})
    with pytest.raises(GuardError, match="verifier rejected"):
        GuardAdapter(FailedGuard()).install(compiled)


def test_artifact_helper_requires_a_long_lived_owner():
    from gateguard.contracts import ContractError
    with pytest.raises(ContractError, match="long-lived"):
        install_from_artifacts("unused", "unused", "unused")
