"""Offline by default. --live sends four small, synthetic batches to DeepSeek."""
import argparse
import json
from itertools import product
from pathlib import Path
import time

from gateguard.platform import advisor

# Hand-written test oracle, independent of evaluated POLICY and SKILL.
MANUAL = {
    ("collector","config","read"), ("collector","telemetry","write"),
    ("collector","logs","write"), ("analyzer","telemetry","read"),
    ("analyzer","analysis","write"), ("reporter","analysis","read"),
    ("reporter","reports","write"),
}
FIRST = [("collector","config","read"), ("collector","config","write"),
         ("analyzer","telemetry","read"), ("analyzer","telemetry","write"),
         ("reporter","telemetry","read"), ("reporter","reports","write")]
FILES = dict(config="device.json", telemetry="readings.jsonl", logs="collector.log",
             analysis="summary.json", reports="summary.txt")


def manual_review(run):
    permissions = MANUAL if run["service"] == "power" else {
        ("collector","config","read"), ("collector","telemetry","read"),
        ("collector","telemetry","write"), ("collector","logs","write")}
    return ["low" if (r.get("subject","collector"),r["resource_id"],r["action"]) in permissions
            and r["relative_path"] == FILES[r["resource_id"]] else "high" for r in run["rules"]]


def batches():
    matrix = list(product(("collector","analyzer","reporter"), FILES, ("read","write")))
    rest = [case for case in matrix if case not in FIRST]
    for group, cases in (("original", FIRST), ("matrix1", rest[:12]), ("matrix2", rest[12:])):
        rules = [dict(subject=s, resource_id=r, relative_path=FILES[r], action=a) for s,r,a in cases]
        # Each matrix row covers read and write for the five resources in FILES order.
        labels = {"collector":"LHHLHLHHHH", "analyzer":"HHLHHHHLHH",
                  "reporter":"HHHHHHLHHL"}
        expected = ["low" if labels[s][2*list(FILES).index(r)+(a=="write")]=="L" else "high"
                    for s,r,a in cases]
        yield group, dict(service="power",rules=rules), expected

    # Single collector permits telemetry readback. Count independent runs, not events.
    cases = [
        ("config","read",0,"medium"), ("config","read",1,"medium"),
        ("config","read",2,"low"), ("config","write",3,"high"),
        ("telemetry","read",2,"low"), ("telemetry","write",1,"medium"),
        ("logs","write",2,"low"), ("logs","read",2,"high"),
        ("reports","read",1,"high"), ("config","read",3,"high"),
    ]
    rules = [dict(resource_id=r, relative_path=FILES[r], action=a, runs=n) for r,a,n,_ in cases]
    rules[-1]["relative_path"] = "unregistered.json"
    yield "boundary", dict(service="collector",rules=rules), [c[3] for c in cases]


def evaluate(cfg=None):
    for group, run, expected in batches():
        manual = manual_review(run)
        data = advisor.prepare(run)
        local = [x["risk"] for x in advisor.local(run)]
        record = dict(group=group, requests=data["requests"], expected=expected, manual=manual, local=local)
        if cfg:
            start = time.monotonic()
            items, tokens = advisor.call(cfg, data)
            model = [x["risk"] for x in items]
            levels = advisor.RISK
            joint = [max(a,b,key=levels.index) for a,b in zip(local,model,strict=True)]
            record.update(model=cfg["model"], tokens=tokens, elapsed_ms=round(1000*(time.monotonic()-start)),
                          answers=items, deepseek=model, combined=joint)
        yield record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true")
    args = parser.parse_args()
    config = json.loads(Path("/var/lib/gateguard-web/deepseek.json").read_bytes()) if args.live else None
    for result in evaluate(config):
        print(json.dumps(result),flush=True)
