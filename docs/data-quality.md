# 数据质检、规范化与划分（任务 F）

<<<<<<< Updated upstream
契约基线：[08_接口与数据契约](../GateGuard_Agent提示词/08_接口与数据契约.md)（文档 3.2，数据 schema **3.1**）；
业务依据见 11，数据交接见 12。
状态：`scripts/data` 已按 **3.1** 实现（提交 `de4dfb5`），在自造 fixture 上 18 项自测通过；
真实 run 包、B 的 `Dataset.validate`、C 的 `recovery_report.json` 仍未接入，
报告里如实标 `not_checked`，不冒充通过。

> 2026-11-30 的[衔接说明](数据契约衔接说明.md)称"代码仍按 3.0 编写"，那是合并前的旧状态；
> 现状与本页不符之处以本页和 `scripts/data/_common.py` 的 `SCHEMA_VERSION="3.1"` 为准。
> 首版范围见[首版清单](首版范围与后续扩展.md)。
=======
当前 F 工具常量和部分流程已采用 schema 3.1（工具版本 0.2.0），不是仍在运行 3.0。2026-12-01 B 已发布首批共同模型和正式校验，但 F 代码尚未显式调用，当前仍有字段差异；本轮没有修改或重跑 F 的程序。

接入步骤见[数据契约衔接说明](数据契约衔接说明.md)，字段与限制见 [B 数据契约](data-contract.md)；本页其余内容仍描述 F 自有工具行为，不是全部 3.1 准入已经完成的承诺。
状态：**初版，只在自造 fixture 上验证过**；真实 run 包与 B 的 schema 实现尚未接入。
>>>>>>> Stashed changes

## 1 范围与所有权

| 项 | 内容 |
|---|---|
| F 写 | `scripts/data/{validate,normalize,split,summarize}.py`、`data/processed/`、`data/splits/`、`docs/` 四份文档 |
| F 不写 | `src/gateguard/**`、`bpf/`、`examples/**`、`data/raw/**`、其它角色文档 |
| 输入 | `data/raw/<label>/<run_id>/` 只读；封包后不原地修改，修订用新 run 并记原因 |
| 输出 | dataset / splits / quality_report / 两个视图 / normalized / specs / checksums |
| 不做 | 不选算法、不改真值、不替组长下结论；数据不合格退回 D/E 补采 |

## 2 四件工具

| 工具 | 作用 | 契约位置 |
|---|---|---|
| `validate.py` | run 包 / dataset 包质检 + `--gate` 九项小批数据准入 | 08 §3/§9、12 §7 |
| `normalize.py` | 生成 `normalized/<run_id>/events.jsonl`（NormalizedEvent） | 08 §9.4、12 §6 |
| `split.py` | 连通分组 → 划分 → dataset/视图/quality/checksums | 08 §9.5、12 §6.1 |
| `summarize.py` | 指标（阻断、硬约束、误拒、额外授权、恢复损失） | 介绍书 §7.5、12 §6.2 |

结果一律三态：`passed` / `failed` / `not_checked`；无法判定就写 `not_checked` 并给原因和负责角色。

## 3 run 包检查要点（3.1）

- **载荷与校验和**：七个载荷 + `specs/`（恢复另有 `damage_files.json`）；`checksums.sha256`
  必须递归覆盖全部载荷且不含自身，路径不得绝对或含 `..`。
- **引用**：`spec_refs` 五个键齐备（`evaluation_inventory` 可 null），每条引用
  `{id, version, path, sha256}` 都要能在包内解析且 hash 一致。
- **事件**：字段/枚举/`ts`/`monotonic_ns`/`clock_id`；`rename` 必须有 `target_path`，
  单路径动作 `target_*` 必须为 null；`success` 不能带非零 errno。
  路径落在 `live/{config,telemetry,reports,logs}` 之外时只记 **warning**
  （`PATH_OUTSIDE_SCOPE`）：职责外访问本身可能是测试证据，不能当坏数据删掉；
  派生记录标 `unresolved` + `SCOPE_OUTSIDE`，不进入学习准入（12 §6.6）。
- **操作真值**：`operations[].expected_permission ∈ {allow,deny,unspecified}`；
  allow/deny 必须有 `basis_ref` 且 `authorization_id` 能在 BusinessSpec 中找到；
  `unspecified` 不许编造依据。
- **运行元数据**：22 个必需字段；`code_commit` 为 null 时必须有 `source_archive_ref`；
  `collection_summary` 三项为非负整数或 null；`spec_refs` 与 manifest 完全一致。
- **文件真相**：`stage ∈ {initial,final,damaged}`；条目含 `resource_id`、`relative_path`、
  `exists`、`content_sha256`、`business_sequence`；恢复场景必须证明
  **damaged ≠ initial**（否则 `RECOVERY_NO_CHANGE`）。

## 4 规范化规则（normalize.py）

1. 主体：按 `SubjectCatalog` 由受信 `service_id` 映射到 `subject_id`；映射不到标 `unresolved`。
2. 资源：按 `ResourceCatalog` 的 `logical_root` + `root_relative_path` + `match/max_depth`
   匹配；命中最具体的一条，多条同深度且 id 不同判 `conflict`。
3. 一条原始事件一条派生记录；**不按 PID/时间强行造 `operation_id`**，多 hook 不聚合。
4. 每条记录带 `source_event_refs`（run/event/行号/events 文件 hash）与 `transform_version`。
5. 双路径动作保留 `target_*`；`rename` 缺一端标 `unresolved`。
6. `learning_eligible` 只在 **train + normal + usable + success** 时为 true，并写
   `exclusion_reasons`；失败与 unknown 保留但不准入。
