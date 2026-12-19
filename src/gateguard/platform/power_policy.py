"""Permission ceiling for the isolated power replay only."""
import hashlib
import json
from pathlib import Path
import re

FILES = dict(config="device.json", telemetry="readings.jsonl", logs="collector.log",
             analysis="summary.json", reports="summary.txt")
# Explicit test policy only. One prohibited read per role.
POLICY = {
    "collector": ({"config": 0, "telemetry": 1, "logs": 1}, "reports"),
    "analyzer": ({"telemetry": 0, "analysis": 1}, "config"),
    "reporter": ({"analysis": 0, "reports": 1}, "telemetry"),
}


STANDARD = "power-2"


def candidate(reload_config=False):
    """Only the collector's mid-run configuration refresh is discretionary."""
    rules = []
    for role, (allowed, _) in POLICY.items():
        for key, action in allowed.items():
            stage = "init" if key == "config" else role
            rules.append(dict(subject=role, resource_id=key, relative_path=FILES[key],
                              action=("read", "write")[action], stage=stage,
                              rule_id=f"{role}-{stage}-{key}", advice="必要 · 启动读取" if stage == "init" else "必要 · 业务运行"))
    if reload_config:
        rules.append(dict(rules[0], rule_id="collector-collector-config", stage="collector",
                          advice="可选 · 采集期间重新读取配置"))
    raw = json.dumps([STANDARD, rules], sort_keys=True).encode()
    return dict(rules=rules, sha256=hashlib.sha256(raw).hexdigest())


def resolve(sha):
    for enabled in (False, True):
        if candidate(enabled)["sha256"] == sha:
            return enabled
    raise ValueError("unknown power policy")


def observations(evidence):
    # Only verified successful events, never the deliberate forbidden reads.
    return {r["rule_id"]: evidence[r["subject"]]["access"].get(r["rule_id"], 0)
            for r in candidate(True)["rules"]}


def valid_counts(counts):
    return (isinstance(counts, dict) and set(counts) == {r["rule_id"] for r in candidate(True)["rules"]}
            and all(type(n) is int and 0 <= n <= 1000000 for n in counts.values()))


# The registered workers define a capability ceiling. Imported standards can
# narrow optional grants, never add executable paths or unregistered actions.
DATASETS = ("uci235", "synthetic", "ett", "kelmarsh")
def load_catalog(path):
    raw = json.loads(Path(path).read_text(encoding="utf8"))
    ids, files, roles = set(), {}, set()

    def symbol(k):
        return isinstance(k,str) and re.fullmatch("[a-z][a-z0-9_]{0,30}",k)

    for r in raw["rules"]:
        if set(r)!={"subject","stage","resource_id","relative_path","action","rule_id","required","advice"}:
            raise ValueError("资源字段异常")
        role,stage,resource = r["subject"],r["stage"],r["resource_id"]
        name = r["relative_path"]
        if (not all(map(symbol,(role,stage,resource))) or not isinstance(name,str)
                or not re.fullmatch("[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,79}",name)
                or files.setdefault(resource,name)!=name or r["action"] not in ("read","write")
                or type(r["required"]) is not bool or r["rule_id"]!=f"{role}-{stage}-{resource}"
                or r["rule_id"] in ids):
            raise ValueError("登记资源或权限编号无效")
        roles.add(role)
        ids.add(r["rule_id"])
    tasks = raw["tasks"]
    if not tasks or not 0 < len(files) <= 64:
        raise ValueError("登记资源数超过限制")
    for key,selected in tasks.items():
        if (not symbol(key) or not isinstance(selected,list) or not 1<=len(selected)<=8
                or len(set(selected))!=len(selected) or not set(selected)<=roles):
            raise ValueError("任务与角色不匹配")
    return {k:tuple(v) for k,v in tasks.items()},raw["rules"]


TASKS, _CATALOG = load_catalog(Path(__file__).with_name("power_catalog.json"))


def catalog():
    return [dict(r) for r in _CATALOG]


def initial_standard():
    return dict(version="1.0", tasks={
        task: [dict(rule_id=r["rule_id"], grade="required" if r["required"] else "optional",
                    basis=r["advice"]) for r in catalog() if r["subject"] in roles]
        for task,roles in TASKS.items()})


def validate_standard(standard):
    if (not isinstance(standard,dict) or set(standard)!={"version","tasks"}
            or not isinstance(standard["version"],str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}",standard["version"])
            or not isinstance(standard["tasks"],dict) or set(standard["tasks"])!=set(TASKS)):
        raise ValueError("标准版本或任务集合错误")
    for task,roles in TASKS.items():
        expected = {r["rule_id"]:r for r in catalog() if r["subject"] in roles}
        rows = standard["tasks"][task]
        if not isinstance(rows,list) or len(rows)!=len(expected):
            raise ValueError("规则不完整")
        for row in rows:
            if (not isinstance(row,dict) or set(row)!={"rule_id","grade","basis"}
                    or not isinstance(row["rule_id"],str) or row["rule_id"] not in expected
                    or not isinstance(row["basis"],str) or not row["basis"].isprintable()
                    or not row["basis"].strip() or len(row["basis"])>100):
                raise ValueError("重复或未知规则，或缺少有效依据")
            required = expected.pop(row["rule_id"])["required"]
            if row["grade"] not in (("required",) if required else ("optional","deny")):
                raise ValueError("不得删除必要权限或将可选项强制授予")


def _task_bundle(dataset, task, standard, rules):
    raw = json.dumps([dataset,task,standard,rules],sort_keys=True).encode()
    return dict(rules=rules,sha256=hashlib.sha256(raw).hexdigest())


def task_candidate(dataset, task, standard=None):
    if dataset not in DATASETS or task not in tuple(TASKS):
        raise ValueError("未知数据集或任务")
    if standard is None:
        standard = initial_standard()
    validate_standard(standard)
    spec = {row["rule_id"]:row for row in standard["tasks"][task]}
    rules = [dict(r,advice=spec[r["rule_id"]]["basis"]) for r in catalog()
             if r["rule_id"] in spec and spec[r["rule_id"]]["grade"]!="deny"]
    return _task_bundle(dataset, task, standard, rules)


def selected_candidate(dataset, task, rules, standard=None):
    """Keep registered identity checks, with human-selected read/write actions."""
    standard = initial_standard() if standard is None else standard
    choices = {r["rule_id"]:r for r in task_candidate(dataset,task,standard)["rules"]}
    if not isinstance(rules,list):
        raise ValueError("缺少权限清单")
    actual = {}
    for r in rules:
        if not isinstance(r,dict) or not isinstance(r.get("rule_id"),str):
            raise ValueError("权限规则格式错误")
        base = choices.get(r["rule_id"])
        if (not base or r["rule_id"] in actual or r.get("action") not in ("read","write")
                or {**r,"action":base["action"]} != base):
            raise ValueError("未知、重复或伪造的登记资源")
        actual[r["rule_id"]] = r
    return _task_bundle(dataset,task,standard,[actual[i] for i in choices if i in actual])


def choice_warnings(options,rules):
    actual = {r["rule_id"]:r for r in rules}
    result = []
    for base in options:
        r = actual.get(base["rule_id"])
        if r and r["action"] != base["action"]:
            result.append(dict(rule_id=base["rule_id"],kind="action_changed",
                message="人工授权偏离标准，所选动作没有本次试跑证据；原业务需要的动作可能缺失。"))
        elif base["required"] and not r:
            result.append(dict(rule_id=base["rule_id"],kind="missing_required",
                message="未授予标准建议的必要权限，任务可能失败。"))
    return result
