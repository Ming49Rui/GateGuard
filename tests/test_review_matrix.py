import runpy
from pathlib import Path

from gateguard.platform.experiments import _rules


def test_matrix():
    bench = runpy.run_path(str(Path(__file__).resolve().parents[1]/"deploy/platform/benchmark_advisor.py"))
    rows = list(bench["evaluate"]())
    assert sum(len(r["local"]) for r in rows) == 40
    assert all(r["local"] == r["expected"] for r in rows)
    assert sum(x != y for r in rows for x,y in zip(r["manual"],r["expected"])) == 3


def test_action_support():
    rule = dict(resource=dict(resource_id="telemetry",relative_path="readings.jsonl",match="exact"),
                subject_id="collector", effect="allow", actions=["read","write"],
                sources=[dict(operation="read",run_id="a"),dict(operation="read",run_id="a"),
                         dict(operation="read",run_id="b"),dict(operation="write",run_id="a")])
    rows = _rules({"rules":[rule]})
    assert [(r["runs"],r["observations"]) for r in rows] == [(2,3),(1,1)]
    rule["sources"] = [dict(run_id="a")]
    assert all(r["runs"] == 0 for r in _rules({"rules":[rule]}))
