# D 交接记录（电力业务输入与正常采集场景）

更新时间 2026-12-01。文档版本 3.2，数据 schema **3.1**，生成器 `D-prepare-power-0.1.0`。
状态：**只有 synthetic 输入与 fixture 场景**；真实 Ubuntu 采集、C 的场景入口、
A 的采集器、B 的 `Dataset.validate` 均未接入。fixture 通过结构校验不等于真实采集、
限权或恢复通过。

> **位置说明（组长约束）**：组长要求 D 只改 `04_D_正常数据/`，所以本交接记录放在
> `04_D_正常数据/docs/handoffs/D.md`，没有写进仓库的 `docs/handoffs/`。目录结构对应
> 08 §4，将来放开限制时按 [data-normal.md](../../07_开发规范与提示词/首版测试设计/data-normal.md) §0 的 `git mv` 清单整体
> 搬走即可；搬走后本文件应改名为 `docs/handoffs/D.md`。

## 1 交付文件

| 文件/目录（相对 `04_D_正常数据/`） | 作用 | 契约 |
|---|---|---|
| `scripts/data/prepare_power.py` | 输入 / manifest / workload / fixture run 的唯一生成入口，含 `verify` | 08 §4、12 §3 |
| `data/inputs/*/` | 3 个输入包：CSV 源 + JSONL + 行映射 + provenance + 预建 live 文件 | 12 §3.1、08 §3 |
| `data/workloads/*.json` | 4 份业务配置（批次、质量规则、重启策略），给 C 的提案 | 12 §3.2 |
| `data/manifests/normal/specs/` | B 的五个规格载荷（逐字节复制，审批仍 pending） | 08 §9.1 |
| `data/manifests/normal/scenario-*.json` | 4 个 `label=normal` 的 ScenarioManifest | 08 §9.3 |
| `data/raw/normal/<run_id>/` | 4 个 fixture run 包（**已随 D 文件夹提交**，可重建） | 08 §4、12 §5 |
| `docs/data-normal.md` | 输入、场景、覆盖、命令、未检查项 | — |
| `data/inputs/README.md`、`data/workloads/README.md`、`data/manifests/normal/README.md`、`data/raw/README.md` | 各目录的使用说明 | — |
| `README.md`（D 文件夹根） | 角色入口，含“现在能看到什么 / 怎么运行” | — |

未产出：真实 Linux run、`data/processed/`、`data/splits/`（F 唯一维护）、E 的
violation/boundary/recovery 场景。

## 2 真实命令与退出码（2026-12-01 实际执行）

| 命令 | 退出码 | 结果 |
|---|---|---|
| `python 04_D_正常数据/scripts/data/prepare_power.py inputs --force` | 0 | 3 个输入包：240 / 96 / 24 条 |
| `… manifests --specs-from tmp/b-specs-for-d/specs --force` | 0 | 5 规格 + 4 manifest + 4 workload |
| `… runs --force --code-commit eaec62738b23aa5aeafb9b0ee60c24cbaf726097` | 0 | 4 个 fixture run 包（18/14/14/12 事件） |
| `… verify` | 0 | 输入可重建、manifest 与 run 包结构有效 |
| `python scripts/data/validate.py --run 04_D_正常数据/data/raw/normal/normal-start-001` | 0 | `passed`，0 error、18 warning（全为 `EVIDENCE_NOT_REAL`） |
| `python 02_B_策略引擎/make_demo.py --out tmp/b-specs-for-d` | 0 | 生成 B 的 fixture 规格，作为本目录 specs 的原产地 |
| `python scripts/data/tests/test_quality.py`（完全权限下） | 0 | 18 tests OK |
| `python -m unittest discover -s tests/b`（完全权限下） | 0 | 38 tests OK（1 skipped） |

环境：Windows + Python 3.12.14（harness 自带运行时），纯标准库，无第三方依赖；
`.venv` 未创建，复现时用任意 Python 3.12。规格重建需要 `PYTHONPATH=src`。

B/F 的既有测试在默认沙箱下会因为 `tempfile` 目录被拒写而报错，这是本机 DSH 沙箱的
限制（对临时目录没有写授权），不是本批改动引起的；在完全权限下 18 + 38 项全部通过。

## 3 数据清单

