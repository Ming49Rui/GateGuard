"""Shared offline decision semantics. This module never enforces a syscall."""

import hashlib
import json
from collections.abc import Mapping

from gateguard.contracts import Decision, Profile, checked
from gateguard.contracts.access import matches
from gateguard.contracts.models import payload


def decide(event: Mapping, profile: Profile | Mapping) -> Decision:
    current = checked("Profile", profile)
    fact = payload(event)
    normalized = "normalized_id" in fact
    fact = checked("NormalizedEvent" if normalized else "Event", fact)
    requested = fact["operation"]
    result = {"schema_version": "3.1", "event_id": fact.get("event_id"),
              "operation_id": fact["operation_id"], "run_id": fact["run_id"],
              "backend": "offline", "requested_action": requested, "enforced": False,
              "rule_id": None, "policy_version": current["version"]}
    key = [current["profile_id"], fact.get("normalized_id", fact.get("event_id")), requested]
    result["decision_id"] = "offline:" + hashlib.sha256(json.dumps(key).encode()).hexdigest()[:20]
    if not normalized:
        reason, verdict = "NORMALIZATION_REQUIRED: raw path is not a verified logical resource", "unsupported"
    elif (fact["service_id"] != current["service_id"] or fact["subject_id"] not in current["scope"]["subjects"]
          or fact["resource_id"] not in current["scope"]["resources"]):
        reason, verdict = "OUT_OF_SCOPE: no protection claim for this subject/resource", "unsupported"
    elif requested not in current["scope"]["actions"]:
        reason, verdict = "ACTION_UNSUPPORTED: outside this profile's supported actions", "unsupported"
    elif fact["normalization_status"] != "usable" or fact["relative_path"] is None:
        reason, verdict = "UNRESOLVED: logical object not established", "unsupported"
    else:
        matched = [r for r in current["rules"] if r["subject_id"] == fact["subject_id"]
                   and r["resource"]["resource_id"] == fact["resource_id"]
                   and requested in r["actions"] and matches(r["resource"], fact["relative_path"])]
        if matched:
            chosen = sorted(matched, key=lambda r: r["rule_id"])[0]
            result["rule_id"] = chosen["rule_id"]
            reason, verdict = "MATCHED_ALLOW: offline rule match only", "allow"
        else:
            reason, verdict = "DEFAULT_DENY: no allow rule in the declared scope", "deny"
    return Decision({**result, "reason": reason, "verdict": verdict})
