"""Fixed permissions for the isolated power replay only."""
import hashlib
import json

FILES = dict(config="device.json", telemetry="readings.jsonl", logs="collector.log",
             analysis="summary.json", reports="summary.txt")
# Explicit test policy only. One prohibited read per role.
POLICY = {
    "collector": ({"config": 0, "telemetry": 1, "logs": 1}, "reports"),
    "analyzer": ({"telemetry": 0, "analysis": 1}, "config"),
    "reporter": ({"analysis": 0, "reports": 1}, "telemetry"),
}


def candidate():
    rules = [{"subject": role, "resource_id": key, "relative_path": FILES[key],
              "action": ("read", "write")[action], "advice": role + " · 固定实验权限"}
             for role, (allowed, _) in POLICY.items() for key, action in allowed.items()]
    return {"rules": rules, "sha256": hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()}
