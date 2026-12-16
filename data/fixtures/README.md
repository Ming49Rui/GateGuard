# data/fixtures/normal — D 的 run 包（当前全部是 fixture）

**这里的四个包都是 fixture，不是真实 Linux 采集结果。** 每个包的 `metadata.notes`
都写着 `FIXTURE / synthetic only`，`evidence_kind` 全部是 `fixture`，`pid`/`tgid`/
`starttime`/`cgroup_id` 一律 null（没有真实进程可观测，不编造 PID）。

这些包供离线校验和字段对照使用。真实实验由单独的运行目录保存，样例中的来源文件和校验值保留生成时的版本。

| run_id | 场景 | 事件 | 采集条数 | `checksums.sha256` 的 SHA-256 |
|---|---|---|---|---|
| `normal-start-001` | 启动 + 持续采样 | 18 | 240 | `fbde8dcceb3158c5bdb3c7d283b1e6b97b54aac021270b98eda19b651c99d690` |
| `normal-restart-001` | 停止/重启 | 14 | 24 | `8b27c865d0ac8536cb734baf64ad31989e5d17317132e71f25a257072d9dcbc1` |
| `normal-input-switch-001` | 换输入 | 14 | 24 | `9d46a1a1c331d25ac1ba11cdf7484779f449772df4a8a815498adb8a7f640194` |
| `normal-holdout-001` | 独立正常检查 | 12 | 96 | `7c38acbbaddc9e14668b5316ef65931e43cc197ccb23eb29791db085c1e1dcb4` |

> **hash 以 `normal/index.json` 为准**：每次 `runs` 重建都会更新它（run_id、family、
> 事件数、采集条数、quality 计数、`checksums_sha256`）。本表是 2026-12-01 的快照；
> F 写 `dataset.json` 的 `run_refs[].sha256` 时直接取 `index.json` 里的值。

### 空文件不是失败

四个包里的 `decisions.jsonl` 都是 **0 字节**，这是 08 §4 / 12 §5 的要求：**未启用 Guard
时 decisions 是空文件**，原因和模式写在 `metadata.json`（`mode=learning`，`notes` 里有
一句“decisions.jsonl 是空文件：未启用 Guard…本批没有任何后端裁决”）。

同理，`data/inputs/<input_id>/live/telemetry/readings.jsonl` 与 `live/logs/collector.log`
也是 0 字节的**预建文件**：它们代表“文件已存在、还没有记录”，这样场景只做读写、
不需要 create 能力（12 §3.2）。空 ≠ 缺测，也不等于采集失败——真正表示缺测的是
`readings.jsonl` 里 `quality=missing` 且三个电量为 null 的记录。

## 包内结构

```text
data/fixtures/normal/<run_id>/
  events.jsonl          # 契约形状的观测样例（evidence_kind=fixture）
  decisions.jsonl       # 空文件：未启用 Guard，原因见 metadata.notes
  outcomes.jsonl        # 每个业务操作一条结果
  manifest.json         # 场景与独立授权预期
  metadata.json         # run/实例/seed/clock/输入 hash/采集摘要
  initial_files.json    # 初始文件事实
  final_files.json      # 场景结束后的文件事实
  specs/                # 五个规格载荷副本（与 data/manifests/normal/specs 同字节）
  basis/collector-duty.md   # 依据文档副本（B 的岗位表）
  inputs/               # readings.jsonl（唯一被 input_refs 登记的电力输入）+ device.json（预建配置副本）
  source/prepare_power.py   # 生成器源码归档，pin 住产出这个包的字节
  checksums.sha256
```

### input_refs 只登记电力输入（F 阶段 2 的分组前提）

`metadata.input_refs` **只有一条**：`{id: <input_id>, path: inputs/readings.jsonl}`。
`inputs/device.json` 是预建配置的副本，**不写进 input_refs**——它曾在四个 run 里共用一个
`device.json` 的 id，被 F/B 的"同 input id/hash 即同源"规则当成同一输入，四个 run 连成
一个连通组，导致无法划分 train/validation（F 报的 `GROUP_SPLIT_CONFLICT`）。配置副本仍随
包交付、被 checksums 覆盖，其 hash 也记在 `initial_files`/`final_files` 的 `content_sha256`。

修正后按 input id/hash 分组只剩三组，可以直接划分：

| 组（input） | run | 建议用途 |
|---|---|---|
| `pwr-n1-train-001` | `normal-start-001`、`normal-restart-001` | train（同 family、同输入，必须同组） |
| `pwr-n3-short-001` | `normal-input-switch-001` | validation |
| `pwr-n2-holdout-001` | `normal-holdout-001` | test（独立输入，从未参与规则生成） |

`final_files.json` 里采集文件的 hash 等于**输入 JSONL 前 N 条的字节**（缺测/非法行原样
保留），可以不解包就直接交叉核对；`initial_files.json` 在重启场景等于预建的前 8 条。

## 重建与核对

```powershell
$env:PYTHONUTF8 = '1'
python scripts/data/prepare_power.py runs --force
python scripts/data/prepare_power.py verify
```

`verify` 会核对 checksums、跑 F 的 `validate.py` 与 B 的模型校验，并把采集文件 hash
与输入重新算一遍。重建后上表的 checksum 应当不变；若变了，说明生成器版本变了，
需要同步更新本文件与 `docs/testing/data-normal.md`、`docs/development/handoffs/D.md` 里的 hash。
