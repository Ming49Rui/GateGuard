# 模拟采集网关（C）

目标：一个受信启动的普通采集服务，读取 `config/device.json`，写
`telemetry/readings.jsonl` 和 `logs/collector.log`，提供 `health()`。

首版只做一个 collector；reporter/maintainer、reports 服务暂不做。
具体接口见 `docs/首版范围与后续扩展.md`、`docs/data-contract.md` 和 v1.0 规范。

## 预建文件（可信准备）

`scripts/setup_live_tree.sh` 是准备入口，不是 collector。它可以复制 D 的 live 原型，
也可以创建空树；collector 只读配置、只追加已有 telemetry/logs。

```bash
# 在 VM 里，使用 D 的 pwr-n1-train-001 原型
bash scripts/setup_live_tree.sh \
  --live-root /home/ubuntu/gg-sandbox/mnt/live \
  --source '04_D_正常数据/data/inputs/pwr-n1-train-001/live'

# 或创建一个只含默认配置的空树
bash scripts/setup_live_tree.sh --live-root /tmp/gg-live
```

目录固定为：

```text
live/config/device.json
live/telemetry/readings.jsonl
live/logs/collector.log
live/reports/prebuilt_test.txt
```

## 最小 collector

代码在 `src/gateguard/gateway.py`，本目录的 `run.py` 只是启动包装。

```bash
python -m pip install setuptools
python -m pip install -e . --no-build-isolation
python examples/power_gateway/run.py --root /tmp/gg-live --once
python -m gateguard.cli gateway health --root /tmp/gg-live
```

`gateway sample` 是调试入口，会调用准备方法；正式 collector 的 `sample_once()` 不建树。

## TargetSpec / 资源样例

- `target.json`：B `TargetSpec` 可校验的 fixture，`evidence_kind=fixture`；
- `resources.json`：四根 `config/telemetry/logs/reports`，B `ResourceCatalog` 可校验。

真实 `cgroup_path`/`cgroup_id`/`launcher` 要等 A 确认，不能把 fixture 当真实。

## Fixture ScenarioRunner

```bash
PYTHONPATH=src python -m gateguard.cli scenario run \
  --manifest '04_D_正常数据/data/manifests/normal/scenario-normal-startup-sampling.json' \
  --out /tmp/c-run-001 \
  --target examples/power_gateway/target.json \
  --mode control
```

它会生成 run 包，但所有主机观察都是 `fixture`，没有真实进程、cgroup 或内核执行。
`--mode enforcing` 会明确返回 `CAPABILITY_UNSUPPORTED`。

还没做的：真实 Collector、BPF 规则、cgroup 冻结、Btrfs 停服恢复、只读面板。
