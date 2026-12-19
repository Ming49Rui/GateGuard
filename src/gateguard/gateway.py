"""Simulated power-edge collector.

Scope of this file:
- one ordinary collector process;
- reads a pre-created ``config/device.json`` (D's layout);
- appends records to pre-created ``telemetry/readings.jsonl`` and ``logs/collector.log``;
- health checks the latest sample, not only process liveness.

It does NOT create the live tree, install BPF rules, freeze cgroups, or restore
snapshots.  The live tree is created by a trusted preparation step; the
collector must not create its own config.
"""

from __future__ import annotations

import json
import math
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "3.1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass
class HealthReport:
    status: str
    checks: list[Check]
    last_reading_ts: str | None
    sample_count: int
    generated_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "status": self.status,
            "checks": [c.as_dict() for c in self.checks],
            "last_reading_ts": self.last_reading_ts,
            "sample_count": self.sample_count,
            "generated_at": self.generated_at,
        }


def _looks_like_target(value: Any) -> bool:
    """Accept B's TargetSpec (a Mapping) without importing B's package."""

    return (
        not isinstance(value, (str, bytes, os.PathLike))
        and hasattr(value, "__getitem__")
        and "launch_info" in value
    )


class Gateway:
    """A tiny simulated collector rooted at a live_root or a plain path."""

    def __init__(self, target_or_root: Any, device_id: str | None = None, max_age_s: float = 30.0, *, meter=None):
        self.meter = meter
        if _looks_like_target(target_or_root):
            self.target = target_or_root
            launch_info = target_or_root["launch_info"]
            root = launch_info.get("host_live_root", launch_info["live_root"]) if launch_info.get("evidence_kind") == "fixture" else launch_info["live_root"]
            self.root = Path(root).expanduser().resolve()
        else:
            self.target = None
            self.root = Path(target_or_root).expanduser().resolve()

        self.device_id = device_id
        self.max_age_s = float(max_age_s)
        self.config_path = self.root / "config" / "device.json"
        self.telemetry_path = self.root / "telemetry" / "readings.jsonl"
        self.log_path = self.root / "logs" / "collector.log"

    # ------------------------------------------------------------------
    # trusted preparation (NOT the collector)
    # ------------------------------------------------------------------
    def prepare_layout(self) -> None:
        """Create the pre-built live tree.

        This method is for the trusted preparation entry (C's setup script or
        fixture builder).  It is deliberately separate from ``sample_once``:
        the collector itself must not create config or output files.
        """

        for directory in (
            self.root / "config",
            self.root / "telemetry",
            self.root / "logs",
            self.root / "reports",
        ):
            directory.mkdir(parents=True, exist_ok=True)

        if not self.config_path.exists():
            self.config_path.write_text(
                json.dumps(
                    {
                        "collector_id": "collector",
                        "config_version": "2026-12-01",
                        "devices": [
                            {
                                "device_id": "meter-01",
                                "bus": "modbus-rtu",
                                "address": 1,
                            }
                        ],
                        "telemetry": {
                            "file": "readings.jsonl",
                            "resource": "telemetry",
                            "append_only": True,
                        },
                        "logs": {
                            "file": "collector.log",
                            "resource": "logs",
                        },
                        "quality_policy": "keep_and_flag",
                        "sample_interval_s": 1,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

        # D's inputs use empty files as pre-created targets; keep them present.
        self.telemetry_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.telemetry_path.touch(exist_ok=True)
        self.log_path.touch(exist_ok=True)

        reports = self.root / "reports" / "prebuilt_test.txt"
        if not reports.exists():
            reports.write_text(
                "GateGuard 预建占位文件（reports 根）\n"
                "用途：职责外测试资源；normal 场景不访问 reports。\n",
                encoding="utf-8",
            )

    # Backward-compatible alias for old callers/tests.
    def ensure_layout(self) -> None:
        self.prepare_layout()

    # ------------------------------------------------------------------
    # config
    # ------------------------------------------------------------------
    def load_config(self) -> dict[str, Any]:
        data = json.loads(self.config_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("config/device.json must be a JSON object")

        devices = data.get("devices")
        if devices is None:
            # Backward-compatible single-device shape.
            device_id = data.get("device_id")
            if not isinstance(device_id, str) or not device_id.strip():
                raise ValueError(
                    "config/device.json: expected 'devices' (D layout) "
                    "or a non-empty top-level 'device_id'"
                )
            devices = [{"device_id": device_id}]
            data = {**data, "devices": devices}

        if not isinstance(devices, list) or not devices:
            raise ValueError("config/device.json: devices must be a non-empty list")
        for item in devices:
            if not isinstance(item, dict):
                raise ValueError("config/device.json: each device must be an object")
            device_id = item.get("device_id")
            if not isinstance(device_id, str) or not device_id.strip():
                raise ValueError("config/device.json: every device needs a non-empty device_id")
        return data

    def _paths(self, config: dict[str, Any]) -> tuple[Path, Path]:
        telemetry = config.get("telemetry") or {}
        logs = config.get("logs") or {}
        telemetry_file = telemetry.get("file", "readings.jsonl")
        log_file = logs.get("file", "collector.log")

        # Keep paths inside the registered resource roots; D uses file names,
        # not arbitrary relative paths.
        if Path(telemetry_file).name != telemetry_file:
            raise ValueError("config/device.json: telemetry.file must be a file name")
        if Path(log_file).name != log_file:
            raise ValueError("config/device.json: logs.file must be a file name")

        return (
            self.root / "telemetry" / telemetry_file,
            self.root / "logs" / log_file,
        )

    # ------------------------------------------------------------------
    # sampling
    # ------------------------------------------------------------------
    def sample_once(self, *, cached_config=None) -> list[dict[str, Any]]:
        config = self.load_config() if cached_config is None else cached_config
        telemetry_path, log_path = self._paths(config)

        if not telemetry_path.exists():
            raise FileNotFoundError(
                f"pre-created telemetry file missing: {telemetry_path}; "
                "run the trusted preparation step first"
            )
        if not log_path.exists():
            raise FileNotFoundError(
                f"pre-created log file missing: {log_path}; "
                "run the trusted preparation step first"
            )

        records: list[dict[str, Any]] = []
        for index, device in enumerate(config["devices"]):
            device_id = device["device_id"]
            if self.device_id and device_id != self.device_id:
                continue

            if device.get("bus") == "modbus-tcp":
                if self.meter is None:
                    raise ValueError("Modbus TCP requires a registered meter")
                reading = self.meter.read(device["address"])
                records.append({
                    "schema_version": SCHEMA_VERSION, "record_id": f"rec-{uuid.uuid4().hex[:12]}",
                    "source_time": utc_now(), "device_id": device_id,
                    "source_type": "synthetic", **reading,
                })
                continue
            if self.meter is not None:
                raise ValueError("Registered TCP meter does not match configured bus")
            nominal = float(config.get("nominal_voltage_v", 220.0))
            phase = time.time() / 7.0 + index * 0.7
            voltage = nominal + 1.5 * math.sin(phase)
            current = 1.0 + 0.2 * math.sin(phase + 1.1)
            record = {
                "schema_version": SCHEMA_VERSION,
                "record_id": f"rec-{uuid.uuid4().hex[:12]}",
                "source_time": utc_now(),
                "device_id": device_id,
                "voltage_v": round(voltage, 3),
                "current_a": round(current, 3),
                "active_power_kw": round(voltage * current / 1000.0, 4),
                "quality": "valid",
                "source_type": "synthetic",
            }
            records.append(record)

        if not records:
            raise ValueError(f"no configured device matches device_id={self.device_id!r}")

        with telemetry_path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")

        with log_path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(
                    json.dumps(
                        {
                            "ts": record["source_time"],
                            "event": "sample",
                            "pid": os.getpid(),
                            "device_id": record["device_id"],
                            "record_id": record["record_id"],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        return records

    def run(self, iterations: int | None = None, interval_s: float | None = None) -> int:
        config = self.load_config()
        if interval_s is None:
            interval_s = float(config.get("sample_interval_s", 1))
        count = 0
        try:
            while iterations is None or count < iterations:
                self.sample_once()
                count += 1
                if iterations is None or count < iterations:
                    time.sleep(max(0.0, float(interval_s)))
        except KeyboardInterrupt:
            pass
        return count

    # ------------------------------------------------------------------
    # health
    # ------------------------------------------------------------------
    def _tail_record(self, telemetry_path: Path) -> tuple[dict[str, Any] | None, str | None]:
        if not telemetry_path.exists():
            return None, f"telemetry file missing: {telemetry_path}"
        last_line = ""
        try:
            with telemetry_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        last_line = line
        except OSError as exc:
            return None, f"cannot read telemetry: {exc}"
        if not last_line:
            return None, "telemetry file is empty"
        try:
            record = json.loads(last_line)
        except json.JSONDecodeError as exc:
            return None, f"last telemetry record is not JSON: {exc}"
        if not isinstance(record, dict):
            return None, "last telemetry record is not an object"
        return record, None

    def _count_records(self, telemetry_path: Path) -> int:
        if not telemetry_path.exists():
            return 0
        count = 0
        with telemetry_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    count += 1
        return count

    def health(self) -> HealthReport:
        checks: list[Check] = []
        last_ts: str | None = None
        sample_count = 0

        config_ok = False
        config: dict[str, Any] | None = None
        try:
            config = self.load_config()
            config_ok = True
            checks.append(Check("config", True, "config/device.json readable"))
        except Exception as exc:  # noqa: BLE001 - health must report, not crash
            checks.append(Check("config", False, str(exc)))

        telemetry_path = self.root / "telemetry" / "readings.jsonl"
        log_path = self.root / "logs" / "collector.log"
        if config is not None:
            try:
                telemetry_path, log_path = self._paths(config)
            except Exception as exc:  # noqa: BLE001
                checks.append(Check("paths", False, str(exc)))

        record, error = self._tail_record(telemetry_path)
        telemetry_ok = False
        if record is None:
            checks.append(Check("telemetry", False, error or "no telemetry"))
        else:
            try:
                sample_count = self._count_records(telemetry_path)
                ts = record.get("source_time")
                if not isinstance(ts, str):
                    raise ValueError("source_time missing")
                age = (datetime.now(timezone.utc) - parse_utc(ts)).total_seconds()
                last_ts = ts
                if age > self.max_age_s:
                    checks.append(Check("telemetry", False, f"last sample is {age:.0f}s old"))
                elif record.get("quality") != "valid":
                    checks.append(Check("telemetry", False, f"quality={record.get('quality')!r}"))
                else:
                    telemetry_ok = True
                    checks.append(Check("telemetry", True, f"last sample age {age:.1f}s"))
            except Exception as exc:  # noqa: BLE001
                checks.append(Check("telemetry", False, f"invalid last record: {exc}"))

        log_ok = False
        try:
            if not log_path.exists():
                checks.append(Check("log", False, f"pre-created log missing: {log_path}"))
            elif not os.access(log_path, os.W_OK):
                checks.append(Check("log", False, f"log not writable: {log_path}"))
            else:
                log_ok = True
                checks.append(Check("log", True, "pre-created log writable"))
        except Exception as exc:  # noqa: BLE001
            checks.append(Check("log", False, f"log check failed: {exc}"))

        if not config_ok:
            status = "unhealthy"
        elif telemetry_ok and log_ok:
            status = "healthy"
        else:
            status = "degraded"

        return HealthReport(
            status=status,
            checks=checks,
            last_reading_ts=last_ts,
            sample_count=sample_count,
            generated_at=utc_now(),
        )