| run_id | label | family_id | comparison | 输入 | 事件 | 采集条数 | 建议 split |
|---|---|---|---|---|---|---|---|
| `normal-start-001` | normal | `family-normal-lifecycle` | — | n1 | 18 | 240 | train |
| `normal-restart-001` | normal | `family-normal-lifecycle` | — | n1 | 14 | 24 | train（与 start 同组） |
| `normal-input-switch-001` | normal | `family-normal-input-switch` | — | n3 | 14 | 24 | validation |
| `normal-holdout-001` | normal | `family-normal-holdout` | — | n2 | 12 | 96 | validation（独立正常检查） |

`split` 列只是建议，最终由 F 按 12 §6.1 的连通分组决定；本批**没有 test**。

| input_id | records | quality（valid/missing/invalid） | `readings.jsonl` SHA-256 |
|---|---|---|---|
| `pwr-n1-train-001` | 240 | 240 / 0 / 0 | `ae35264a47178c2d712868fc716538bb543bac16de3026d830b37024de50f0dd` |
| `pwr-n2-holdout-001` | 96 | 83 / 8 / 5 | `6f40ac0a9ba89f7db5eba4a9ca0b3469c48675e4465efce72e14216b27f55208` |
| `pwr-n3-short-001` | 24 | 22 / 2 / 0 | `346b3fa19a2a24ddf71f69d6ddd033ce42a7039d03ae550fc19ee4e533e88dc4` |

| run_id | `checksums.sha256` 的 SHA-256（F 的 run_ref 用这个） |
|---|---|
| `normal-start-001` | `538ebb2b919311693732dba912f7434f1fd0b1e44bc5c20dee4fec0b3563646b` |
| `normal-restart-001` | `db0ad1f716aacbc4d86de8e8887c155f6bccb9b77f5ed2284285b3820b5b0291` |
| `normal-input-switch-001` | `ddaa2879e14d1edf88ddf41db4b15f510c52882aaeb9ca8196966c1ae9e25e89` |
| `normal-holdout-001` | `b8ae4f9506624b4e2520a5606518a86ef8a3789663753d20028956578829c489` |

规格载荷 hash（与 B 的 `make_demo.py` 输出一致；`business_spec` 的 `962d4c54…`
与 `learning_constraints.derived_from.sha256` 相符）：

| 规格 | SHA-256 |
|---|---|
| `subject_catalog` | `db4a75fafb5f443d8ffd5b9d66431ef76f10806e6a9c6cbc7be78aff834993d9` |
| `resource_catalog` | `ed85be7bd1df236d55afb7de0f0f02fcffe942464e91f76f3ab536ee0fa4e2f4` |
| `business_spec` | `962d4c545c35506a07de002fce97cb30a337074d8e25bfc874180114d89c2e15` |
| `learning_constraints` | `cdf2952acc71debfae406e3479023f9f8f2b7002dad9abfed95404c16a5b74d6` |
| `evaluation_inventory` | `fdc9a51e61680e0d9d7513941f58279d46e5474cc0fb357fcf57361f8e73b20d` |

## 4 已检查 / 未检查

**已检查（有证据）**

- 输入：8 字段集合、UTC 严格递增、`record_id` 唯一、缺测三个电量都为 null、
  非法记录保留原值、包内 checksums 全覆盖；
- 场景：4 个 manifest 通过 B 的 `ScenarioManifest`；每个 `basis_ref.authorization_id`
  都能对到 BusinessSpec；`spec_refs` 的 hash 与实际文件相符；
- run 包：通过 F 的 `validate_run`（0 error）与 B 的 `Event`/`Outcome`/`Metadata`/
  `TargetSpec`/`FileTruth` 模型；`metadata.spec_refs == manifest.spec_refs`；
- 一致性：采集文件 hash 等于输入前 N 条字节（缺测/非法行原样保留）；重启场景初始
  文件 hash 等于预建 8 条；`initial_files` 与 `final_files` 的 `business_sequence`
  与条数一致。

**未检查（不冒充）**

| 项 | 缺什么 | 负责 |
|---|---|---|
| 真实采集 | Ubuntu 上由 A 采集的 `events.jsonl`（真实 PID/cgroup/clock/errno） | A + C + D |
| 场景执行 | C 的 `ScenarioRunner`/`Gateway`；`03_C_工程集成` 目前只有 README | C |
| 授权真值 | BusinessSpec 仍是 `approval.status=pending`，岗位表未经组长批准 | B + 组长 |
| 崩溃后重启 | 异常退出遗留的旧 fd、半条记录、临时文件语义完全未测 | A + C |
| 正式结构准入 | B 的 `Dataset.validate` 需要 dataset 包（F 产出） | B + F |
| 进程/内核实测 | 未运行任何 Linux 命令 | A |
| 性能 | 未测量 | 组长 |

