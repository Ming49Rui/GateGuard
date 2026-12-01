# F 交接记录（数据质检、规范化、划分与统计）

更新时间 2026-12-01。文档版本 3.2（首版范围收缩），数据 schema **3.1**，
工具版本 `0.2.0`，转换版本 `F-normalize-0.2.0`。
状态：**只在自造 fixture 上验证**；B 的 `Dataset.validate` 已接入并通过，
真实 run 包与 C 的 `recovery_report.json` 仍未接入。

## 1 交付文件

| 文件 | 作用 | 契约 |
|---|---|---|
| `scripts/data/_common.py` | 3.1 常量、引用结构、checksums、报告三态 | 08 §2/§9.1 |
| `scripts/data/validate.py` | run / dataset 质检 + `--gate` 九项准入 | 08 §3/§9、12 §7 |
| `scripts/data/normalize.py` | NormalizedEvent 派生（资源/主体映射、准入标记） | 08 §9.4、12 §6 |
| `scripts/data/split.py` | 连通分组 → 划分 → dataset/视图/quality | 08 §9.5、12 §6.1 |
| `scripts/data/summarize.py` | 指标（阻断/硬约束/误拒/额外授权/恢复） | 介绍书 §7.5、12 §6.2 |
| `scripts/data/make_fixtures.py` | 17 个 fixture 包（7 合格 + 9 故障 + 1 越界样例） | 仅自测用 |
| `scripts/data/tests/test_quality.py` | 19 项自测 | — |
| `docs/data-quality.md` | 检查清单与口径 | — |
| `docs/test-plan.md` | 测试计划与期望数值 | — |

未产出：`scripts/eval/`（复测辅助）、`data/processed/`、`data/splits/`（等真实数据）。

## 2 真实命令与退出码（2026-12-01 实际执行）

| 命令 | 退出码 | 结果 |
|---|---|---|
| `python scripts/data/tests/test_quality.py -v` | 0 | 18 tests OK |
| `python scripts/data/make_fixtures.py --out tmp/fixtures` | 0 | 17 个包 |
| `python scripts/data/validate.py --run <合格包>` | 0 | passed，0 error |
| `python scripts/data/validate.py --run <故障包>` | 2 | failed，指定错误码 |
| `python scripts/data/split.py --raw … --force` | 0 | train2 / val1 / test2 / dev1 |
| `python scripts/data/split.py`（不加 --force，目录已存在） | 4 | `DATASET_EXISTS` |
| `python scripts/data/validate.py --dataset …` | 0 | 全项 passed，B 校验 passed，3 项 not_checked |
| `python scripts/data/validate.py --gate …` | 0 | 8 passed + 1 not_checked（仅 recovery） |
| `python scripts/data/summarize.py --dataset …` | 0 | 指标已输出 |

环境：Windows + Python 3.12.14（harness 自带运行时），无第三方依赖。

## 3 数据清单（fixture）

| run_id | label | family | comparison | split | 备注 |
|---|---|---|---|---|---|
| `run-n1` | normal | fam-a | — | train | 3 动作，全部 learning_eligible |
| `run-n2` | normal | fam-a | — | train | 换 seed，同族 |
| `run-c1` | normal | fam-b | `cmp-1` | test | 无 Guard 前置对照 |
| `run-v1` | violation | fam-b | `cmp-1` | test | 含 1 条越界证据（warning） |
| `run-b1` | boundary | fam-c | — | validation | rename 双路径 |
| `run-r1` | recovery | fam-d | — | development | initial/damaged/final 三份事实 |

载荷 hash 以每个包内的 `checksums.sha256` 为准；dataset 侧记录在
`dataset.json.run_refs[].sha256`（等于该 run `checksums.sha256` 字节的 sha256）。
fixture 每次重建 hash 会变，故不在本文粘贴固定值。

## 4 已检查 / 未检查

**已检查（有证据）**

- 17 个包的字段、枚举、时钟、checksum、specs 引用、真值依据、文件三阶段事实
- 连通分组（family / comparison / 输入派生）、train 只含 normal、test 不得进学习视图
- 派生记录保留 `source_event_refs`、`normalization_status`、`learning_eligible`
- 九项准入表可运行，未接入项正确降级为 `not_checked`

