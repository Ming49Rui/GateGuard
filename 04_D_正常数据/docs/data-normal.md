# D 电力业务输入与正常采集场景

文档版本 3.2，数据 schema **3.1**，生成器 `D-prepare-power-0.1.0`，
更新于 2026-12-01。任务编号 **D**（辅助数据任务，不增加参赛成员）。

**当前状态：只有 synthetic 输入与 fixture 场景。** 本文件描述的一切都在 Windows 上
生成，没有 Ubuntu 虚拟机、没有内核保护、没有真实系统调用，也没有一次真实停止/重启。
fixture 通过结构校验**不等于**真实采集、限权或恢复通过（08 §8、12 §2.5）。

## 0 放在哪里（组长约束）

组长要求 D 只改自己的文件夹，因此 D 的产物全部放在 `04_D_正常数据/` 内，**没有**写进
仓库根部的 `data/`、`scripts/`、`docs/`：

```text
04_D_正常数据/
  README.md                 # 角色入口
  scripts/data/prepare_power.py   # 唯一生成入口（含 verify）
  data/inputs/              # 3 个输入包
  data/workloads/           # 4 份业务配置
  data/manifests/normal/    # 五个规格副本 + 4 个 ScenarioManifest
  data/raw/normal/          # 4 个 fixture run 包
  docs/data-normal.md       # 本文件
  docs/handoffs/D.md        # 交接记录
```

目录结构刻意与 08 §4 的仓库布局一一对应，所以将来放开限制时可以整目录搬走：

```powershell
# 由组长/C 决定时机后执行（D 现在不做）
git mv 04_D_正常数据/data/inputs            data/inputs
git mv 04_D_正常数据/data/workloads         data/workloads
git mv 04_D_正常数据/data/manifests/normal  data/manifests/normal
git mv 04_D_正常数据/data/raw/normal        data/raw/normal
git mv 04_D_正常数据/scripts/data/prepare_power.py scripts/data/prepare_power.py
git mv 04_D_正常数据/docs/data-normal.md    docs/data-normal.md
git mv 04_D_正常数据/docs/handoffs/D.md     docs/handoffs/D.md
```

生成器的四个根目录都可用 `--inputs-root`/`--manifests-root`/`--workloads-root`/
`--raw-root` 指到别处，搬走后把命令里的默认路径换掉即可，不必改代码。

## 1 范围

D 负责 04_D 提示词列出的内容：业务输入、正常场景 manifest、自采的 run 包与交接说明。
不碰 `examples/power_gateway/`、系统核心、`processed/` 与 `splits/`（F 唯一维护）。

首版只做**一个采集服务、一个保护挂载点、已有文件的读写**：`config/device.json` 只读、
`telemetry/readings.jsonl` 与 `logs/collector.log` 只追加。不建文件、不轮转、不跨日、
不做报表/维护服务（12 §3.2）。

## 2 输入

三个输入包，seed/时段/量级/质量瑕疵都不同，保证正常规则生成与独立正常检查不共用输入。

| input_id | 记录 | 设备 | 时段（UTC） | quality（valid/missing/invalid） | 用途 |
|---|---|---|---|---|---|
| `pwr-n1-train-001` | 240 | meter-01/02 | 11-24 起 2 天，900 s | 240 / 0 / 0 | 启动、重启共用主输入 |
| `pwr-n2-holdout-001` | 96 | meter-01/02 | 11-26 起 1 天，900 s | 83 / 8 / 5 | 独立正常检查，不参与规则生成 |
| `pwr-n3-short-001` | 24 | meter-01/02 | 11-27 12:00 起 6 h | 22 / 2 / 0 | 换输入场景 |

`readings.jsonl` / CSV 源文件的完整 SHA-256 见
[data/inputs/README](../data/inputs/README.md)，也写在每个包的 `input-provenance.json` 里。

字段规则：`source_time` 为 UTC、`Z` 结尾；`voltage_v`/`current_a`/`active_power_kw`
为有限数值或 null；`active_power_kw` 由生成器独立采样，**没有**用 U×I 或功率因数 1
反推；`quality` 三态；`source_type` 固定 `synthetic`。缺测写 null，非法输入保留原值只标
`invalid`，两者都不删行。**输入设备 ID 只是命名，不产生任何权限**；电压越界是输入质量
问题，不是权限 violation。

## 3 正常场景与覆盖