## 5 失败与排除

- 本批没有因质检失败被排除的 run；四个包均 0 error。
- 18/14/14/12 条 `EVIDENCE_NOT_REAL` warning 是**预期**：fixture 的 `evidence_kind`
  不是 `real`，F 的质检如实提醒。它不是缺陷，也不代表证据充分。
- 一次真实的失败记录：首次生成时把日志写入也当成消费输入记录，导致
  `normal-start-001` 报“输入只剩 78 条，凑不满 80 条批次”（退出码 2）。原因是
  `build_run` 未区分 telemetry 与 logs 的写入，已修正为“只有 telemetry 写入消费记录”。
  保留此记录是因为它说明生成器有实际校验，而不是能静默产出错误包。
- 环境问题（与数据无关）：本机沙箱没有把写权限继承到已存在的 `data/` 等子目录，
  写文件时用了一次性提权；`tempfile` 目录在默认沙箱下也被拒写，导致 B/F 的既有测试
  在默认模式下报错（完全权限下 18 + 38 项通过）。这属于本机环境，不影响交付物。

## 6 下一角色需要提供什么

- **C**：场景入口 `scenario run --manifest … --out …`。需要先定：是否按 manifest 的
  operations 顺序驱动；`open` 是否单独登记为操作（D 当前按“机制事实、不声明”处理）；
  日志格式是否与 `data/workloads/*.json` 的批次一致。D 已给出预建 live 文件与批次。
- **A**：真实采集器 + 真实 `events.jsonl`（含 BPF 序号、真实 errno、`clock_id`）。
  D 拿到后把 `data/raw/normal/<run_id>/events.jsonl` 换成实测结果，`evidence_kind`
  改 `real`，并重算 checksums；到那时 fixture 结论才可升级为真实结论。
- **B**：岗位表与 BusinessSpec 的正式审批；若 `duty-telemetry` 的目录匹配范围
  （当前 `.` + max_depth 1，非递归）需要收紧到具体文件，请在规格里改，D 随包重新生成。
- **F**：用四个包做一次 `validate.py --run` 与分组；本批没有 test，独立正常检查在
  validation 里，不要把它们拆开或混入 train。
- **E**：`pwr-n2-holdout-001` 的缺测/非法行可作“允许写入但内容不合业务约束”的素材；
  越权/恢复需 E 自己的 manifest 与独立证据，不能拿 D 的 normal 包当反例。
- **组长**：确认“缺测/非法也写入采集文件”这条业务规则是否接受；若要求跳过，需同步改
  `workload`、manifest 的 `expected_outcomes` 与本文，不能只改代码。另需确认将来是否
  把 `04_D_正常数据/` 下的目录搬回 08 §4 的仓库位置。

## 7 对齐《接口与协作规范（分发版 v1.0）》

2026-12-01 组长发布 v1.0。**没有 schema 变化、没有新增字段**，D 的既有产物继续有效；
本轮只补了两处：

| v1.0 条款 | 原来 | 本轮处理 |
|---|---|---|
| §3.2 四根布局 | `live/` 只有 config/telemetry/logs | 三个输入包各补 `live/reports/prebuilt_test.txt`（职责外占位，normal 不访问） |
| §3.3 准备归属 | 未说明最终由谁产出预建文件 | 在 `data/inputs/README.md` 与 `docs/data-normal.md` 注明：`live/` 是 D 给 C 的原型，正式由 C 的可信准备程序产出 |

逐条对照表（§2/§3.2/§3.3/§4.2/§4.4/§5.1/§5.3/§6.1/§6.3/§7.1/§12-J3）在
[../data-normal.md §8](../../07_开发规范与提示词/首版测试设计/data-normal.md) 里，结论是全部满足或已说明。

仍按组长要求：包放在 `04_D_正常数据/data/raw/normal/<run_id>/`（v1.0 §6.3 写的是
`data/raw/<label>/<run_id>/`，层级相同、多一层前缀；组长已确认先放 D 文件夹）。

## 8 F 阶段 2 反馈与修复（2026-12-01）

