from pathlib import Path
import json
import runpy

import pytest

ROOT = Path(__file__).resolve().parents[1]
summarize = runpy.run_path(str(ROOT/"scripts/summarize_bench.py"))["summarize"]


def receipts():
    folder = ROOT/"internal/06_实验原始记录/bench-20261214"
    return [json.loads((folder/name).read_bytes()) for name in ("performance.json","recovery.json")]


def test_both_blocks_match_published_summary():
    folder = ROOT/"internal/06_实验原始记录/bench-20261214"
    combine = runpy.run_path(str(ROOT/"scripts/summarize_bench.py"))["combine"]
    rows, recovery = receipts()
    result = combine(rows,json.loads((folder/"diagnostic.json").read_bytes()),recovery)
    continuity = runpy.run_path(str(ROOT/"scripts/summarize_bench.py"))["continuity"]
    raw = json.loads((folder/"continuity.json").read_bytes())
    result["continuity"] = continuity(raw)
    assert result == json.loads((folder/"summary.json").read_bytes())
    raw[0]["lost"] = 1
    with pytest.raises(ValueError):
        continuity(raw)
    assert result["probes"] == 84
    assert result["protected_samples"] == 2688


def test_completed_timing_pairs():
    report = summarize(*receipts())
    assert report["guarded"]["pipeline_ms"]["n"] == 10
    assert report["control"]["read_us"]["n"] == 1000
    assert report["protected_samples"] == 1344
    assert report["probes"] == 42
    assert report["recovery_ms"]["n"] == 6


@pytest.mark.parametrize("fault", ["loss","incomplete","mixed","retry","recovery"])
def test_reject_invalid_receipts(fault):
    runs, recovery = receipts()
    if fault == "loss":
        runs[-1]["lost"] = 1
    elif fault == "incomplete":
        runs.pop()
    elif fault == "mixed":
        runs[3]["report_sha256"] = "bad"
    elif fault == "retry":
        runs[-1]["retries"] = 0
    else:
        recovery[0]["lost"] = 1
    with pytest.raises(ValueError):
        summarize(runs,recovery)