| 场景（manifest） | run_id | instance_id | 输入 | 操作 | 采集条数 | 覆盖 |
|---|---|---|---|---|---|---|
| `scenario-normal-startup-sampling` | `normal-start-001` | `…-a` | n1 | 9 | 240 | 启动读配置、三批写采集、写日志、低频重载配置 |
| `scenario-normal-restart` | `normal-restart-001` | `…-b` | n1 前 24 条 | 7 | 24 | 续号、新实例身份、连续写 |
| `scenario-normal-input-switch` | `normal-input-switch-001` | `…-c` | n3 | 7 | 24 | 换输入、缺测保留 |
| `scenario-normal-holdout` | `normal-holdout-001` | `…-d` | n2 | 6 | 96 | 独立正常检查、缺测+非法保留 |

对照 12 §3.2 的正常需求清单：

| 必须核对的正常需求 | 本批覆盖 | 说明 |
|---|---|---|
| 启动/重启：读指定配置、向已有文件写入、重启后用新实例身份 | 覆盖 | 启动与重启各有独立 run，`instance_id` 不同；文件都是预建的 |
| 持续采样：数据写入、业务记录序号、日志、输入质量处理 | 覆盖 | 分批追加、日志记录累计条数与缺测/非法数、序号连续 |
| 输入量/速率变化：小范围有意义变化，不只换 seed | 覆盖 | 三个输入的时段、量级、电流基准与质量瑕疵都不同 |
| 异常退出后再启动：记录实际低频访问 | **部分** | 重启场景只做“正常停止后再启动”；崩溃退出后的残留 fd/临时状态**未测** |

`normal-start-001` 与 `normal-restart-001` 同 family（`family-normal-lifecycle`）且共用
输入，按 12 §6.1 必须整组进同一个 split；`input-switch` 与 `holdout` 各自 family 与输入。
**具体 split 由 F 决定**，D 只提供 `family_id`、`comparison_id`（全为 null）与
`metadata.input_refs`。

按 input id/hash 分组现在是三组，F 可以直接划分（D 的建议，最终由 F 定）：

| 组（input） | run | 建议 |
|---|---|---|
| `pwr-n1-train-001` | `normal-start-001`、`normal-restart-001` | train |
| `pwr-n3-short-001` | `normal-input-switch-001` | validation |
| `pwr-n2-holdout-001` | `normal-holdout-001` | test（独立输入，从未参与规则生成） |

> 2026-12-01 修正：`metadata.input_refs` 原来每条 run 都带一个 `id=device.json` 的预建
> 配置副本，四条 run 因此被当成"同一输入"连成一个连通组，F 划分时报
> `GROUP_SPLIT_CONFLICT`。现在 input_refs 只登记电力输入（`inputs/readings.jsonl`），
> 配置副本仍随包交付并由 checksums 覆盖，但不再参与分组。详见
> [data/raw/README](../data/raw/README.md)。

## 4 run 包（fixture）

四个 run 包在 `data/raw/normal/<run_id>/`，结构按 08 §4：`events.jsonl`、
`decisions.jsonl`（空文件，未启用 Guard）、`outcomes.jsonl`、`manifest.json`、
`metadata.json`、`initial_files.json`、`final_files.json`、`specs/`、`checksums.sha256`，
另带 `basis/collector-duty.md`、`source/prepare_power.py`、`inputs/`（`readings.jsonl` 是
唯一被 `input_refs` 登记的电力输入；`device.json` 是预建配置副本，**不写进 input_refs**，
避免它把四个 run 连成同一个输入分组）。

| run_id | 事件 | outcomes | 采集文件 | `checksums.sha256` 的 SHA-256 |
|---|---|---|---|---|
| `normal-start-001` | 18 | 9 | 240 条 | `538ebb2b919311693732dba912f7434f1fd0b1e44bc5c20dee4fec0b3563646b` |
| `normal-restart-001` | 14 | 7 | 24 条 | `db0ad1f716aacbc4d86de8e8887c155f6bccb9b77f5ed2284285b3820b5b0291` |
| `normal-input-switch-001` | 14 | 7 | 24 条 | `ddaa2879e14d1edf88ddf41db4b15f510c52882aaeb9ca8196966c1ae9e25e89` |
| `normal-holdout-001` | 12 | 6 | 96 条 | `b8ae4f9506624b4e2520a5606518a86ef8a3789663753d20028956578829c489` |

> 上表的 hash 是 2026-12-01 的快照；**重建后以 `data/raw/normal/index.json` 为准**
> （`runs` 步骤每次自动写，含 run_id / family / 事件数 / 采集条数 / quality 计数 /
> `checksums_sha256`），F 的 `run_refs[].sha256` 直接取该文件的值。

要点：

- `evidence_kind` 全部是 `fixture`；`metadata.notes` 明写“FIXTURE / synthetic only”；
- `pid`/`tgid`/`starttime`/`cgroup_id` 一律 null——没有真实进程可观测，**不编造 PID**；
- 业务动作与 `open` 分开：`open` 是机制事实，`operation_id` 留 null 并计入
  `collection_summary.uncorrelated_count`，不用时间相近硬关联；