F 拿 4 个包跑了 F 质检 → split → B 的 `Dataset.validate`，结论与处理如下。

**F 的结论（D 照录）**

- 四个包 F 质检 **passed，0 error**；warning 共 58 条，全是 `EVIDENCE_NOT_REAL`
  （`evidence_kind=fixture`、launcher 是 D 的 fixture builder）。所以这 4 个包**只能做
  管道联调，不能当阶段 2 的准入证据**，要等 A 的真采集。
- 全放 train 时 B validate = passed；想划分出测试集时报 `GROUP_SPLIT_CONFLICT`。

**阻塞点与责任**：每个 run 的 `metadata.input_refs` 都带一条 `id=device.json` 的预建配置
副本，四条 run 共用同一个 id，被 F/B 的"同 input id/hash 即同源"规则连成一个连通组，
于是无法划分。**这是 D 的 metadata 问题，不是 F 的代码问题。**

**D 的修法（采用的是 F 两案里的第一个）**：`input_refs` 只登记电力输入
`{id: <input_id>, path: inputs/readings.jsonl}`；`inputs/device.json` 仍随包交付、被
checksums 覆盖、其 hash 记在 `initial_files`/`final_files`，但不再参与分组。没有改字段、
没有改 schema，F 不用改代码。

**修复后的分组（三组，可直接划分）**

| 组 | run | 建议 |
|---|---|---|
| `pwr-n1-train-001` | `normal-start-001`、`normal-restart-001` | train |
| `pwr-n3-short-001` | `normal-input-switch-001` | validation |
| `pwr-n2-holdout-001` | `normal-holdout-001` | test |

**防回归**：`prepare_power.py verify` 现在会硬检查每个 run 的 `input_refs`：必须恰好 1 条、
id 等于输入包 id、path 为 `inputs/readings.jsonl`，且**禁止出现 device.json**。

> 状态：本修复已在工作区完成并通过 `verify`，**尚未提交/推送**（等网络）。F 拿到新包后
> 重新 split 即可；D 这边的 fixture 结论不因修复而升级为真实证据。

## 9 真实运行准备（2026-12-01 晚，按组长最新指令）

组长要求把 fixture 转成真实 Linux 正常 run。本轮已做：

| 交付 | 说明 |
|---|---|
| `data/run-bundles/<run_id>/` | 按 C 的 `scenario.py` 实际要求组织的可直接运行场景包：`manifest.json` + `specs/` + `basis/` + `inputs/readings.jsonl` + `target.template.json` |
| `scripts/data/check_real_run.py` | 真实 run 验收检查器（10 项），重点核对：证据是否 `real`、采集记录是否新增、normal 动作有没有 deny、（未开 Guard 时该项标 `not_checked`）、input_refs 是否只有一条电力输入 |
| `docs/real-run-plan.md` | 给 C 的对接契约、四个场景清单、验收顺序、组长要求的字段落点 |

要点：

- C 的 runner 会把 `inputs/` 下**每个文件**登记成 `input_refs`，所以场景包的 `inputs/`
  **只放 `readings.jsonl`**，不放 `device.json`（否则 F 的连通组问题会复发）。
- `target.template.json` 只是模板，C 必须用真实登记值填 `instance_id`/`cgroup_path`/
  `cgroup_id`/`launcher`/`live_root`；`/srv/gateguard/live` 是占位路径。
- 现在的 batch 只能 `--mode control`（enforcing 需要 B 的 bundle 与 A 的安装）。
  **control 阶段不能证明"没有误拦截"**，检查器会如实标 `not_checked` 并给 warning。
- 在 fixture 包上试跑检查器：`exit=2`，正确报出"18/18 条事件不是 real、os_info=fixture、
  launch_info=fixture"，同时结构/checksum/规格引用/记录增量（delta=240）都通过。

## 10 已知限制

- 没有 Ubuntu 环境前，所有 run 都只是契约形状样例，不能用于阻断率/覆盖性/性能结论。
- 输入是合成数据，`device_id` 只是命名；不映射真实设备，不产生任何主机权限。
- 只覆盖已有文件读写；create/remove/rename/truncate/mmap、日志轮转、跨日文件、
  报表/维护服务都不在本批。
- run 包内嵌生成器源码（`source/prepare_power.py`），生成器升级后重建会改变
  `checksums.sha256`，必须同步更新本文件与 `data-normal.md` 的 hash。
