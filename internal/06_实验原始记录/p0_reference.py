"""Offline policy oracle. Keep task expectations independent of catalog output."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"src"))

from gateguard.platform.power_policy import task_candidate
from gateguard.policy.engine import Policy

# Fixed replay, no active configuration refresh job. One device window.
collect = {
    ("collector","init","config","device.json","read"),
    ("collector","collector","telemetry","readings.jsonl","write"),
    ("collector","collector","logs","collector.log","write"),
}
daily = collect | {
    ("analyzer","analyzer","telemetry","readings.jsonl","read"),
    ("analyzer","analyzer","analysis","summary.json","write"),
    ("reporter","reporter","analysis","summary.json","read"),
    ("reporter","reporter","reports","summary.txt","write"),
}
diagnose = daily | {
    ("diagnostician","diagnostician","slice","interval.jsonl","read"),
    ("diagnostician","diagnostician","diagnosis","diagnosis.json","write"),
}
reread = ("collector","collector","config","device.json","read")


def key(r):
    return tuple(r[k] for k in ("subject","stage","resource_id","relative_path","action"))


if __name__ == "__main__":
    print("task refresh_events reference grants extra missing precision recall")
    for task, expected in (("collect",collect), ("daily",daily), ("diagnose",diagnose)):
        options = task_candidate("uci235",task)["rules"]
        for n in (0,1):
            counts = {r["rule_id"]: n if key(r)==reread else int(key(r) in expected) for r in options}
            result = Policy.learn_trial(options,dict(source="trial",counts=counts))
            granted = {r["rule_id"] for r in result if r["decision"]=="grant"}
            actual = {key(r) for r in options if r["rule_id"] in granted}
            hits = len(actual & expected)
            print(task,n,len(expected),len(actual),len(actual-expected),len(expected-actual),
                  f"{hits/len(actual):.1%}" if actual else "-",f"{hits/len(expected):.1%}")