- `final_files.json` 的采集文件 hash 等于**输入 JSONL 前 N 条的字节**，可直接交叉核对
  （缺测/非法行原样保留）；
- **空文件都是有意为之**：`decisions.jsonl` 为 0 字节是“未启用 Guard”的表示（08 §4、
  12 §5，原因与 `mode=learning` 写在该包 `metadata.notes`）；输入包 `live/` 下的
  telemetry/logs 空文件是“已存在但无记录”的预建初态，用来验证不需要 create 权限。
  空 ≠ 缺测：缺测是 `readings.jsonl` 里 `quality=missing` 且三个电量为 null；
- 包内 `source/prepare_power.py` pin 住生成器字节；生成器升级后重建会改变
  `checksums.sha256`，必须同步更新本文与 [交接记录](handoffs/D.md) 的 hash。

## 5 命令与结果（2026-12-01 实际执行）

环境：Windows + Python 3.12.14（harness 自带运行时），纯标准库，无第三方依赖。

```powershell
$env:PYTHONUTF8 = '1'
python 04_D_正常数据/scripts/data/prepare_power.py inputs --force
python 04_D_正常数据/scripts/data/prepare_power.py manifests --specs-from tmp/b-specs-for-d/specs --force
python 04_D_正常数据/scripts/data/prepare_power.py runs --force --code-commit eaec62738b23aa5aeafb9b0ee60c24cbaf726097
python 04_D_正常数据/scripts/data/prepare_power.py verify
python scripts/data/validate.py --run 04_D_正常数据/data/raw/normal/normal-start-001
```

| 命令 | 退出码 | 结果 |
|---|---|---|
| `prepare_power.py inputs --force` | 0 | 3 个输入包（240/96/24 条） |
| `prepare_power.py manifests --specs-from …` | 0 | 5 个规格 + 4 个 manifest + 4 个 workload |
| `prepare_power.py runs --force …` | 0 | 4 个 fixture run 包 |
| `prepare_power.py verify` | 0 | 输入字节能重建、manifest/run 结构有效 |
| `validate.py --run normal-start-001` | 0 | `passed`，0 error / 18 warning（全部是 `EVIDENCE_NOT_REAL`） |

`verify` 做四类检查：输入字节重建比对、checksums、F 的 `validate_run`、B 的
`ScenarioManifest`/`Metadata`/`TargetSpec`/`Event`/`Outcome`/`FileTruth` 与五个规格模型。

## 6 已检查 / 未检查

**已检查（有证据）**

- 三个输入的字段集合、UTC 时间严格递增、`record_id` 唯一、缺测只写 null、非法保留原值；
- 输入包与 run 包的 `checksums.sha256` 全覆盖，重建后逐字节一致；
- 四个 manifest 通过 B 的 `ScenarioManifest` 校验，`basis_ref` 都能对到 BusinessSpec 的
  `duty-config`/`duty-telemetry`/`duty-logs`，`spec_refs` 的 hash 与实际文件相符；
- 四个 run 包通过 F 的 `validate_run`（0 error）与 B 的模型校验；
- `metadata.spec_refs == manifest.spec_refs`，`metadata.run_id == 目录名`；
- 采集文件与输入前 N 条字节一致（含缺测/非法行），重启场景的初始文件 hash 与预建 8 条一致。

**未检查（如实标 not_checked，不冒充）**

| 项 | 缺什么 | 负责 |
|---|---|---|
| 真实采集 | Ubuntu 上的 `events.jsonl`（BPF 观测、真实 PID/cgroup/时钟） | A + C + D |
| 场景执行 | C 的 `ScenarioRunner`/`Gateway`（`03_C_工程集成` 目前只有 README） | C |
| 授权真值 | BusinessSpec 的 `approval.status` 仍为 `pending`，岗位表待组长批准 | B + 组长 |
| 崩溃后重启 | 异常退出遗留 fd/临时文件/半条记录的恢复语义 | A + C |
| 结构正式准入 | B 的 `Dataset.validate` 需要 dataset 包（F 的 `processed/`） | B + F |
| 恢复 | 与 D 无关，属 E/C 的一次手动恢复 | E + C |
| 性能 | 未测量，不给任何数字 | 组长 |

## 7 交接

完整记录见 [docs/handoffs/D.md](handoffs/D.md)。要点：

- **给 C**：`data/inputs/*/live/`（预建 config/telemetry/logs）、
  `data/manifests/normal/*.json`、`data/workloads/*.json`（业务批次与质量规则）。
  C 需要决定：场景驱动是否按 manifest 的 operations 顺序、`open` 是否要单独登记为
  操作（当前 D 按“不单独声明”处理），以及日志格式。
