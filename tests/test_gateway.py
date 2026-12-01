from __future__ import annotations

import json

from gateguard.contracts import TargetSpec
from gateguard.gateway import Gateway


def test_sample_then_healthy(tmp_path):
    gateway = Gateway(tmp_path / "gw")
    gateway.ensure_layout()
    records = gateway.sample_once()

    assert len(records) == 1
    record = records[0]
    assert record["quality"] == "valid"
    assert record["source_type"] == "synthetic"
    assert record["device_id"] == "meter-01"
    assert record["record_id"]

    report = gateway.health()
    assert report.status == "healthy"
    assert report.sample_count == 1
    assert report.last_reading_ts == record["source_time"]


def test_missing_config_is_unhealthy(tmp_path):
    gateway = Gateway(tmp_path / "gw")
    report = gateway.health()
    assert report.status == "unhealthy"
    assert any(check.name == "config" and not check.ok for check in report.checks)


def test_telemetry_is_jsonl(tmp_path):
    gateway = Gateway(tmp_path / "gw")
    gateway.ensure_layout()
    gateway.sample_once()
    gateway.sample_once()

    lines = gateway.telemetry_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    for line in lines:
        assert json.loads(line)["device_id"] == "meter-01"


def test_reads_d_layout_and_multiple_devices(tmp_path):
    root = tmp_path / "live"
    (root / "config").mkdir(parents=True)
    (root / "telemetry").mkdir()
    (root / "logs").mkdir()
    (root / "reports").mkdir()
    (root / "config" / "device.json").write_text(
        json.dumps(
            {
                "collector_id": "collector",
                "devices": [
                    {"device_id": "meter-01", "bus": "modbus-rtu", "address": 1},
                    {"device_id": "meter-02", "bus": "modbus-rtu", "address": 2},
                ],
                "telemetry": {"file": "readings.jsonl", "resource": "telemetry"},
                "logs": {"file": "collector.log", "resource": "logs"},
                "sample_interval_s": 900,
            }
        ),
        encoding="utf-8",
    )
    (root / "telemetry" / "readings.jsonl").touch()
    (root / "logs" / "collector.log").touch()
    (root / "reports" / "prebuilt_test.txt").write_text("placeholder\n", encoding="utf-8")

    gateway = Gateway(root)
    records = gateway.sample_once()
    assert [record["device_id"] for record in records] == ["meter-01", "meter-02"]
    assert gateway.health().status == "healthy"


def test_accepts_b_target_spec(tmp_path):
    root = tmp_path / "live"
    gateway = Gateway(root)
    gateway.prepare_layout()

    target = TargetSpec.from_dict(
        {
            "service_id": "collector",
            "instance_id": "collector-test-001",
            "cgroup_path": "/sys/fs/cgroup/gateguard-fixture/collector-test-001",
            "cgroup_id": None,
            "pid": None,
            "launch_info": {
                "launcher": "C-test",
                "live_root": "/fixture/collector/live",
                "host_live_root": str(root),
                "evidence_kind": "fixture",
            },
        }
    )
    gateway = Gateway(target)
    assert gateway.sample_once()[0]["device_id"] == "meter-01"
    assert gateway.health().status == "healthy"