**未检查（如实标 not_checked，不冒充）**

| 项 | 缺什么 | 负责 |
|---|---|---|
| 结构与版本 | ~~B 的 `Dataset.validate`~~ 已接入并通过；仍缺 3.1 官方 fixture | B |
| 授权真值 | 正式 BusinessSpec/目录/约束（当前是 fixture 自造、标 approved 的模拟版） | B + 组长 |
| 恢复指标 | `recovery_report.json`（RTO/RPO/损失） | C |
| 真实数据 | 任何真实 run 包 | A/C/D/E |
| 性能 | 未测量，不做任何数字结论 | 组长 |

## 5 失败与排除

当前 fixture 批次 `excluded=0`。排除机制已实现并有测试覆盖：
质检出现 error 的 run 会进 `quality_report.run_admission`（`eligible=false` + 原因码），
不静默丢弃，也不进入任何 split。

## 5.1 D 首批 normal 包（2026-12-01）

`04_D_正常数据/data/raw/normal/` 四个包，F 侧结论：

| 项 | 结果 |
|---|---|
| 单包质检 | 4/4 passed，0 error；58 条 `EVIDENCE_NOT_REAL`（`evidence_kind=fixture`） |
| 划分 | train 2（family-normal-lifecycle）/ validation 1（holdout）/ test 1（input-switch） |
| B `Dataset.validate` | **passed** |
| 九项准入 | 7 passed；`authorization_truth` not_checked（BusinessSpec `approval.status=pending`）、`recovery` not_checked（无 recovery run） |
| 指标 | 动作 29；误拒 0/29；阻断率/硬约束/额外授权 = N/A（无 deny 真值动作） |

阻塞与归属：

- 这批是 **D 的 fixture 生成结果**（`launcher: D-prepare-power (fixture builder)`），
  不是 Linux 真实采集，不能当阶段 2 准入证据，只能做管道联调。
- 阻断率与恢复指标要等 **E 的 violation/recovery 包**才有分母。
- `authorization_truth` 要等 **组长批准 BusinessSpec** 才能从 not_checked 转 passed。

进展（2026-12-01 晚）：

- C 已在 `ScenarioRunner` 补齐 `basis/` 与 `inputs/` 复制并登记 `input_refs`
  （`fe4ee46`）；F 侧新增的 `BASIS_SOURCE_MISSING` / `INPUT_REFS_EMPTY` 检查
  在 run 级即可发现同类问题，不必等 B 的 dataset 校验。
- E 补了 `scripts/attack/` 的 VM 收包脚本（`ce4ea8c`），但尚未产出 run 包。
- 因此仍只有 4 个 normal 包；划分、B 校验保持 passed，指标仍为 N/A。
  下一步只要 E 交出 violation/recovery 包，F 直接复用同一条流水线出分母。

## 5.2 首包准入反馈（给 A/C/D/E/组长）

按 B 的要求逐项核对，结论如下（`04_D_正常数据/data/raw/normal/` 4 个包）：

| 检查项 | 结果 | 说明 |
|---|---|---|
| 模型与必填字段 | ✅ 4/4 | 字段、枚举、`ts`、`clock_id` 齐全 |
| 引用与 hash | ✅ | specs/basis/inputs 都在包内，checksum 递归覆盖 |
| 依据文件 | ✅ | `basis/collector-duty.md` 随包，`basis_refs[].source` 指向它 |
| 输入登记 | ✅ | `input_refs` 只含电力输入（`device.json` 已移除） |
| 事件↔操作↔结果关联 | ✅ | 声明的 6/7/7/9 个 operation 全部有事件和 outcome 覆盖 |
| 未关联事件 | ⚠️ 允许 | 每包约一半事件 `operation_id=null`（纯观测），与 `uncorrelated_count` 一致，未编造 |
| 初始/最终文件事实 | ✅ | `initial_files` / `final_files` 都有，`stage` 正确 |
| 采集丢失 | ✅ | `lost_count=0`，`uncorrelated_count` 与实际 null 数一致 |
| **Guard 裁决** | ❌ 缺 | `decisions.jsonl` 全是空文件 → 无法统计"实际阻断"与"硬约束违反" |
| **真实主机证据** | ❌ 缺 | `evidence_kind=fixture`（`launcher: D-prepare-power (fixture builder)`） |
| **场景覆盖** | ❌ 缺 | 只有 normal；违规、边界、恢复三类都没有 |
| BusinessSpec 审批 | ❌ 待批 | `approval.status=pending` → `authorization_truth` 记 not_checked |

