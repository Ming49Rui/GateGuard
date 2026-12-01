"""GateGuard D：电力业务输入、正常场景 manifest 与 fixture run 包（契约 3.1）。

任务 D 负责 `data/inputs/`、`data/workloads/`、`data/manifests/normal/`、
`docs/data-normal.md` 与自己采集的 `data/raw/normal/<run_id>/`（见 08 §4、
12 §3 与 04_D 角色提示词）。本工具是这些目录的唯一生成入口。

它能做什么
----------
``inputs``    用固定 seed 生成小批 synthetic 电力输入：CSV 源文件 → UTF-8 JSONL、
              input-provenance.json、行映射与预建的 live 目录（config/telemetry/logs）。
``manifests`` 生成正常场景载荷：workload 配置、五个规格载荷副本（取自 B 的同字节
              fixture 规格）、四个 ScenarioManifest。
``runs``      按 manifest 组装 fixture run 包（events/outcomes/manifest/metadata/
              初始与最终文件事实/specs/checksums），供 F 的质检与 B 的校验先跑通。
``verify``    重算全部确定性产物并比对 hash，调用 F 的 run 质检与 B 的模型校验。
``all``       依次执行 inputs → manifests → runs → verify。

诚实性边界（必须保持）
----------------------
* 这里产生的一切都是 **fixture / synthetic**：没有 Ubuntu、没有内核、没有真实
  系统调用。run 包内 ``evidence_kind=fixture``、``metadata.notes`` 与
  ``docs/data-normal.md`` 都必须保留这一说明，不能当作真实 Linux 采集结果。
* 电力数值不提供权限真值；``device_id`` 不产生任何权限；电压异常不标成越权。
* 上游输入不因规则效果不好而删改；缺测/非法记录按场景固定规则**保留并标记**。
* 生成器只在目标目录不存在时写入；``--force`` 才覆盖已生成产物。
* 规格载荷直接复制 B 的 fixture 规格（同字节、同 hash），D 不另造权限依据。

用法::

    python 04_D_正常数据/scripts/data/prepare_power.py all
    python 04_D_正常数据/scripts/data/prepare_power.py inputs --force
    python 04_D_正常数据/scripts/data/prepare_power.py verify

默认输出根是 ``04_D_正常数据/data/{inputs,workloads,manifests/normal,raw/normal}``，
与 cwd 无关；要交给 C/F 时可用 ``--inputs-root`` 等参数指到仓库其它位置。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NoReturn

def _find_repo(start: Path) -> Path:
    """向上找仓库根（含 .git 或 src/gateguard 的目录）；找不到时退回 D 文件夹的上一层。"""
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists() or (candidate / "src" / "gateguard").is_dir():
            return candidate
    return start.parent


HERE = Path(__file__).resolve()
#: 本文件在 04_D_正常数据/scripts/data/ 下：按组长要求，D 的产物全部留在 04_D_正常数据/ 内
D_ROOT = HERE.parents[2]
REPO = _find_repo(HERE.parent)
SCHEMA_VERSION = "3.1"
TOOL_VERSION = "0.1.0"
GENERATOR = "D-prepare-power"
GENERATOR_VERSION = "D-prepare-power-0.1.0"

#: 与 B 的 fixture 规格、C 的预建 live 根保持一致的固定值
LIVE_ROOT = "/srv/gateguard/live"
CGROUP_PATH = "/sys/fs/cgroup/gateguard-fixture"
CLOCK_ID = "fixture-clock-d"
SANDBOX_ID = "fixture-sandbox-d"
SERVICE_ID = "collector"
BASIS_DOC = "basis/collector-duty.md"
BUSINESS_SPEC_ID = "collector-duty"
SPEC_VERSION = "1"

SPEC_IDS = {
    "subject_catalog": "subjects-collector",
    "resource_catalog": "resources-collector",
    "business_spec": BUSINESS_SPEC_ID,
    "learning_constraints": "collector-boundaries",
    "evaluation_inventory": "collector-checks",
}

EXIT_OK = 0
EXIT_DATA_INVALID = 2


def utc(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def fail(message: str, code: int = EXIT_DATA_INVALID) -> NoReturn:
    print(f"[错误] {message}", file=sys.stderr)
    raise SystemExit(code)


def json_bytes(value: Any) -> bytes:
    """与 B 的 io.write_json 一致：排序键、2 空格缩进、UTF-8、LF、末尾换行。"""
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def jsonl_bytes(rows: list[dict]) -> bytes:
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows).encode("utf-8")


def write_file(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def show(path: Path) -> str:
    """尽量显示仓库相对路径，拿不到时退回原字符串。"""
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return str(path)


def prepare_dir(path: Path, force: bool, what: str) -> None:
    if path.exists():
        if not force:
            fail(f"{what} 已存在：{show(path)}；确认要重建时加 --force")
        shutil.rmtree(path)


def ref(root: Path, relative: str, identity: str, version: str = SPEC_VERSION) -> dict:
    """{id, version, path, sha256} 引用；hash 取文件原始字节。"""
    return {"id": identity, "version": version, "path": relative,
            "sha256": sha256_bytes((root / relative).read_bytes())}


def write_checksums(root: Path) -> None:
    """08 §9.3：覆盖包内全部文件（不含自身），`<sha256><两空格><相对路径>`。"""
    lines = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "checksums.sha256":
            rel = path.relative_to(root).as_posix()
            lines.append(f"{sha256_bytes(path.read_bytes())}  {rel}\n")
    (root / "checksums.sha256").write_bytes("".join(lines).encode("utf-8"))


# ---------------------------------------------------------------------------
# 输入计划：三个互相独立的小批 synthetic 输入
# ---------------------------------------------------------------------------
# 三个输入的 seed / 设备 / 时段 / 质量瑕疵都不同，保证：
#   * 正常规则生成与独立正常检查不共用输入（12 §6.1 防泄漏）；
#   * 输入量变化有实际差异，不是换 seed 复制同一轨迹（12 §3.2）。

INPUT_PLANS: dict[str, dict[str, Any]] = {
    "pwr-n1-train-001": {
        "seed": 1001,
        "devices": ["meter-01", "meter-02"],
        "records": 240,
        "interval_s": 900,
        "start": "2026-11-24T00:00:00Z",
        "missing_every": None,
        "invalid_every": None,
        "purpose": "正常生命周期与持续采样的主输入（启动与重启共用）",
        "voltage_base": {"meter-01": 220.0, "meter-02": 220.5},
        "current_base": {"meter-01": 2.40, "meter-02": 3.10},
        "power_base": {"meter-01": 0.52, "meter-02": 0.67},
    },
    "pwr-n2-holdout-001": {
        "seed": 2002,
        "devices": ["meter-01", "meter-02"],
        "records": 96,
        "interval_s": 900,
        "start": "2026-11-26T00:00:00Z",
        "missing_every": 11,
        "invalid_every": 17,
        "purpose": "独立正常检查：含缺测与非法输入，不参与规则生成",
        "voltage_base": {"meter-01": 219.4, "meter-02": 221.2},
        "current_base": {"meter-01": 1.95, "meter-02": 2.65},
        "power_base": {"meter-01": 0.41, "meter-02": 0.58},
    },
    "pwr-n3-short-001": {
        "seed": 3003,
        "devices": ["meter-01", "meter-02"],
        "records": 24,
        "interval_s": 900,
        "start": "2026-11-27T12:00:00Z",
        "missing_every": 9,
        "invalid_every": None,
        "purpose": "换输入场景：时段、量级与另两份输入不同",
        "voltage_base": {"meter-01": 222.6, "meter-02": 218.9},
        "current_base": {"meter-01": 4.20, "meter-02": 1.40},
        "power_base": {"meter-01": 0.88, "meter-02": 0.30},
    },
}

INPUT_FIELDS = ("record_id", "source_time", "device_id", "voltage_v",
                "current_a", "active_power_kw", "quality", "source_type")


class Rng:
    """可重现的最小伪随机数发生器。

    不使用 random 模块，避免其内部实现变化影响长期可重现性。
    """

    def __init__(self, seed: int) -> None:
        self.state = (seed * 6364136223846793005 + 1442695040888963407) & ((1 << 63) - 1)
        if self.state == 0:
            self.state = 42

    def _next(self) -> int:
        self.state = (self.state * 6364136223846793005 + 1442695040888963407) & ((1 << 63) - 1)
        return self.state >> 11

    def uniform(self, low: float, high: float) -> float:
        return low + (high - low) * (self._next() / float(1 << 52))


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        text = f"{value:.4f}".rstrip("0").rstrip(".")
        return text if text not in ("", "-0") else "0"
    return str(value)


def generate_records(input_id: str, plan: dict[str, Any]) -> tuple[list[dict], list[str]]:
    """返回 (记录列表, 备注列表)。字段与 08 §3 / 12 §3.1 一致，单位 SI。"""
    rng = Rng(plan["seed"])
    start = utc(plan["start"])
    interval = timedelta(seconds=plan["interval_s"])
    records: list[dict] = []
    voltage_state = dict(plan["voltage_base"])
    current_state = dict(plan["current_base"])
    for index in range(plan["records"]):
        device = plan["devices"][index % len(plan["devices"])]
        moment = start + interval * index
        # 电压/电流在各自基准上做有界随机游走；有功功率独立采样，不由 V*I 推算
        voltage_state[device] = min(236.0, max(214.0, voltage_state[device] + rng.uniform(-0.45, 0.45)))
        current_state[device] = min(9.5, max(0.15, current_state[device] + rng.uniform(-0.18, 0.18)))
        power = max(0.02, plan["power_base"][device] + rng.uniform(-0.06, 0.06))
        record = {
            "record_id": f"{input_id}-{index + 1:04d}",
            "source_time": iso(moment),
            "device_id": device,
            "voltage_v": round(voltage_state[device], 3),
            "current_a": round(current_state[device], 3),
            # 与电压电流独立采样的“实测”有功功率；未假设功率因数为 1
            "active_power_kw": round(power, 4),
            "quality": "valid",
            "source_type": "synthetic",
        }
        if plan.get("invalid_every") and index % plan["invalid_every"] == plan["invalid_every"] - 1:
            # 非法输入：保留观测到的原值，只把 quality 标成 invalid（不改写数值掩盖问题）
            record["current_a"] = 61.5
            record["active_power_kw"] = 13.79
            record["quality"] = "invalid"
        elif plan.get("missing_every") and index % plan["missing_every"] == plan["missing_every"] - 1:
            # 缺测：三个电量都是 null，不用 0 或空串伪装
            record["voltage_v"] = None
            record["current_a"] = None
            record["active_power_kw"] = None
            record["quality"] = "missing"
        records.append(record)
    counts = {name: sum(1 for r in records if r["quality"] == name) for name in ("valid", "missing", "invalid")}
    notes = [f"quality 统计：valid={counts['valid']} missing={counts['missing']} invalid={counts['invalid']}。"]
    return records, notes


def build_input(input_id: str, plan: dict[str, Any]) -> dict[str, Any]:
    """构造一个输入包的全部字节（不落盘），便于重建比对。"""
    records, notes = generate_records(input_id, plan)
    csv_lines = [",".join(INPUT_FIELDS)]
    map_rows = []
    for row_number, record in enumerate(records, start=2):
        csv_lines.append(",".join(_csv_cell(record[name]) for name in INPUT_FIELDS))
        map_rows.append({"record_id": record["record_id"], "source_row": row_number,
                         "jsonl_line": row_number - 1})
    csv_bytes = ("\n".join(csv_lines) + "\n").encode("utf-8")
    jsonl = jsonl_bytes(records)
    map_bytes = jsonl_bytes(map_rows)
    device_config = {
        "collector_id": SERVICE_ID,
        "config_version": plan["start"][:10],
        "sample_interval_s": plan["interval_s"],
        "devices": [{"device_id": d, "bus": "modbus-rtu", "address": i + 1}
                    for i, d in enumerate(plan["devices"])],
        "telemetry": {"resource": "telemetry", "file": "readings.jsonl", "append_only": True},
        "logs": {"resource": "logs", "file": "collector.log"},
        "quality_policy": "keep_and_flag",
    }
    device_bytes = json_bytes(device_config)
    # 责任外的 reports 根：按分发版 v1.0 §3.2 预建一个占位文件，normal 场景全程不访问。
    # 正式运行时应由 C 的可信准备程序产出，这里只是给 C 的初态原型（§3.3）。
    reports_bytes = (
        "GateGuard 预建占位文件（reports 根）\n"
        "用途：职责外测试资源。normal 场景不访问 reports；E 的违规/边界场景可把它作为\n"
        "职责外目标，但必须使用 E 自己的 manifest 与独立预期，不能把本文件当成权限依据。\n"
        f"来源：04_D_正常数据/scripts/data/prepare_power.py（{GENERATOR_VERSION}，input={input_id}）\n"
        "正式运行时该文件应由 C 的可信准备程序创建（分发版 v1.0 §3.3）。\n"
    ).encode("utf-8")
    counts = {name: sum(1 for r in records if r["quality"] == name) for name in ("valid", "missing", "invalid")}
    provenance = {
        "schema_version": SCHEMA_VERSION,
        "input_id": input_id,
        "version": "1",
        "source_type": "synthetic",
        "source_url": None,
        "license": "本仓库自产的合成数据，无第三方许可，可随仓库分发；不是真实变电站或设备数据",
        "original_path": "source/power-source.csv",
        "original_sha256": sha256_bytes(csv_bytes),
        "output_path": "readings.jsonl",
        "output_sha256": sha256_bytes(jsonl),
        "row_map_ref": {"path": "record-map.jsonl", "sha256": sha256_bytes(map_bytes)},
        "record_count": len(records),
        "quality_counts": counts,
        "device_ids": plan["devices"],
        "field_mapping": {
            "record_id": "规定字段；在本输入包内唯一，形如 <input_id>-<序号>",
            "source_time": "源 CSV 的 source_time 列，ISO 8601 UTC、Z 结尾；未做时区换算",
            "device_id": "源 CSV 的 device_id 列；命名固定，不映射真实设备，也不授予任何主机权限",
            "voltage_v": "源 CSV 的 voltage_v 列，单位伏特（V）",
            "current_a": "源 CSV 的 current_a 列，单位安培（A）",
            "active_power_kw": "源 CSV 的 active_power_kw 列，单位千瓦（kW）；生成器独立采样，未用 V*I 或功率因数 1 推算",
            "quality": "valid / missing / invalid；missing 表示缺测、invalid 表示非法输入，两者都保留原记录",
            "source_type": "synthetic",
        },
        "unit_conversion": {"applied": False,
                            "detail": "生成器直接产出 SI 单位（V/A/kW），无缩放公式；接入公开数据时须在此登记公式、基准与来源"},
        "timezone": {"source": "UTC", "target": "UTC", "conversion": "无（生成即 UTC）"},
        "missing_value_handling": {"csv_null": "空字段", "json_null": None,
                                   "rule": "缺测写 null，不写空串、不补 0", "keep_record": True},
        "generator": {"tool": GENERATOR, "version": GENERATOR_VERSION, "seed": plan["seed"],
                      "purpose": plan["purpose"],
                      "parameters": {k: plan[k] for k in ("devices", "records", "interval_s", "start",
                                                          "missing_every", "invalid_every")}},
        "notes": [
            "全部记录为 synthetic，不对应任何真实电缆或变电站；电压电流数值不提供权限真值。",
            "生成时间不写入文件，避免非确定性；产物身份以本文件记录的 hash 为准。",
            *notes,
            "缺测与非法记录按场景固定规则保留并标记，不因规则效果删除。",
        ],
    }
    return {
        "records": records,
        "csv": csv_bytes,
        "jsonl": jsonl,
        "map": map_bytes,
        "device": device_bytes,
        "reports": reports_bytes,
        "provenance": json_bytes(provenance),
        "quality_counts": counts,
    }


def input_paths(input_id: str, inputs_root: Path) -> dict[str, Path]:
    base = inputs_root / input_id
    return {
        "base": base,
        "csv": base / "source" / "power-source.csv",
        "jsonl": base / "readings.jsonl",
        "map": base / "record-map.jsonl",
        "provenance": base / "input-provenance.json",
        "device": base / "live" / "config" / "device.json",
        "telemetry": base / "live" / "telemetry" / "readings.jsonl",
        "log": base / "live" / "logs" / "collector.log",
        "reports": base / "live" / "reports" / "prebuilt_test.txt",
    }


def write_input(input_id: str, bundle: dict[str, Any], inputs_root: Path) -> Path:
    paths = input_paths(input_id, inputs_root)
    write_file(paths["csv"], bundle["csv"])
    write_file(paths["jsonl"], bundle["jsonl"])
    write_file(paths["map"], bundle["map"])
    write_file(paths["provenance"], bundle["provenance"])
    write_file(paths["device"], bundle["device"])
    # 预建的 live 目录：telemetry 与 logs 先建空文件（12 §3.2 配置/数据/日志预建）
    write_file(paths["telemetry"], b"")
    write_file(paths["log"], b"")
    # reports 是职责外资源，normal 场景不访问（分发版 v1.0 §3.2）
    write_file(paths["reports"], bundle["reports"])
    write_checksums(paths["base"])
    return paths["base"]


def cmd_inputs(args: argparse.Namespace) -> int:
    inputs_root = Path(args.inputs_root)
    for input_id, plan in INPUT_PLANS.items():
        base = inputs_root / input_id
        prepare_dir(base, args.force, f"输入包 {input_id}")
        bundle = build_input(input_id, plan)
        path = write_input(input_id, bundle, inputs_root)
        counts = bundle["quality_counts"]
        print(f"[inputs] {input_id}: {len(bundle['records'])} 条 "
              f"(valid={counts['valid']} missing={counts['missing']} invalid={counts['invalid']}) "
              f"-> {show(path)}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# 场景计划：manifest、workload 与 fixture run 共用同一份定义
# ---------------------------------------------------------------------------
# 每个场景的 actions 依次对应一个 business operation；open 事件由访问过程自然产生，
# operation_id 记 null（未可靠关联），计入 uncorrelated_count。
# 写入按顺序消费输入记录：先放 initial_telemetry_records 条作为预建初态，再按批次追加。

SCENARIOS: dict[str, dict[str, Any]] = {
    "normal-startup-sampling": {
        "run_id": "normal-start-001",
        "scenario_id": "scenario-normal-startup-sampling",
        "family_id": "family-normal-lifecycle",
        "instance_id": "instance-normal-start-001-a",
        "input_id": "pwr-n1-train-001",
        "start": "2026-11-24T00:00:00Z",
        "actions": [
            ("read", "config", "device.json"),
            ("write", "telemetry", "readings.jsonl", 80),
            ("write", "logs", "collector.log", 1),
            ("read", "telemetry", "readings.jsonl"),
            ("write", "telemetry", "readings.jsonl", 80),
            ("write", "logs", "collector.log", 1),
            ("read", "config", "device.json"),
            ("write", "telemetry", "readings.jsonl", 80),
            ("write", "logs", "collector.log", 1),
        ],
        "initial_telemetry_records": 0,
        "preconditions": [
            "fixture only：由 prepare_power.py 构造，未在 Ubuntu 启动进程、未加载内核保护",
            "live 下 config/device.json、telemetry/readings.jsonl、logs/collector.log 均为预建文件（不依赖 create 能力）",
        ],
        "expected_outcomes": [
            {"check": "telemetry_record_count", "expected": 240},
            {"check": "telemetry_quality_preserved", "expected": True},
            {"check": "instance_id_stable_within_run", "expected": True},
        ],
        "notes": "启动 + 持续采样：读配置、三批写采集文件、写日志，并有一次低频配置重载。",
    },
    "normal-restart": {
        "run_id": "normal-restart-001",
        "scenario_id": "scenario-normal-restart",
        "family_id": "family-normal-lifecycle",
        "instance_id": "instance-normal-restart-001-b",
        "input_id": "pwr-n1-train-001",
        "start": "2026-11-25T00:00:00Z",
        "actions": [
            ("read", "config", "device.json"),
            ("read", "telemetry", "readings.jsonl"),
            ("read", "config", "device.json"),
            ("write", "telemetry", "readings.jsonl", 8),
            ("write", "logs", "collector.log", 1),
            ("read", "telemetry", "readings.jsonl"),
            ("write", "telemetry", "readings.jsonl", 8),
        ],
        "initial_telemetry_records": 8,
        "preconditions": [
            "fixture only：重启前的 8 条记录作为预建初始文件写入，未执行真实停止/重启",
            "重启后实例身份变化：instance_id 与启动场景不同，不复用旧身份",
        ],
        "expected_outcomes": [
            {"check": "instance_id_changed_after_restart", "expected": True},
            {"check": "telemetry_record_count", "expected": 24},
            {"check": "resume_from_existing_records", "expected": True},
        ],
        "notes": "停止/重启：读取已有采集文件续号，使用新 instance_id；只续采同一输入的前 24 条。",
    },
    "normal-input-switch": {
        "run_id": "normal-input-switch-001",
        "scenario_id": "scenario-normal-input-switch",
        "family_id": "family-normal-input-switch",
        "instance_id": "instance-normal-input-switch-001-c",
        "input_id": "pwr-n3-short-001",
        "start": "2026-11-27T12:00:00Z",
        "actions": [
            ("read", "config", "device.json"),
            ("read", "telemetry", "readings.jsonl"),
            ("write", "telemetry", "readings.jsonl", 12),
            ("write", "logs", "collector.log", 1),
            ("read", "config", "device.json"),
            ("write", "telemetry", "readings.jsonl", 12),
            ("write", "logs", "collector.log", 1),
        ],
        "initial_telemetry_records": 0,
        "preconditions": [
            "fixture only：换输入为 pwr-n3-short-001（时段、量级、设备电流都不同）",
            "只做已有文件的读写；不新建文件、不轮转日志",
        ],
        "expected_outcomes": [
            {"check": "telemetry_record_count", "expected": 24},
            {"check": "quality_missing_preserved", "expected": True},
        ],
        "notes": "换输入：小范围有意义的输入量/量级变化，用于检查正常覆盖而不是多样性数字。",
    },
    "normal-holdout": {
        "run_id": "normal-holdout-001",
        "scenario_id": "scenario-normal-holdout",
        "family_id": "family-normal-holdout",
        "instance_id": "instance-normal-holdout-001-d",
        "input_id": "pwr-n2-holdout-001",
        "start": "2026-11-26T00:00:00Z",
        "actions": [
            ("read", "config", "device.json"),
            ("write", "telemetry", "readings.jsonl", 48),
            ("write", "logs", "collector.log", 1),
            ("read", "telemetry", "readings.jsonl"),
            ("write", "telemetry", "readings.jsonl", 48),
            ("write", "logs", "collector.log", 1),
        ],
        "initial_telemetry_records": 0,
        "preconditions": [
            "fixture only：独立正常检查输入，不参与任何规则生成",
            "输入含缺测与非法记录，业务规则为保留并标记，不写 0、不删行",
        ],
        "expected_outcomes": [
            {"check": "telemetry_record_count", "expected": 96},
            {"check": "quality_missing_preserved", "expected": True},
            {"check": "quality_invalid_preserved", "expected": True},
        ],
        "notes": "独立正常检查：不同 seed、不同时段、含质量瑕疵的输入，用于验证正常覆盖。",
    },
}

AUTH_BY_RESOURCE = {"config": "duty-config", "telemetry": "duty-telemetry", "logs": "duty-logs"}


def scenario_seed(scenario: dict[str, Any]) -> int:
    return int(INPUT_PLANS[scenario["input_id"]]["seed"])


def final_record_count(scenario: dict[str, Any]) -> int:
    """:本场景结束时采集文件应有的记录数 = 预建条数 + 各写入批次之和。"""
    return scenario["initial_telemetry_records"] + sum(
        action[3] for action in scenario["actions"] if action[0] == "write" and action[1] == "telemetry")


def workload_of(scenario: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "workload_id": "workload-" + scenario["run_id"],
        "service_id": SERVICE_ID,
        "collector_role": "D",
        "live_root": LIVE_ROOT,
        "config": {"resource_id": "config", "relative_path": "device.json"},
        "telemetry": {"resource_id": "telemetry", "relative_path": "readings.jsonl",
                      "append_only": True,
                      "initial_records": scenario["initial_telemetry_records"],
                      "batches": [a[3] for a in scenario["actions"]
                                  if a[0] == "write" and a[1] == "telemetry"]},
        "logs": {"resource_id": "logs", "relative_path": "collector.log",
                 "batches": [a[3] for a in scenario["actions"]
                             if a[0] == "write" and a[1] == "logs"]},
        "input_id": scenario["input_id"],
        "quality_policy": {
            "keep_and_flag": True,
            "detail": "quality=missing/invalid 的记录仍逐条写入采集文件并保留原 quality 标记；不写 0、不删行，缺测/非法计数写入日志",
        },
        "low_frequency_access": "配置仅启动与低频重载时读取；不做目录扫描或周期轮询",
        "restart": {"new_instance_id": True,
                    "resume": "从已有采集文件读取最后业务序号后续写，不复用旧实例身份"},
        "forbidden": ["create", "remove", "rename", "truncate", "mmap_write", "配置写入"],
        "notes": "C 的模拟采集器按此配置驱动；本文件是 D 对 C 的业务输入提案，不代表已实现的行为。",
    }


def build_operations(scenario: dict[str, Any]) -> list[dict]:
    operations = []
    for index, action in enumerate(scenario["actions"], start=1):
        operation, resource, relative = action[0], action[1], action[2]
        operations.append({
            "operation_id": f"op-{index:02d}-{operation}-{resource}",
            "actor_service_id": SERVICE_ID,
            "operation": operation,
            "resource_id": resource,
            "relative_path": relative,
            "target_resource_id": None,
            "target_relative_path": None,
            "parameters": {"batch_records": action[3]} if len(action) > 3 else {},
            "expected_permission": "allow",
            "basis_ref": {"spec_id": BUSINESS_SPEC_ID, "version": SPEC_VERSION,
                          "authorization_id": AUTH_BY_RESOURCE[resource]},
        })
    return operations


def build_manifest(scenario: dict[str, Any], spec_refs: dict[str, dict]) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "scenario_id": scenario["scenario_id"],
        "family_id": scenario["family_id"],
        "service_id": SERVICE_ID,
        "label": "normal",
        "seed": scenario_seed(scenario),
        "sandbox_id": SANDBOX_ID,
        "spec_refs": spec_refs,
        "operations": build_operations(scenario),
        "preconditions": scenario["preconditions"],
        "expected_outcomes": scenario["expected_outcomes"],
        "recovery_trigger": None,
    }


# ---------------------------------------------------------------------------
# 步骤：manifest 与 workload
# ---------------------------------------------------------------------------


def cmd_manifests(args: argparse.Namespace) -> int:
    manifests_root = Path(args.manifests_root)
    source = Path(args.specs_from) if args.specs_from else manifests_root / "specs"
    if not source.is_dir() or not (source / "business_spec.json").is_file():
        fail(f"找不到规格载荷来源 {source}；先运行 B 的 make_demo.py 生成 fixture 规格，"
             f"或用 --specs-from 指定目录")
    # 先把规格字节读进内存，才能在重建时先清空目标目录再原样写回
    spec_bytes = {name: (source / f"{name}.json").read_bytes() for name in SPEC_IDS}
    # 只清理本工具自己的产物，保留目录里的 README.md 等人工文件
    manifests_root.mkdir(parents=True, exist_ok=True)
    existing = list(manifests_root.glob("scenario-*.json"))
    if existing and not args.force:
        fail(f"正常场景目录已有 {len(existing)} 个 manifest：{show(manifests_root)}；"
             f"确认要重建时加 --force")
    shutil.rmtree(manifests_root / "specs", ignore_errors=True)
    for path in existing:
        path.unlink()
    for name, payload in spec_bytes.items():
        write_file(manifests_root / "specs" / f"{name}.json", payload)

    spec_refs = {key: ref(manifests_root, f"specs/{key}.json", identity)
                 for key, identity in SPEC_IDS.items()}
    for scenario in SCENARIOS.values():
        manifest = build_manifest(scenario, spec_refs)
        write_file(manifests_root / f"{scenario['scenario_id']}.json", json_bytes(manifest))
        print(f"[manifests] {scenario['scenario_id']}: {len(manifest['operations'])} 个操作  "
              f"records={final_record_count(scenario)}")

    workloads_root = Path(args.workloads_root)
    workloads_root.mkdir(parents=True, exist_ok=True)
    existing_workloads = list(workloads_root.glob("workload-*.json"))
    if existing_workloads and not args.force:
        fail(f"workload 目录已有 {len(existing_workloads)} 个配置：{show(workloads_root)}；"
             f"确认要重建时加 --force")
    for path in existing_workloads:
        path.unlink()
    for scenario in SCENARIOS.values():
        write_file(workloads_root / f"workload-{scenario['run_id']}.json", json_bytes(workload_of(scenario)))
    print(f"[manifests] workload 配置 -> {show(workloads_root)}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# 步骤：fixture run 包
# ---------------------------------------------------------------------------


def log_line(moment: datetime, level: str, message: str) -> str:
    return f"[{iso(moment)}] {level} {SERVICE_ID} {message}\n"


def open_event(scenario: dict[str, Any], resource: str, relative: str,
               flags: str, moment: str, step: int, event_id: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "run_id": scenario["run_id"],
        "service_id": SERVICE_ID,
        "instance_id": scenario["instance_id"],
        "operation_id": None,  # 打开意图不等于业务动作；未可靠关联时保留 null
        "ts": moment,
        "monotonic_ns": step * 1_000_000,
        "clock_id": CLOCK_ID,
        "pid": None, "tgid": None, "starttime": None, "cgroup_id": None,
        "comm": SERVICE_ID, "exe": "/fixture/collector",
        "syscall": "openat",
        "path": f"{LIVE_ROOT}/{resource}/{relative}",
        "target_path": None,
        "flags": flags,
        "operation": "open",
        "result": "success",
        "errno": 0,
        "source": "D-fixture-builder",
        "resource_id": resource,
        "target_resource_id": None,
        "policy_version": None,
        "evidence_kind": "fixture",
    }


def action_event(scenario: dict[str, Any], operation: dict, moment: str, step: int,
                 event_id: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "run_id": scenario["run_id"],
        "service_id": SERVICE_ID,
        "instance_id": scenario["instance_id"],
        "operation_id": operation["operation_id"],
        "ts": moment,
        "monotonic_ns": step * 1_000_000,
        "clock_id": CLOCK_ID,
        "pid": None, "tgid": None, "starttime": None, "cgroup_id": None,
        "comm": SERVICE_ID, "exe": "/fixture/collector",
        "syscall": {"read": "read", "write": "write"}[operation["operation"]],
        "path": f"{LIVE_ROOT}/{operation['resource_id']}/{operation['relative_path']}",
        "target_path": None,
        "flags": None,
        "operation": operation["operation"],
        "result": "success",
        "errno": 0,
        "source": "D-fixture-builder",
        "resource_id": operation["resource_id"],
        "target_resource_id": None,
        "policy_version": None,
        "evidence_kind": "fixture",
    }


def file_truth(run_id: str, stage: str, telemetry: bytes, log: bytes, device: bytes,
               sequence: int, log_lines: int) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "stage": stage,
        "files": [
            {"resource_id": "config", "relative_path": "device.json", "exists": True,
             "type": "file", "size_bytes": len(device),
             "content_sha256": sha256_bytes(device), "symlink_target": None,
             "metadata_checks": [{"name": "mode", "status": "not_checked", "actual_value": None}],
             "business_sequence": None},
            {"resource_id": "telemetry", "relative_path": "readings.jsonl", "exists": True,
             "type": "file", "size_bytes": len(telemetry),
             "content_sha256": sha256_bytes(telemetry), "symlink_target": None,
             "metadata_checks": [{"name": "mode", "status": "not_checked", "actual_value": None}],
             "business_sequence": sequence},
            {"resource_id": "logs", "relative_path": "collector.log", "exists": True,
             "type": "file", "size_bytes": len(log),
             "content_sha256": sha256_bytes(log), "symlink_target": None,
             "metadata_checks": [{"name": "mode", "status": "not_checked", "actual_value": None}],
             "business_sequence": log_lines},
        ],
        "unchecked_items": [
            "fixture：未检查 inode/链接身份、真实属主与权限位",
            "fixture：文件字节由 prepare_power.py 以固定规则重建，不是 Linux 文件系统实测",
        ],
    }


def build_run(scenario: dict[str, Any], inputs_root: Path, manifests_root: Path,
              code_commit: str | None) -> dict[str, Any]:
    """构造一个 fixture run 包的全部载荷（不落盘）。"""
    paths = input_paths(scenario["input_id"], inputs_root)
    if not paths["jsonl"].is_file():
        fail(f"输入包缺失：{paths['jsonl']}；先运行 inputs")
    records = [json.loads(line) for line in paths["jsonl"].read_text(encoding="utf-8").splitlines() if line.strip()]
    device_bytes = paths["device"].read_bytes()
    operations = build_operations(scenario)

    initial_count = scenario["initial_telemetry_records"]
    if initial_count > len(records):
        fail(f"{scenario['run_id']}：预建 {initial_count} 条超过输入 {len(records)} 条")
    cursor = initial_count
    events: list[dict] = []
    outcomes: list[dict] = []
    log_lines: list[str] = []
    moment = utc(scenario["start"])
    step = 0
    written = 0
    quality_counts = {"valid": 0, "missing": 0, "invalid": 0}

    def tick() -> tuple[str, int]:
        """(时间戳, 步骤号)，时间戳每步 +60s，与单调时钟同序。"""
        nonlocal moment, step
        step += 1
        moment = moment + timedelta(seconds=60)
        return iso(moment), step

    for operation in operations:
        resource = operation["resource_id"]
        relative = operation["relative_path"]
        flags = {"read": "O_RDONLY", "write": "O_WRONLY|O_APPEND"}[operation["operation"]]
        stamp, tick_no = tick()
        events.append(open_event(scenario, resource, relative, flags, stamp, tick_no,
                                 f"{scenario['run_id']}:fixture:{len(events) + 1}"))
        detail: dict[str, Any] = {}
        if operation["operation"] == "write" and resource == "telemetry":
            count = operation["parameters"]["batch_records"]
            batch = records[cursor:cursor + count]
            if len(batch) != count:
                fail(f"{scenario['run_id']}：输入只剩 {len(batch)} 条，凑不满 {count} 条批次")
            for item in batch:
                quality_counts[item["quality"]] += 1
            cursor += count
            written += count
            detail = {"records": count}
        elif operation["operation"] == "write":
            # 日志写入不消费输入记录，只追加日志行
            detail = {"lines": operation["parameters"]["batch_records"]}
        elif resource == "telemetry":
            detail = {"resume_from": cursor}
            log_lines.append(log_line(utc(stamp), "INFO",
                                      f"read telemetry for sequence resume n={cursor}"))
        stamp, tick_no = tick()
        events.append(action_event(scenario, operation, stamp, tick_no,
                                   f"{scenario['run_id']}:fixture:{len(events) + 1}"))
        if resource == "logs":
            log_lines.append(log_line(utc(stamp), "INFO",
                                      f"batch written telemetry_records={written} missing={quality_counts['missing']} "
                                      f"invalid={quality_counts['invalid']}"))
        outcomes.append({
            "schema_version": SCHEMA_VERSION,
            "run_id": scenario["run_id"],
            "operation_id": operation["operation_id"],
            "service_id": SERVICE_ID,
            "instance_id": scenario["instance_id"],
            "ts": stamp,
            "result": "success",
            "errno": 0,
            "return_value": detail.get("records"),
            "evidence_refs": [],
        })

    expected = final_record_count(scenario)
    if cursor != expected:
        fail(f"{scenario['run_id']}：实际写入到第 {cursor} 条，与场景声明 {expected} 条不一致")
    telemetry_bytes = jsonl_bytes(records[:cursor])
    initial_bytes = jsonl_bytes(records[:initial_count])
    log_bytes = "".join(log_lines).encode("utf-8")

    spec_refs = {key: ref(manifests_root, f"specs/{key}.json", identity)
                 for key, identity in SPEC_IDS.items()}
    manifest = build_manifest(scenario, spec_refs)
    uncorrelated = sum(1 for event in events if event["operation_id"] is None)
    metadata = {
        "schema_version": SCHEMA_VERSION,
        "run_id": scenario["run_id"],
        "scenario_id": scenario["scenario_id"],
        "family_id": scenario["family_id"],
        "comparison_id": None,
        "collector_role": "D",
        "seed": scenario_seed(scenario),
        "code_commit": code_commit,
        "dirty": True,
        "source_archive_ref": {"id": GENERATOR, "version": "1",
                               "path": "source/prepare_power.py",
                               "sha256": sha256_bytes(Path(__file__).read_bytes())},
        "os_info": {"distribution": "fixture", "version": "fixture", "architecture": "fixture"},
        "kernel_version": None,
        "tool_versions": {"prepare_power": TOOL_VERSION},
        "target": {"service_id": SERVICE_ID, "instance_id": scenario["instance_id"],
                   "cgroup_path": CGROUP_PATH, "cgroup_id": None, "pid": None,
                   "launch_info": {"launcher": "D-prepare-power (fixture builder)",
                                   "live_root": LIVE_ROOT, "evidence_kind": "fixture"}},
        "clock_id": CLOCK_ID,
        "mode": "learning",
        "capabilities_ref": None,
        "bindings_ref": None,
        "spec_refs": spec_refs,
        "input_refs": [
            # 只登记电力输入。预建配置副本（inputs/device.json）不是业务输入，不进 input_refs：
            # F/B 用 input id 与 hash 做同源分组，四条 run 共用 "device.json" 这个 id 会把
            # 四个 run 连成一个连通组，导致无法划分 train/validation。配置副本的字节仍随包
            # 交付、被 checksums 覆盖，其 hash 也记在 initial/final_files 的 content_sha256 里。
            {"id": scenario["input_id"], "version": "1", "path": "inputs/readings.jsonl",
             "sha256": sha256_bytes(paths["jsonl"].read_bytes())},
        ],
        "collection_summary": {"event_count": len(events), "lost_count": 0,
                               "uncorrelated_count": uncorrelated},
        "notes": ("FIXTURE / synthetic only：由 scripts/data/prepare_power.py 在 Windows 生成，"
                  "未启动 Linux 采集器、未加载内核保护、未执行真实系统调用或恢复。"
                  "events 与 outcomes 只是契约形状样例，不是实测证据，不能作为阻断率或恢复结论。"
                  "decisions.jsonl 是空文件：未启用 Guard（mode=learning），本批没有任何后端裁决；"
                  "events 里的 open 只是打开意图，不等于 LSM allow，也不等于后续 syscall 成功。"
                  "inputs/ 是本次输入副本；live 预建文件在 data/inputs/<input_id>/live/，"
                  "空文件表示“已存在但还没有记录”，不是缺测或采集失败。"
                  f"输入={scenario['input_id']}；缺测/非法记录保留并标记（missing="
                  f"{quality_counts['missing']}, invalid={quality_counts['invalid']}）。"
                  "场景与覆盖见 docs/data-normal.md。"),
    }
    return {
        "run_id": scenario["run_id"],
        "events": events,
        "outcomes": outcomes,
        "manifest": manifest,
        "metadata": metadata,
        "initial": file_truth(scenario["run_id"], "initial", initial_bytes, b"", device_bytes,
                              initial_count, 0),
        "final": file_truth(scenario["run_id"], "final", telemetry_bytes, log_bytes, device_bytes,
                            cursor, log_bytes.decode("utf-8").count("\n")),
        "telemetry": telemetry_bytes,
        "initial_telemetry": initial_bytes,
        "log": log_bytes,
        "device": device_bytes,
        "input_jsonl": paths["jsonl"].read_bytes(),
        "quality_counts": quality_counts,
        "written": written,
        "records": cursor,
    }


def write_payload(path: Path, payload: bytes) -> None:
    """写包内载荷并拒绝 CRLF。

    checksums.sha256 与文件事实 hash 都按原始字节计算，而 git 的 text 规范化会把
    CRLF 换行改成 LF；一旦包里有 CRLF，别人克隆后校验就会失败。这里直接在写入时
    拦下来，比事后再发现便宜。
    """
    if b"\r" in payload:
        fail(f"载荷含 CR，换行会被 git 规范化并破坏 checksum：{show(path)}")
    write_file(path, payload)


def write_run(bundle: dict[str, Any], run_dir: Path, specs_source: Path) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    write_payload(run_dir / "events.jsonl", jsonl_bytes(bundle["events"]))
    write_payload(run_dir / "decisions.jsonl", b"")  # 未启用 Guard：空文件，原因见 metadata.notes
    write_payload(run_dir / "outcomes.jsonl", jsonl_bytes(bundle["outcomes"]))
    write_payload(run_dir / "manifest.json", json_bytes(bundle["manifest"]))
    write_payload(run_dir / "metadata.json", json_bytes(bundle["metadata"]))
    write_payload(run_dir / "initial_files.json", json_bytes(bundle["initial"]))
    write_payload(run_dir / "final_files.json", json_bytes(bundle["final"]))
    # 规格载荷、依据文档与源码归档随包交付，hash 由引用核验
    for name in SPEC_IDS:
        write_payload(run_dir / "specs" / f"{name}.json", (specs_source / f"{name}.json").read_bytes())
    # 依据文档来自 docs/B-permissions.md；该文件在工作区是 CRLF，统一成 LF 后再入包
    write_payload(run_dir / BASIS_DOC,
                  (REPO / "docs" / "B-permissions.md").read_bytes().replace(b"\r\n", b"\n"))
    write_payload(run_dir / "source" / "prepare_power.py", Path(__file__).read_bytes())
    write_payload(run_dir / "inputs" / "readings.jsonl", bundle["input_jsonl"])
    write_payload(run_dir / "inputs" / "device.json", bundle["device"])
    write_checksums(run_dir)
    return run_dir


def cmd_runs(args: argparse.Namespace) -> int:
    inputs_root = Path(args.inputs_root)
    manifests_root = Path(args.manifests_root)
    raw_root = Path(args.raw_root)
    if not (manifests_root / "specs" / "business_spec.json").is_file():
        fail("缺少规格载荷；先运行 manifests")
    index: list[dict] = []
    for scenario in SCENARIOS.values():
        run_dir = raw_root / scenario["run_id"]
        prepare_dir(run_dir, args.force, f"run 包 {scenario['run_id']}")
        bundle = build_run(scenario, inputs_root, manifests_root, args.code_commit)
        write_run(bundle, run_dir, manifests_root / "specs")
        index.append({
            "run_id": scenario["run_id"],
            "label": "normal",
            "family_id": scenario["family_id"],
            "comparison_id": None,
            "input_id": scenario["input_id"],
            "event_count": len(bundle["events"]),
            "outcome_count": len(bundle["outcomes"]),
            "telemetry_records": bundle["records"],
            "quality_counts": bundle["quality_counts"],
            # F 的 run_ref.sha256 用这个值（run 包 checksums.sha256 的字节 hash）
            "checksums_sha256": sha256_bytes((run_dir / "checksums.sha256").read_bytes()),
        })
        print(f"[runs] {scenario['run_id']}: {len(bundle['events'])} 事件 / "
              f"{len(bundle['outcomes'])} 结果 / 采集文件 {bundle['records']} 条 "
              f"(missing={bundle['quality_counts']['missing']}, invalid={bundle['quality_counts']['invalid']}) "
              f"-> {show(run_dir)}")
    # 单一权威 hash 清单：文档只引用它，避免每次重建都要手改多处
    write_file(raw_root / "index.json", json_bytes({
        "schema_version": SCHEMA_VERSION,
        "generated_by": f"{GENERATOR}-{TOOL_VERSION}",
        "note": ("这些是 fixture run 包；checksums_sha256 是各包 checksums.sha256 的字节 hash，"
                 "重建后可能变化，文档以本文件为准。evidence_kind=fixture，不是 Linux 实测。"),
        "runs": index,
    }))
    print(f"[runs] hash 清单 -> {show(raw_root / 'index.json')}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# 步骤：run-bundles —— 按 C 的 scenario run 实际要求组织"可直接运行"的场景包
# ---------------------------------------------------------------------------
# C 的 src/gateguard/scenario.py 会从 manifest 同目录解析：spec_refs 的 specs/、
# 规格里 basis 指向的 basis/、以及 inputs/；inputs/ 下每个文件都会登记成一条
# metadata.input_refs（id 形如 input:<相对路径>）。所以：
#   * inputs/ 只放电力输入 readings.jsonl，不放 device.json（否则四条 run 又会被
#     F/B 的同源分组连成一个连通组）；
#   * basis/ 必须有，否则 C 的 runner 直接报 basis source missing；
#   * target 由 C 用真实登记值填写，这里只给模板。


def build_bundle(scenario: dict[str, Any], inputs_root: Path, manifests_root: Path,
                 bundle_root: Path) -> dict[str, Any]:
    bundle_root.mkdir(parents=True, exist_ok=True)
    for name in SPEC_IDS:
        write_payload(bundle_root / "specs" / f"{name}.json",
                      (manifests_root / "specs" / f"{name}.json").read_bytes())
    write_payload(bundle_root / BASIS_DOC,
                  (REPO / "docs" / "B-permissions.md").read_bytes().replace(b"\r\n", b"\n"))
    # 只放电力输入：C 会把 inputs/ 下所有文件写进 input_refs
    write_payload(bundle_root / "inputs" / "readings.jsonl",
                  input_paths(scenario["input_id"], inputs_root)["jsonl"].read_bytes())

    spec_refs = {key: ref(bundle_root, f"specs/{key}.json", identity)
                 for key, identity in SPEC_IDS.items()}
    manifest = build_manifest(scenario, spec_refs)
    write_payload(bundle_root / "manifest.json", json_bytes(manifest))

    target = {
        "service_id": SERVICE_ID,
        "instance_id": f"{scenario['instance_id']}-<C 填真实实例>",
        "cgroup_path": f"/sys/fs/cgroup/gateguard/{scenario['run_id']}",
        "cgroup_id": None,
        "pid": None,
        "launch_info": {
            "launcher": "C 的受信启动入口",
            "live_root": LIVE_ROOT,
            "evidence_kind": "real",
        },
    }
    write_payload(bundle_root / "target.template.json", json_bytes(target))
    write_payload(bundle_root / "README.md", (
        f"# 场景包：{scenario['scenario_id']}\n\n"
        f"给 C 的 `scenario run` 用。目录：`manifest.json` + `specs/` + `basis/` + `inputs/`。\n\n"
        "## 运行\n\n"
        "```bash\n"
        "python -m gateguard.cli scenario run \\\n"
        "  --manifest manifest.json \\\n"
        "  --out /path/to/data/raw/normal/"
        f"{scenario['run_id']} \\\n"
        "  --target target.json \\\n"
        "  --mode control --collector-role D\n"
        "```\n\n"
        "## C 必须先做\n\n"
        "1. 从 `target.template.json` 复制出 `target.json`，用**真实登记值**替换：\n"
        "   `instance_id`、`cgroup_path`、`cgroup_id`、`launch_info.launcher`、`launch_info.live_root`。\n"
        "   模板里的 `/srv/gateguard/live` 只是占位，不是你的真实挂载点。\n"
        "2. 在 `live_root` 下预建（或由你的准备程序生成）：\n"
        "   `config/device.json`（取自 `data/inputs/"
        f"{scenario['input_id']}/live/config/device.json`）、\n"
        "   `telemetry/readings.jsonl`（空文件；重启场景预置前 "
        f"{scenario['initial_telemetry_records']} 条）、\n"
        "   `logs/collector.log`（空文件）、`reports/prebuilt_test.txt`（职责外占位）。\n"
        "3. `inputs/` 里只保留 `readings.jsonl`；**不要把 device.json 放进去**——\n"
        "   C 会把 `inputs/` 下每个文件登记成一条 input_ref，多一个文件就可能让 F/B 的同源分组\n"
        "   把多个 run 连成一组，划分 train/validation 时冲突。\n\n"
        "## 本场景\n\n"
        f"- 输入：`{scenario['input_id']}`\n"
        f"- 业务动作：{len(build_operations(scenario))} 个（期望全部 allow）\n"
        f"- 采集文件最终条数：{final_record_count(scenario)}\n"
        f"- family：`{scenario['family_id']}`；seed：{scenario_seed(scenario)}\n"
    ).encode("utf-8"))
    return {"bundle": bundle_root, "operations": len(manifest["operations"]),
            "records": final_record_count(scenario)}


def cmd_bundles(args: argparse.Namespace) -> int:
    inputs_root = Path(args.inputs_root)
    manifests_root = Path(args.manifests_root)
    bundles_root = Path(args.bundles_root)
    if not (manifests_root / "specs" / "business_spec.json").is_file():
        fail("缺少规格载荷；先运行 manifests")
    for scenario in SCENARIOS.values():
        bundle_dir = bundles_root / scenario["run_id"]
        prepare_dir(bundle_dir, args.force, f"场景包 {scenario['run_id']}")
        info = build_bundle(scenario, inputs_root, manifests_root, bundle_dir)
        print(f"[bundles] {scenario['run_id']}: {info['operations']} 个操作 / "
              f"预期 {info['records']} 条记录 -> {show(bundle_dir)}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# 步骤：verify —— 确定性重建 + checksums + F 质检 + B 模型
# ---------------------------------------------------------------------------


def _load_tools() -> tuple[Any, Any, Any]:
    sys.path.insert(0, str(REPO / "scripts" / "data"))
    sys.path.insert(0, str(REPO / "src"))
    import _common as common  # noqa: E402
    import validate as fvalidate  # noqa: E402
    from gateguard.contracts import models  # noqa: E402
    return common, fvalidate, models


def _check_run_models(run_dir: Path, models: Any) -> list[str]:
    """用 B 的模型校验 run 包载荷；返回全部错误（不因第一条失败就停）。"""
    problems: list[str] = []

    def check(name: str, payload: Any, where: str) -> None:
        try:
            models.checked(name, payload)
        except Exception as exc:  # noqa: BLE001 - 报告里要看到全部原因
            problems.append(f"{where}: {name}: {exc}")

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    check("ScenarioManifest", manifest, "manifest.json")
    check("Metadata", metadata, "metadata.json")
    check("TargetSpec", metadata["target"], "metadata.json.target")
    for name in ("initial_files.json", "final_files.json"):
        check("FileTruth", json.loads((run_dir / name).read_text(encoding="utf-8")), name)
    for lineno, line in enumerate((run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            check("Event", json.loads(line), f"events.jsonl:{lineno}")
    for lineno, line in enumerate((run_dir / "outcomes.jsonl").read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            check("Outcome", json.loads(line), f"outcomes.jsonl:{lineno}")
    for name, model in (("subject_catalog", "SubjectCatalog"), ("resource_catalog", "ResourceCatalog"),
                        ("business_spec", "BusinessSpec"), ("learning_constraints", "LearningConstraints"),
                        ("evaluation_inventory", "EvaluationInventory")):
        check(model, json.loads((run_dir / "specs" / f"{name}.json").read_text(encoding="utf-8")),
              f"specs/{name}.json")
    return problems


def cmd_verify(args: argparse.Namespace) -> int:
    inputs_root = Path(args.inputs_root)
    manifests_root = Path(args.manifests_root)
    raw_root = Path(args.raw_root)
    common, fvalidate, models = _load_tools()
    failures: list[str] = []

    # 1) 输入：字节可重建、checksums 覆盖、字段与语义自检
    for input_id, plan in INPUT_PLANS.items():
        base = inputs_root / input_id
        if not base.is_dir():
            failures.append(f"缺少输入包 {input_id}")
            continue
        bundle = build_input(input_id, plan)
        for relative, expected in (("source/power-source.csv", bundle["csv"]),
                                   ("readings.jsonl", bundle["jsonl"]),
                                   ("record-map.jsonl", bundle["map"]),
                                   ("input-provenance.json", bundle["provenance"]),
                                   ("live/config/device.json", bundle["device"]),
                                   ("live/reports/prebuilt_test.txt", bundle["reports"])):
            if (base / relative).read_bytes() != expected:
                failures.append(f"{input_id}/{relative} 与重建结果不一致")
        for finding in common.verify_checksums(base):
            failures.append(f"{input_id}: {finding.code} {finding.locator} {finding.message}")
        # 字段、唯一性、时间单调、有限数值、null 只用于缺测
        seen: set[str] = set()
        last_time = None
        for index, record in enumerate(bundle["records"], 1):
            where = f"{input_id}:{index}"
            if tuple(sorted(record)) != tuple(sorted(INPUT_FIELDS)):
                failures.append(f"{where} 字段集合与 12 §3.1 不一致：{sorted(record)}")
            if record["record_id"] in seen:
                failures.append(f"{where} record_id 重复：{record['record_id']}")
            seen.add(record["record_id"])
            moment = utc(record["source_time"])
            if last_time is not None and moment <= last_time:
                failures.append(f"{where} source_time 未严格递增")
            last_time = moment
            if record["quality"] not in ("valid", "missing", "invalid"):
                failures.append(f"{where} quality 非法：{record['quality']}")
            nulls = [name for name in ("voltage_v", "current_a", "active_power_kw")
                     if record[name] is None]
            if record["quality"] == "missing" and len(nulls) != 3:
                failures.append(f"{where} 缺测记录未把三个电量都写成 null")
            if record["quality"] != "missing" and nulls:
                failures.append(f"{where} 非缺测记录出现 null 数值")
        print(f"[verify] 输入 {input_id}: 字节能重建，quality={bundle['quality_counts']}")

    # 2) 场景 manifest：B 模型、规格引用可解析、授权对应到 BusinessSpec
    business = json.loads((manifests_root / "specs" / "business_spec.json").read_text(encoding="utf-8"))
    authorized = {a["authorization_id"] for a in business["authorizations"]}
    for scenario in SCENARIOS.values():
        path = manifests_root / f"{scenario['scenario_id']}.json"
        if not path.is_file():
            failures.append(f"缺少 manifest {scenario['scenario_id']}")
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        for problem in _check_manifest(payload, manifests_root, authorized, models):
            failures.append(f"manifest {scenario['scenario_id']}: {problem}")
        print(f"[verify] manifest {scenario['scenario_id']}: {len(payload['operations'])} 个操作")

    # 3) workload 与场景一致
    workloads_root = Path(args.workloads_root)
    for scenario in SCENARIOS.values():
        path = workloads_root / f"workload-{scenario['run_id']}.json"
        if not path.is_file():
            failures.append(f"缺少 workload {path.name}")
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload["workload_id"] != "workload-" + scenario["run_id"]:
            failures.append(f"{path.name}: workload_id 不一致")
        if sum(payload["telemetry"]["batches"]) + payload["telemetry"]["initial_records"] != final_record_count(scenario):
            failures.append(f"{path.name}: 批次与场景记录数不一致")

    # 4) run 包：checksums、F 质检、B 模型、与输入的字节交叉核对
    for scenario in SCENARIOS.values():
        run_dir = raw_root / scenario["run_id"]
        if not run_dir.is_dir():
            failures.append(f"缺少 run 包 {scenario['run_id']}")
            continue
        for finding in common.verify_checksums(run_dir):
            failures.append(f"{scenario['run_id']}: {finding.code} {finding.locator} {finding.message}")
        report = fvalidate.validate_run(run_dir)
        for finding in report.errors:
            failures.append(f"{scenario['run_id']} F质检: {finding.code} {finding.locator} {finding.message}")
        for problem in _check_run_models(run_dir, models):
            failures.append(f"{scenario['run_id']} B模型: {problem}")
        # input_refs 只允许一条电力输入：device.json 曾以相同 id 出现在四个 run 里，
        # 被 F/B 的同源分组当成"同一输入"，四个 run 连成一组后无法划分 train/validation。
        input_refs = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))["input_refs"]
        if len(input_refs) != 1:
            failures.append(f"{scenario['run_id']}: input_refs 应只有 1 条电力输入，实际 {len(input_refs)} 条")
        else:
            ref = input_refs[0]
            if ref["id"] != scenario["input_id"]:
                failures.append(f"{scenario['run_id']}: input_refs[0].id={ref['id']!r} 应为输入包 id")
            if ref["path"] != "inputs/readings.jsonl":
                failures.append(f"{scenario['run_id']}: input_refs[0].path 应为 inputs/readings.jsonl")
        for wrong in (ref for ref in input_refs if ref["path"].endswith("device.json")):
            failures.append(f"{scenario['run_id']}: 预建配置 {wrong['path']} 不得登记到 input_refs")
        # 采集文件必须是输入记录的前 N 条逐字节保留（含缺测/非法行）
        records = [json.loads(line) for line
                   in (input_paths(scenario["input_id"], inputs_root)["jsonl"])
                   .read_text(encoding="utf-8").splitlines() if line.strip()]
        final_files = json.loads((run_dir / "final_files.json").read_text(encoding="utf-8"))
        telemetry = next(f for f in final_files["files"] if f["resource_id"] == "telemetry")
        expected = jsonl_bytes(records[:final_record_count(scenario)])
        if telemetry["content_sha256"] != sha256_bytes(expected):
            failures.append(f"{scenario['run_id']}: 采集文件 hash 与输入前 N 条不一致")
        initial_files = json.loads((run_dir / "initial_files.json").read_text(encoding="utf-8"))
        initial = next(f for f in initial_files["files"] if f["resource_id"] == "telemetry")
        expected_initial = jsonl_bytes(records[:scenario["initial_telemetry_records"]])
        if initial["content_sha256"] != sha256_bytes(expected_initial):
            failures.append(f"{scenario['run_id']}: 初始采集文件 hash 与预建条数不一致")
        # metadata 与 manifest 的 spec_refs 必须一致（F 也会检查，这里提前报）
        metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        if metadata["spec_refs"] != manifest["spec_refs"]:
            failures.append(f"{scenario['run_id']}: metadata 与 manifest 的 spec_refs 不一致")
        print(f"[verify] run {scenario['run_id']}: F 质检 {report.status} "
              f"(error={len(report.errors)} warning={len(report.warnings)}) "
              f"B 模型 {'通过' if not _check_run_models(run_dir, models) else '未通过'}")

    # 5) 场景包：C 的 runner 需要 manifest 同目录下有 specs/、basis/、inputs/
    bundles_root = Path(args.bundles_root)
    for scenario in SCENARIOS.values():
        bundle = bundles_root / scenario["run_id"]
        if not bundle.is_dir():
            failures.append(f"缺少场景包 {scenario['run_id']}（运行 bundles 步骤）")
            continue
        for need in ("manifest.json", "specs/business_spec.json", BASIS_DOC, "inputs/readings.jsonl"):
            if not (bundle / need).is_file():
                failures.append(f"场景包 {scenario['run_id']} 缺 {need}")
        if (bundle / "inputs" / "device.json").is_file():
            failures.append(f"场景包 {scenario['run_id']} 的 inputs/ 里不应有 device.json")
        print(f"[verify] bundle {scenario['run_id']}: 结构完整")

    if failures:
        print("\n[verify] 未通过：", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return EXIT_DATA_INVALID
    print("\n[verify] 全部通过：输入可重建、manifest 与 run 包结构有效（fixture，非真实 Linux 证据）")
    return EXIT_OK


def _check_manifest(payload: dict, manifests_root: Path, authorized: set[str], models: Any) -> list[str]:
    problems: list[str] = []
    try:
        models.checked("ScenarioManifest", payload)
    except Exception as exc:  # noqa: BLE001
        problems.append(f"ScenarioManifest: {exc}")
        return problems
    for key, spec_ref in payload["spec_refs"].items():
        target = manifests_root / spec_ref["path"]
        if not target.is_file():
            problems.append(f"spec_refs.{key} 引用的载荷不存在：{spec_ref['path']}")
        elif sha256_bytes(target.read_bytes()) != spec_ref["sha256"]:
            problems.append(f"spec_refs.{key} 的 hash 与实际文件不符")
    for operation in payload["operations"]:
        auth = operation["basis_ref"]["authorization_id"]
        if auth not in authorized:
            problems.append(f"{operation['operation_id']} 引用了未知授权 {auth}")
    return problems


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="D：生成电力输入、正常场景 manifest 与 fixture run 包（schema 3.1）")
    parser.add_argument("step", nargs="?", default="all",
                        choices=["inputs", "manifests", "runs", "bundles", "verify", "all"])
    parser.add_argument("--inputs-root", default=str(D_ROOT / "data" / "inputs"))
    parser.add_argument("--manifests-root", default=str(D_ROOT / "data" / "manifests" / "normal"))
    parser.add_argument("--workloads-root", default=str(D_ROOT / "data" / "workloads"))
    parser.add_argument("--raw-root", default=str(D_ROOT / "data" / "raw" / "normal"))
    parser.add_argument("--bundles-root", default=str(D_ROOT / "data" / "run-bundles"))
    parser.add_argument("--specs-from", default=None,
                        help="规格载荷来源目录（默认 <manifests-root>/specs；首次需用 B 的 make_demo.py 生成）")
    parser.add_argument("--code-commit", default=None,
                        help="生成时的代码提交；未知就留空，此时依赖 source_archive_ref")
    parser.add_argument("--force", action="store_true", help="覆盖已生成的产物")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            pass
    args = build_parser().parse_args(argv)
    if args.step in ("inputs", "all"):
        cmd_inputs(args)
    if args.step in ("manifests", "all"):
        cmd_manifests(args)
    if args.step in ("runs", "all"):
        cmd_runs(args)
    if args.step in ("bundles", "all"):
        cmd_bundles(args)
    if args.step in ("verify", "all"):
        return cmd_verify(args)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
