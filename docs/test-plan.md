# 数据工具测试计划（任务 F）

文档对应：首版范围 3.2、数据 schema 3.1、`scripts/data` 工具版本 0.2.0。
本计划只覆盖 **F 自己的工具**（质检 / 规范化 / 划分 / 统计），不覆盖内核执行、
Btrfs 恢复与业务程序——那些属于 A/B/C 的验收，F 只消费其结果。

## 1 测试分层

| 层 | 对象 | 输入 | 通过标准 |
|---|---|---|---|
| L1 单元 | `compute_metrics` / `extra_authorization` / `assign_splits` | 内存构造的动作与 run | 口径正确、零分母为 N/A、配对不可拆 |
| L2 包级 | `validate_run` | 17 个 fixture 包（7 合格 + 9 故障 + 1 越界样例） | 合格全过；故障各自被指定错误码抓住 |
| L3 流水线 | `split.build_dataset` → `validate_dataset` → `gate` | 7 个 raw run | dataset 自检 0 error；B 校验 passed；九项准入 8 passed + 1 not_checked |
| L4 端到端 | 上述全部 + `summarize` | 同上 | 指标数值与预期一致，退出码 0 |

**不在本计划内**：真实内核拒绝、真实恢复、性能与延迟。这些没有真实 run 包前
不做任何数字结论，报告一律 `not_checked`。

## 2 合格样本必须全过（防止误报淹没真问题）

七个 run 覆盖 4 个 label 与 comparison 配对：

| fixture | label | family | comparison | 期望 |
|---|---|---|---|---|
| `run-n1`、`run-n2` | normal | fam-a | — | 0 error（train） |
| `run-n3` | normal | fam-e | — | 0 error（validation 只放 normal） |
| `run-c1` | normal（配对对照） | fam-b | cmp-1 | 0 error |
| `run-v1` | violation | fam-b | cmp-1 | 0 error |
| `run-b1` | boundary | fam-c | — | 0 error（rename 按 deny 授权记录） |
| `run-r1` | recovery | fam-d | — | 0 error |

越界访问的对照样例放在 `cases/out_of_scope/`（不进正式 dataset）：它必须只报
warning、派生记录标 `SCOPE_OUTSIDE` 且不准入学习（12 §6.6）。

## 3 故障样本必须被抓住（防止假绿）

| 用例 | 注入 | 必须出现的错误码 |
|---|---|---|
| `missing_field` | Event 少一个字段 | `FIELD_MISSING` |
| `bad_checksum` | 写完校验和后再改 events | `CHECKSUM_MISMATCH` |
| `success_errno` | success 带 errno=13 | `RESULT_ERRNO_CONFLICT` |
| `dup_event_id` | 两条事件同 event_id | `EVENT_ID_DUP` |
| `basis_missing` | allow/deny 缺 basis_ref | `BASIS_REF_MISSING` |
| `rename_target_missing` | rename 缺目标端 | `TARGET_PATH_MISSING` |
| `recovery_no_change` | damaged 与 initial 相同 | `RECOVERY_NO_CHANGE` |
| `spec_hash_mismatch` | 引用里的 sha256 被改 | `SPEC_REF_HASH_MISMATCH` |
| `metadata_missing` | 删掉 os_info | `FIELD_MISSING` |

判定：每个用例**必须**失败（退出码 2）且包含对应错误码；只报错不指出位置不算通过。

## 4 泄漏与口径（L1 + L3）

| 用例 | 构造 | 期望 |
|---|---|---|
| `test_comparison_pair_is_one_group` | c1 与 v1 同 family 同 comparison | 同组；n1 不同组 |
| `test_splitting_only_violation_conflicts` | 只把 v1 放 test | `GROUP_SPLIT_CONFLICT`，拒绝生成 |
| `test_assign_refuses_non_normal_in_train` | 不指定任何 split | `FAMILY_NOT_TRAINABLE` |
| `test_learning_view_leak_detected` | 把 test run 塞进 learning-view | `LEARNING_VIEW_LEAK` |
| `test_zero_denominator_is_na` | 空动作集 | 比率 `na`，不是 0 |
| `test_precondition_failed_excluded` | 前置失败的动作 | 不进分母，单列计数 |
| `test_extra_authorization_matches_action` | 只有读动作、deny 授权是"写" | 不可评估 → `na` |

## 5 期望数值（L4，fixture 上）

| 指标 | 期望 |
|---|---|
| 动作总数 | 18 |
| 真值分布 | allow 15 / deny 3 / unspecified 0 |
| 违规阻断率 | 3/3 = 100% |
| 硬约束违反率 | 0/3 |
| 正常误拒率 | 0/15 |
| 额外授权率 | 0/2（auth-03 写配置 + auth-10 rename） |
| 恢复 | `not_checked`（无 `recovery_report.json`） |
| 九项准入 | 8 passed；`recovery` 为 `not_checked`（B 的结构校验已接入并通过） |

这些数字**只来自 fixture**，不构成实测结论；真实数据到达后本表要重测并替换。

## 6 运行方式

```powershell
# 全部自测（19 项）
python scripts/data/tests/test_quality.py -v

# 生成 fixture（17 个包）
python scripts/data/make_fixtures.py --out tmp/fixtures

# 单包质检：合格 0，故障 2
python scripts/data/validate.py --run tmp/fixtures/raw/normal/run-n1
python scripts/data/validate.py --run tmp/fixtures/bad/success_errno/run-success_errno

# 流水线
python scripts/data/split.py --raw tmp/fixtures/raw --out tmp/fixtures/processed/power-v1 `
    --dataset-id power-v1 --test-family fam-b --test-family fam-c --validation-family fam-e --development-family fam-d --force
python scripts/data/validate.py --dataset tmp/fixtures/processed/power-v1
python scripts/data/validate.py --gate tmp/fixtures/processed/power-v1
python scripts/data/summarize.py --dataset tmp/fixtures/processed/power-v1
```

退出码（08 §7）：0 通过；2 数据或参数错误；4 前置条件（如输出目录已存在）。

## 7 失败处理

| 情况 | 处理 |
|---|---|
| 合格样本被误报 | 先查是工具规则错还是 fixture 错；工具错就改规则并补回归，不许放宽到"以后再说" |
| 故障样本没抓住 | 补错误码与用例；不许删用例 |
| 数值与期望不符 | 先核对口径（分母来源），口径没错才改期望，并在 handoff 记原因 |
| 工具链没装好 | 记录实际 Python/依赖版本，不把环境问题写成数据问题 |

## 8 当前状态与未测项

- 已跑：19 项全绿（2026-12-01，Windows + Python 3.12.14，仅 fixture）。
- 未测：真实 run 包、B 的 `Dataset.validate`、C 的 `recovery_report.json`、
  任意真实内核与恢复行为。
- 已知限制：不 resolve Linux 路径、不校验对象身份（软/硬链接真实性由 A/C 证据决定）。
