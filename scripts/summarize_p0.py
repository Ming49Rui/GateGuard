"""Compare matched legacy and resident replays. No network or privileged access."""
import json
from pathlib import Path
import sys

from summarize_bench import dist, metrics, require


def block(records, shared):
    env, *trials = records
    require(len(trials)==26 and env["pairs"]==10, "incomplete benchmark")
    for i in range(11):
        a,b = trials[2*i:2*i+2]
        require([a["pair"], b["pair"]] == [i,i] and
                [a["protected"],b["protected"]] == [i%2==0, i%2!=0], "missing pair")
    require([x["disconnect_at"] for x in trials[-4:]]==[0,12,47,95], "missing fault cases")
    for x in trials:
        require(x["samples"]==96 and x["retries"]==int(x["pair"]==-1)
                and len(x["read_ns"])==100 and len(x["batch_ns"])==12
                and sum(x["batch_ns"])==x["pipeline_ns"], "bad sample")
    protected = [x for x in trials if x["protected"]]
    require(len(protected)==15 and all(x["blocked"]==3 and x["lost"]==0 for x in protected),
            "audit mismatch")
    if shared:
        for i,x in enumerate(protected):
            require((x["epoch"],x["final_epoch"])==(2*i+1,2*i+2), "epoch mismatch")
    measured = [x for x in protected if x["pair"]>0]
    stats = metrics(measured)
    stats["setup_ms"] = dist(x["setup_ns"]/1e6 for x in measured)
    stats["guard_rss_mib"] = dist(x["guard_rss_kib"]/1024 for x in measured)
    if shared:
        stats["seal_ms"] = dist(x["seal_ns"]/1e6 for x in measured)
    return dict(guarded=stats,control=metrics([x for x in trials if not x["protected"] and x["pair"]>0]),
                events=sum(x["audit_events"] for x in protected[1:]),cold=env["cold"])


def summary(folder):
    old, new, hot = [json.loads((folder/f"{name}.json").read_bytes()) for name in ("legacy","optimized","hot")]
    require(all(old[0][k]==new[0][k] for k in ("kernel","cpus","mem_kib","python","source_sha256")),
            "benchmark environment mismatch")
    require(len({r["report_sha256"] for r in old[1:]+new[1:]})==1, "report changed")
    first, second = block(old,False), block(new,True)
    delta = {k:100*(second["guarded"][k]["median"]/v["median"]-1)
             for k,v in first["guarded"].items()}
    checks = hot[0]["checks"]
    require(len(checks)==23 and len(set(hot[0]["workers"].values()))==3,"hot update test incomplete")
    epoch = 1
    for r in checks:
        if r["elapsed_us"] is not None:
            epoch += 1
        require(r["epoch"]==epoch and r["restricted"]==(epoch%2==0), "hot update mismatch")
    require(epoch==21 and sum(x["operation"]=="rejected" for x in checks)==2, "rollback test incomplete")
    return dict(legacy=first,optimized=second,change_pct=delta,
                hot_us=dist(x["elapsed_us"] for x in checks if x["elapsed_us"] is not None))


if __name__=="__main__":
    print(json.dumps(summary(Path(sys.argv[1])),indent=2))