7. 不 resolve Linux 路径、不消除 `..`、不改写原始 `path`。

## 5 分组与划分（split.py）

- 分组单位是**连通分量**：同 `family_id`、同 `comparison_id`、（metadata 中）同 `input_refs[].id`
  的 run 连成一组，整组进同一个 split。
- `train` 只收通过质检的 normal；违规/边界/恢复必须用
  `--test-family/--validation-family/--development-family`（或 `--test-run/--development-run`）显式指定。
- 只指定配对中的一半（如只把 enforcing run 放 test）会报 `GROUP_SPLIT_CONFLICT` 并拒绝生成。
- 同一 dataset 的 `spec_refs` 基线必须一致，否则 `SPEC_BASELINE_MIXED`。
- 校验失败**不落盘**，避免半成品 dataset 被误用。

## 6 两个视图（08 §9.5）

| 视图 | 内容 | 约束 |
|---|---|---|
| `learning-view.json` | `train_runs`、`validation_runs`、`normalized_refs`、三个规格引用 | 不得包含任何 test run（`LEARNING_VIEW_LEAK`） |
| `evaluation-view.json` | `inventory_ref`、`business_spec_ref`、`test_runs`、`development_runs` | 不得与 train 重叠 |

学习端必须拒绝 `view_kind` 不匹配的视图；评测预期不进入学习字段。

## 7 小批数据准入九项（12 §7）

对应 3.2 的四阶段：本清单是**阶段 2（采集与限权）**的放行条件；旧 G0—G4 名称只作历史对应。

`validate.py --gate` 把九项做成一张表，任何 error 都不准入：

| 检查 | 通过条件 |
|---|---|
| 结构与版本 | 必需文件/模型/枚举/引用符合 08 |
| 完整性 | checksums 覆盖全部载荷，所有引用可解析且 hash 一致 |
| 主体与资源 | 有 target/cgroup 与资源映射，作用域明确 |
| 操作语义 | open/allow/success 分开，双路径动作齐全 |
| 授权真值 | 预期先定且有 BusinessSpec 依据，未知单列 |
| 学习准入 | 只含 normal + 可信成功，低频记录保留 |
| 切分 | family/comparison/派生关系不跨 split |
| 真实性 | `evidence_kind` 不混报 |
| 恢复 | 确认损坏、恢复报告、合法损失依据齐全 |

未接入项只降级它影响的那一项：`SCHEMA_VALIDATOR_NOT_WIRED` → 结构与版本；
`BUSINESS_SPEC_NOT_APPROVED` → 授权真值；`RECOVERY_REPORT_ABSENT` → 恢复。

## 8 指标口径（summarize.py）

- 动作单位 = `manifest.operations[].operation_id`；多 hook 不重复计一次攻击。
- 真值来自 `expected_permission`，与 verdict 独立；`unspecified` 不进阻断率分母。
- **硬约束违反**（deny 却放行）与**可选择范围扩张**（unspecified 被放行）分开报告。
- `precondition_failed` 的 run 的动作不进任何分母。
- 额外授权率只统计数据集实际覆盖到的 deny 授权；未覆盖项不进分母，零分母 N/A。
- 恢复：RTO=接受恢复到业务健康通过；RPO 是时间窗口；合法记录/字节损失单列，
  不合并成"零丢失"；没有 `recovery_report.json` 就 `not_checked`。

## 9 留空项（等别人交付）

| 项 | 负责 | 现状 |
|---|---|---|
| `Dataset.validate`（结构校验） | B | 未发布；`structure_version` 记 `not_checked` |
| BusinessSpec / 五个规格首版与审批 | B 汇总、组长批准 | 只有 fixture 自造版本，未 approved 时授权真值降级 |
| `recovery_report.json` | C | 未生成；恢复指标 `not_checked` |
| 真实 run 包 | D/E（C 入口 + A 采集） | 未采集；当前全是 fixture，不产生实测性能/阻断结论 |

## 10 用法

```powershell
# fixture（不是 B 的正式 fixture，只验证管道）
python scripts/data/make_fixtures.py --out tmp/fixtures

# 单包质检
python scripts/data/validate.py --run data/raw/normal/<run_id>

# 生成 dataset（连通分组 + 规范化 + 两视图）
python scripts/data/split.py --raw data/raw --out data/processed/power-v1 `
    --dataset-id power-v1 --test-family fam-b --validation-family fam-c --development-family fam-d

# 复查 / 小批数据准入 / 指标
python scripts/data/validate.py --dataset data/processed/power-v1
python scripts/data/validate.py --gate data/processed/power-v1
python scripts/data/summarize.py --dataset data/processed/power-v1 --markdown artifacts/metrics.md

# 单独重跑规范化
python scripts/data/normalize.py --run data/raw/normal/<run_id> --split train --out data/processed/power-v1

# 自测
python scripts/data/tests/test_quality.py -v
```

退出码：0 通过；2 数据或参数错误（08 §7）。

## 11 已知限制

- 不验证 Linux 对象身份：软链接/硬链接/别名的真实性由 A/C 的证据决定。
- 不在 Windows 上 resolve Linux 路径，只做字符串切分判断逻辑分区。
- 不校验 B 的 schema 结构，遇到契约外结构报 `FIELD_MISSING`/`TYPE_INVALID` 而非猜测。
- fixture 通过不等于实测通过；报告里不会出现"实测"字样。
