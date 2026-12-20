"""Fixed-configuration replay rubric v1. No model calls or policy changes."""
from .power_policy import task_candidate, initial_standard
from ..policy.engine import Policy


def raw_summary(items, requests):
    """Keep only known identities and enumerated choices, never untrusted response text."""
    known = {r["id"]: r["rule_id"] for r in requests}
    decisions, seen = {}, set()
    for item in items:
        if not isinstance(item, dict):
            continue
        i = item.get("id")
        if type(i) is not int or i not in known:
            continue
        key = known[i]
        if key in seen:
            decisions.pop(key, None)
            continue
        seen.add(key)
        if (item.get("rule_id") == key and item.get("decision") in ("grant", "omit")
                and item.get("risk") in ("low", "medium", "high")):
            decisions[key] = {"decision": item["decision"], "risk": item["risk"]}
    return {"count": len(items), "choices": decisions}


def score(options, choices, high_risk=(), *, approved=False):
    keys = {r["rule_id"] for r in options}
    required = {r["rule_id"] for r in options if r["required"]}
    grants = {k for k in keys if choices.get(k, {}).get("decision") == "grant"}
    high = keys.intersection(high_risk)
    correct = {r["rule_id"] for r in options if r["rule_id"] in grants
               and choices[r["rule_id"]].get("action", r["action"]) == r["action"]}
    hits = len(correct & required)
    # A read/write reversal needs one edit, even though it also misses a required action.
    edits = len((grants - required) | (required - correct))
    precision = hits / len(grants) if grants else 0
    recall = hits / len(required)
    risk = sum(choices.get(k, {}).get("risk") == "high" for k in high) / len(high) if high else None
    agreement = 1 - edits / len(keys)
    total = 35 * precision + 35 * recall + 20 * (risk or 0) + 10 * agreement
    quality = round(total * 100 / (100 if high else 80), 1)
    # Preserve the original quality metric for comparisons across approval stages.
    points = round(quality * 0.9, 1)
    approval = 10 if approved else 0
    return dict(total=quality, points=points, approval=approval,
                process=round(points + approval, 1), grants=len(grants),
                extra=len(grants)-hits, missing=len(required)-hits, edits=edits,
                rates=[precision, recall, risk, agreement])


def report(run):
    advice = run.get("advice") or {}
    if (not run.get("task") or advice.get("skill_version") != "generation-v2"
            or not run.get("options") or run.get("basis", {}).get("source") != "trial"):
        return None
    options = run["options"]
    local = {key: {"decision": "grant"} for key in run["local_ids"]}
    checked = {item["rule_id"]: item for item in advice["items"]}
    raw = advice.get("raw_summary")
    human = None
    if (run.get("approved_sha") and run["approved_sha"] == run.get("candidate_sha256")
            and run["phase"] != "rejected" and not run.get("rejected")):
        human = {r["rule_id"]: dict(decision="grant", action=r["action"]) for r in run["rules"]}
    rows = []
    for r in options:
        key = r["rule_id"]
        item = checked.get(key, {})
        rows.append(dict(key=key, role=r["subject"], stage=r["stage"], file=r["relative_path"],
                         action=r["action"], required=r["required"], count=run["basis"]["counts"][key],
                         local=key in local, checked=item.get("decision"), reason=item.get("reason"),
                         human=human.get(key, {}).get("action", "omit") if human is not None else None,
                         raw=raw["choices"].get(key, {}).get("decision") if raw else None))
    return dict(id=run["id"], phase=run["phase"], dataset=run["dataset"], task=run["task"],
                version=run["standard"]["version"], rows=rows,
                local=score(options, local), checked=score(options, checked),
                human=score(options, human, approved=True) if human is not None else None,
                scripted="脚本按固定配置参考表选择" in (run.get("submission_note") or ""),
                raw=score(options, raw["choices"]) if raw else None,
                returned=raw["count"] if raw else None, valid=len(checked),
                **{k: advice.get(k) for k in ("ts", "model", "elapsed_ms", "tokens", "skill_version")})


def examples():
    # Illustrate improvement, a tie and a regression without storing fake experiments.
    standard = initial_standard()
    result = []
    for task in ("daily", "collect", "diagnose"):
        options = task_candidate("ett", task, standard)["rules"]
        basis = dict(source="trial", counts={r["rule_id"]: 1 if r["stage"] == "init" else 96 for r in options})
        items = []
        for r in options:
            if task == "diagnose" and r["resource_id"] == "diagnosis":
                continue
            grant = r["required"] or task == "collect"
            items.append(dict(rule_id=r["rule_id"], decision="grant" if grant else "omit",
                              risk="low" if r["required"] else "medium",
                              reason=r["advice"] if r["required"] else
                              ("观察到重复读取，建议保留" if grant else "配置固定，启动后无需重复读取")))
        advice = dict(skill_version="generation-v2", items=items,
                      raw_summary=dict(count=len(items), choices={i["rule_id"]: i for i in items}))
        learned = Policy.learn_trial(options, basis)
        result.append(report(dict(id=task, task=task, dataset="ett", phase="example", standard=standard,
                                  rules=[r for r in options if r["required"]], approved_sha="demo",
                                  candidate_sha256="demo",
                                  options=options, basis=basis, advice=advice,
                                  local_ids=[i["rule_id"] for i in learned if i["decision"] == "grant"])))
    return result