按角色补齐：

- **A/C**：需要一次带 Guard 的运行（`decisions.jsonl` 非空），否则阻断类指标永远是 N/A。
  C 的 `ScenarioRunner` 目前 `enforcing` 直接报 `PRECONDITION_FAILED`，得等 A 的 Guard 接上。
- **E**：violation / boundary / recovery 包各至少一个；恢复要带 `damage_files.json`。
- **组长**：批准 BusinessSpec（`approval.status` 改 `approved`，填 reviewer/reviewed_at）。
- **D**：normal 包本身合格；如需补，只要 `evidence_kind=real` 的那次真实采集。

## 5.3 首批封包记录（g1-first-batch，2026-12-01）

| 项 | 值 |
|---|---|
| 包路径 | `data/processed/g1-first-batch/`（生成物，已 gitignore） |
| 来源 | `04_D_正常数据/data/raw/normal/` 的 4 个 normal 包 |
| 划分 | train 2（family-normal-lifecycle）/ validation 1（holdout）/ test 1（input-switch） |
| 内容 | `dataset.json`、`splits.json`、`quality_report.json`、两个视图、`runs/`、`normalized/`、`specs/`、`basis/`、`inputs/`、`checksums.sha256`（89 个文件，0.69 MB） |
| F 自检 | `validate.py --dataset` 全项 passed；`--gate` 7 passed + 2 not_checked |
| B 校验 | `Dataset.validate` = **passed** |
| 指标 | `artifacts/g1-first-batch-metrics.{json,md}`（同内容已写在下表） |

三类指标分别报告（规范 §7.2 / B 的反馈要求）：

| 类别 | 结果 | 说明 |
|---|---|---|
| 正常业务是否受影响 | **measured：误拒 0/29** | 29 个动作全部 `allow` 真值，无拒绝 |
| 职责外操作是否被实际阻断 | **N/A（0/0）** | 本批无 `deny` 真值动作；`decisions.jsonl` 全空，没有 Guard 裁决 |
| 未测 / 不支持场景 | **未覆盖：violation、boundary、recovery** | 对应指标记 N/A 或 not_checked；无 `unsupported` 动作 |
| 恢复耗时与合法损失 | **not_checked** | 无 recovery run，也没有 `recovery_report.json` |

复现命令：

```powershell
python scripts/data/split.py --raw 04_D_正常数据/data/raw --out data/processed/g1-first-batch `
    --dataset-id g1-first-batch --version 1 `
    --test-family family-normal-input-switch --validation-family family-normal-holdout --force
python scripts/data/validate.py --gate data/processed/g1-first-batch
python scripts/data/summarize.py --dataset data/processed/g1-first-batch `
    --out artifacts/g1-first-batch-metrics.json --markdown artifacts/g1-first-batch-metrics.md
```

注意：指标文件不放进 dataset 目录，否则会破坏 `checksums.sha256` 的覆盖范围。

## 6 下一角色需要提供什么

- **B**：3.1 官方 fixture（有效/无效各一组）、`Dataset.validate`、正式 specs 与 hash。
  F 拿到后替换自造 fixture，并把 `schema_validation` 从 `not_checked` 改为实测结论。
- **C**：`recovery_report.json` 字段与一份样例；真实 run 包（含 `damage_files.json`）。
- **A/D/E**：小批真实 run（normal 生命周期、无保护/保护配对、一次损坏恢复）。
- **组长**：首版只保留单 collector，是否要 F 把 fixture 收敛到
  `config/device.json`、`telemetry/readings.jsonl`、`logs/collector.log` 这套布局。

## 7 已知限制

- 不 resolve Linux 路径，不判断软/硬链接与对象身份（由 A/C 证据决定）。
- 不校验 B 的 schema 结构；遇到契约外字段报 `FIELD_MISSING`/`TYPE_INVALID`，不猜。
- 越界访问记 warning 并保留（12 §6.6），不因越界判坏数据。
- fixture 通过不等于真实内核或恢复通过。
