import json
from pathlib import Path

import pytest

from gateguard.power import Meter, VALUES, replay


def lines(path):
    return [json.loads(row) for row in path.read_text(encoding="utf8").splitlines()]


def test_two_meters_with_disconnect(tmp_path):
    source = Path(__file__).resolve().parents[1] / "data/inputs/pwr-n2-holdout-001/readings.jsonl"
    root = tmp_path / "run"
    result = replay(source, root, 12)
    assert result["quality"] == {"valid": 83, "missing": 8, "invalid": 5}
    assert len(set(result["pids"].values())) == 3
    assert result["synthetic"] and not result["enforced"]
    actual = lines(root / "telemetry/readings.jsonl")
    assert len(actual) == len(lines(source)) == 96
    for item, expected in zip(actual, lines(source)):
        for key in ("device_id", "quality", *VALUES):
            assert item[key] == expected[key]
    retries = [e["index"] for e in lines(root / "logs/collector.log") if e["event"] == "retry"]
    assert retries == [12]
    assert "219.668 V" in (root / "reports/summary.txt").read_text(encoding="utf8")
    with pytest.raises(FileExistsError):
        replay(source, root)


def test_measured_replay(tmp_path):
    source = Path(__file__).resolve().parents[1] / "data/public/uci235-20061217.jsonl"
    root = tmp_path / "measured"
    result = replay(source, root, 12)
    assert not result["synthetic"] and result["quality"] == {"valid":96}
    assert result["demand"] == dict(energy_kwh=56.5076, peak_kw=5.1257, peak_at="10:30",
                                    high_periods=5, longest_minutes=180, high_now=False)
    for expected, actual in zip(lines(source), lines(root/"telemetry/readings.jsonl"), strict=True):
        assert expected.items() <= actual.items()
    tampered = tmp_path / source.name
    tampered.write_bytes(source.read_bytes() + b" ")
    with pytest.raises(ValueError, match="unverified"):
        replay(tampered, tmp_path/"unverified")


def test_demand_gaps():
    from gateguard.power import Demand
    demand = Demand()
    for minute, quality in [("00:00","valid"),("00:15","missing"),("00:30","valid"),
                            ("01:00","valid"),("01:15","valid")]:
        demand.update(dict(source_time="2006-12-17T"+minute+":00+01:00",
                           quality=quality, active_power_kw=3))
    assert demand.summary()["energy_kwh"] == 3
    assert demand.summary()["longest_minutes"] == 30
    assert demand.summary()["high_periods"] == 1


def test_persistent_disconnect(monkeypatch):
    attempts = []

    def offline(*args, **kwargs):
        raise ConnectionError()

    monkeypatch.setattr("gateguard.power.socket.create_connection", offline)
    meter = Meter(12345, lambda index, attempt: attempts.append(attempt))
    with pytest.raises(ConnectionError):
        meter.read(1)
    assert attempts == [1, 2] and meter.index == 0