- **给 B**：本批未新增字段；`family_id`/`input_refs` 用于切分；`quality` 的
  `missing`/`invalid` 语义已固定为“保留并标记”，若 B 的规则学习需要不同投影，请在
  约束里表达，不要改 D 的输入。
- **给 F**：四个 run 包（可直接 `validate.py --run` 复核）、输入 hash 与
  `family`/`input` 关系。F 据此决定 train/validation 分组；本批没有 test。
- **给 E**：`pwr-n2-holdout-001` 的缺测/非法行可作“允许写入但内容不合业务约束”的素材；
  越权与恢复仍需 E 自己的 manifest 与独立证据，不能引用 D 的 normal 包当反例。

## 8 对齐《接口与协作规范（分发版 v1.0）》

组长 2026-12-01 发布的分发版 v1.0 没有改 schema，也没有新增字段；下面逐条对照 D 的
落实位置。没有写的条款（如 §7 划分、§9 A/B/C 联调、§10 恢复）不属 D。

| v1.0 条款 | 要求 | D 的落实 | 状态 |
|---|---|---|---|
| §2 职责表 | 正常场景：D 交 manifest、来源、预期业务结果、原始 run | `data/manifests/normal/*.json`、`input-provenance.json`、`expected_outcomes`、`data/raw/normal/*` | 满足 |
| §3.2 布局 | 四根 config/telemetry/logs/reports；reports 预建 `prebuilt_test.txt` | 三个输入包的 `live/` 均有四根，reports 是带说明的占位文件 | 满足 |
| §3.3 准备归属 | 预建文件由可信准备程序产生，不算 collector 权限 | `live/` 明确标注为 D 给 C 的原型，正式由 C 的 prep 产出 | 说明到位 |
| §4.2 路径 | `root_relative_path` 写分区名；`relative_path` 相对资源根 | `device.json` / `readings.jsonl` / `collector.log`，无 `.`、无前缀 | 满足 |
| §4.4 引用 | 五项 spec_refs 固定、完整 `{id,version,path,sha256}` | 五项齐全并与 B 的规格同字节 | 满足 |
| §5.1 电力输入 | 8 字段、UTC Z、V/A/kW、缺测 null、禁 NaN、quality 三态 | 全部满足；`active_power_kw` 独立采样 | 满足 |
| §5.3 格式 | UTF-8 无 BOM、LF、不重排；seed 为整数 | `.gitattributes` 固定 LF；seed 是整数 | 满足 |
| §6.1 normal 首批 | 启动、读配置、持续写入、停止/重启、输入量变化 | 四个场景覆盖（启动采样 / 重启 / 换输入 / 独立检查） | 满足 |
| §6.3 run 包 | 含 `basis/`、`inputs/`；无 Guard 时 decisions 为空并在 metadata 说明 | 都有；原因写进 `metadata.notes` | 满足 |
| §7.1 | `Dataset.validate` 只收 dataset，不收裸 run | 交接里明确：D 的 run 包只经 F 的 `validate_run`，数据集由 F 汇总 | 说明到位 |
| §12 J3 | D 给场景、A 采集、C 运行 | `docs/handoffs/D.md` §6 的分工与所需输入 | 说明到位 |

两点需要评审注意：

1. **目录位置**：v1.0 §6.3 写 `data/raw/<label>/<run_id>/`，按组长要求 D 只能改
   `04_D_正常数据/`，所以实际是 `04_D_正常数据/data/raw/normal/<run_id>/`（层级相同，
   只多一层前缀）。组长已确认"先放 D 文件夹"，搬移命令见本文 §0。
2. **预建文件的最终归属**：C 的"可信准备程序"就绪后应替换 `live/` 下的四份文件；
   D 的这份只是让"不需要 create 能力"可以提前验证，不能当成 C 的实现已完成。

## 9 已知限制

1. 没有 Ubuntu 实验环境前，`events.jsonl` 只是契约形状的样例，不能用于任何阻断率、
   覆盖性或性能结论。
2. 输入只有合成数据；公开数据（UCI/pandapower）是后续可选扩展，接入要重新登记来源、
   许可、时区与单位，不能冒充变电站数据。
3. 只覆盖已有文件的读写；create/remove/rename/truncate/mmap 等边界动作留给 E 与 A/C，
   D 不在 normal 场景里预先声明它们的权限。
4. 场景固定“缺测/非法也写入采集文件”，这是业务选择而非唯一正确做法；若 C 或业务方
   要求跳过，需要改场景并在 `workload` 与文档同步，不能只改代码。
5. 全部产物暂放在 `04_D_正常数据/` 内（组长约束）。目录结构对应 08 §4，搬走时只需
   移动目录并把命令里的根路径换掉；**不要在未获批准时改动仓库根部的 `data/`**。
