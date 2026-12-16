"""Validate raw GateGuard benchmark receipts and compute an unrounded summary."""
from collections import Counter
import json
from math import ceil
from pathlib import Path
from statistics import median
import sys


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def dist(seq):
    values = sorted(seq)
    return dict(n=len(values), median=median(values), p95=values[ceil(.95*len(values))-1],
                minimum=values[0], maximum=values[-1])


def metrics(group):
    return dict(pipeline_ms=dist(r["pipeline_ns"]/1e6 for r in group),
                samples_s=dist(96e9/r["pipeline_ns"] for r in group),
                wall_ms=dist(r["wall_ns"]/1e6 for r in group),
                cpu_ms=dist(r["cpu_ms"] for r in group),
                rss_mib=dist((r["worker_rss_kib"]+r["guard_rss_kib"]+r["supervisor_rss_kib"])/1024 for r in group),
                batch_ms=dist(t/1e6 for r in group for t in r["batch_ns"]),
                read_us=dist(t/1000 for r in group for t in r["read_ns"]))


def summarize(performance, recovery):
    env, *rows = performance
    pairs = env["pairs"]
    require(pairs >= 2 and pairs % 2 == 0, "invalid pair count")
    require(len(rows) == 2*(pairs+1)+4, "missing runs")
    require(len({r["report_sha256"] for r in rows}) == 1, "inconsistent reports")
    for r in rows:
        require(r["samples"] == 96 and len(r["batch_ns"]) == 12 and len(r["read_ns"]) == 100,
                "incomplete trial")
        require(sum(r["batch_ns"]) == r["pipeline_ns"] and min(r["read_ns"]) > 0, "timer mismatch")
        require(r["retries"] == int(r["disconnect_at"] is not None), "retry mismatch")
        if r["protected"]:
            require(r["blocked"] == 3 and r["lost"] == 0 and r["audit_events"] > 3, "audit mismatch")
    faults = [r for r in rows if r["pair"] == -1]
    require(all(r["protected"] for r in faults) and sorted(r["disconnect_at"] for r in faults)==[0,12,47,95],
            "missing disconnect cases")
    for i in range(pairs+1):
        pair = [r for r in rows if r["pair"] == i]
        require([(r["order"],r["protected"]) for r in pair] == [(0,i%2==0),(1,i%2!=0)]
                and all(r["disconnect_at"] is None for r in pair), "invalid pairing")
    sample = [r for r in rows if r["pair"] > 0]
    control = [r for r in sample if not r["protected"]]
    guarded = [r for r in sample if r["protected"]]
    verified = guarded + faults
    require(Counter(r["scenario"] for r in recovery) == {"inject":3,"fallback":3}, "recovery runs incomplete")
    for r in recovery:
        fallback = r["scenario"] == "fallback"
        require(r["state"] == "restored" and r["lost"] == r["audit_lost"] == 0 and
                r["point"] == ("baseline" if fallback else "periodic") and r["rejected"] == int(fallback)
                and r["passed"] == r["total"] > 0 and r["replayed"] > 0, "recovery failed")
    return dict(environment=env, control=metrics(control), guarded=metrics(guarded),
                paired_pipeline_delta_pct=dist(100*(b["pipeline_ns"]/a["pipeline_ns"]-1)
                                                for a,b in zip(control,guarded)),
                protected_runs=len(verified), protected_samples=sum(r["samples"] for r in verified),
                probes=sum(r["blocked"] for r in verified),
                audit_events=sum(r["audit_events"] for r in verified),
                recovery_ms=dist(r["rto_ms"] for r in recovery),
                replayed=sum(r["replayed"] for r in recovery))


def combine(first, second, recovery):
    # Validate each block before combining. Each block has its own warm-up.
    a = summarize(first, recovery)
    b = summarize(second, recovery)
    require(all(first[0][k]==second[0][k] for k in ("source_sha256","kernel","python","cpus","pairs")),
            "environment changed")
    require(first[1]["report_sha256"] == second[1]["report_sha256"], "replay output changed")
    timing = [r for rows in (first,second) for r in rows[1:] if r["pair"]>0]
    protected = [r for r in timing if r["protected"]]
    diag = [r for r in second[1:] if r["pair"]>0 and r["protected"]]
    phases = {key.replace("_ns","_ms"):dist(r[key]/1e6 for r in diag) for key in
              ("setup_ns","workers_ready_ns","pipeline_ns","worker_exit_ns","cleanup_ns")}
    phases["guard_cpu_ms"] = dist(sum(r["daemon_cpu_ms"].values()) for r in diag)
    phases["setup_share_pct"] = dist(100*r["setup_ns"]/r["wall_ns"] for r in diag)
    delta = dist(100*(b1["pipeline_ns"]/a1["pipeline_ns"]-1) for a1,b1 in
                 zip([r for r in timing if not r["protected"]],protected))
    return dict(blocks=[a,b], control=metrics([r for r in timing if not r['protected']]), guarded=metrics(protected),
                protected_diagnostic=phases, paired_pipeline_delta_pct=delta,
                **{k:a[k]+b[k] for k in ("protected_runs","protected_samples","probes","audit_events")},
                recovery_ms=a["recovery_ms"], replayed=a["replayed"])


def continuity(records):
    require(len(records)==1, "expected one continuity run")
    run = records[0]
    windows = run["windows"]
    require(len(windows)==6 and all(w["seconds"]>=10*(i+1) and w["events"]>=1560
                                   for i,w in enumerate(windows)), "incomplete access windows")
    require((run["reads"],run["blocked"],run["lost"])==(9000,360,0), "continuity verification failed")
    return dict(seconds=windows[-1]["seconds"], normal_reads=run["reads"], blocked=run["blocked"],
                audit_events=sum(w["events"] for w in windows), lost=run["lost"],
                rss_kib=dist(w["rss_kib"] for w in windows))


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    result = combine(*(json.loads((folder/name).read_bytes()) for name in
                       ("performance.json","diagnostic.json","recovery.json")))
    result["continuity"] = continuity(json.loads((folder/"continuity.json").read_bytes()))
    print(json.dumps(result,indent=2))
