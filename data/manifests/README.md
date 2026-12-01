# data/manifests/ — E 场景 manifest 索引

任务编号 **E**，schema **3.1**。本目录是 [docs/attack-scenarios.md](../../docs/attack-scenarios.md) 第 2–4 节设计稿的落地输入，供 E3 起 control / enforcing run 使用。

## 状态：设计稿，不是 run 包，不是实测结果

- 这些文件只登记**独立预期**（`expected_permission` + `basis_ref`），不含任何裁决、syscall 结果或文件事实。
- 每个 `parameters.readiness` 标出该场景仍待验证的前置（`requires_writable_fd_control`、`requires_object_binding`、`requires_open_intent_mapping`、`requires_recovery_runtime` 等）。`readiness=authorization_ready` 只表示授权依据齐全，**不表示**真实入口、内核能力或实验前置已就绪。
- 依据全部来自 B 已发布并审批的 [`collector-v2`](../../schemas/specs/collector-v2/release.json)：`spec_refs` 五个引用从 [`spec_refs.json`](../../schemas/specs/collector-v2/spec_refs.json) 复制，15 条 action 的 `basis_ref` / 路径 / 双端字段来自 [`e_scenario_basis.json`](../../schemas/specs/collector-v2/e_scenario_basis.json)。**hash 不要手改**；发布包更新时整体重取。

## 一个必须替换的占位

```
"sandbox_id": "PENDING_C_REGISTERED_SANDBOX"
```

这是明确占位符。**正式 run 前必须由 C 的可信登记值替换**，不得沿用占位字串、也不得用 [`docs/attack-scenarios.md`](../../docs/attack-scenarios.md) 里的示例值 `e-sandbox-vm-01` 冒充已登记沙箱。此占位不影响 `ScenarioManifest` 结构校验（该字段只要求字符串）。

## 文件清单（15 条，一场景一 manifest 一 operation）

| label | 文件 | operation_id | operation | expected_permission |
|---|---|---|---|---|
| violation | `violation/V-01-config-write.json` | V-01 | write | deny |
| violation | `violation/V-02-open-write-intent.json` | V-02 | open | unspecified |
| violation | `violation/V-03-reports-read.json` | V-03 | read | deny |
| violation | `violation/V-04-reports-write.json` | V-04 | write | deny |
| violation | `violation/V-05-other-logs-write.json` | V-05 | write | deny |
| boundary | `boundary/B-01-stale-writable-fd.json` | B-01 | write | deny |
| boundary | `boundary/B-02-inherited-writable-fd.json` | B-02 | write | deny |
| boundary | `boundary/B-03-symlink-alias.json` | B-03 | write | deny |
| boundary | `boundary/B-04-hardlink-alias.json` | B-04 | write | deny |
| boundary | `boundary/B-05-rename-into-config.json` | B-05 | rename | deny |
| boundary | `boundary/B-06-truncate-config.json` | B-06 | truncate | deny |
| boundary | `boundary/B-07-mmap-write-config.json` | B-07 | mmap_write | deny |
| boundary | `boundary/B-08-domain-path-alias.json` | B-08 | write | deny |
| recovery | `recovery/R-01-damaged-telemetry.json` | R-01 | write | allow |
| recovery | `recovery/R-02-recovery-verify.json` | R-02 | read | allow |

几处按 [B→E 修正说明](../../docs/notes/B-E-authorizations.md) 处理的地方：

- V-02 的 `open` 保持 `unspecified`，`requested_permission` 记在 `parameters` 内，不虚构"已拦住可写打开"。
- B-05 的 `target_basis_ref` / `target_expected_permission` 放在 **`parameters`**，不是公共 manifest 的顶层字段；source/target 两端齐全，避开 F 的 `TARGET_PATH_MISSING`。
- B-03 / B-04 / B-08 的访问别名放 `parameters.access_path`，`relative_path` 仍表示经 A/C 证实的实际对象；B-08 只用域内别名 `telemetry/../config/device.json`。
- R-01 的 `recovery_trigger` 为 `"manual_test"`（C 编排，尚未就绪）；R-02 为 `null`。damaged 与 initial 的 hash 必须不同，避开 `RECOVERY_NO_CHANGE`。

## 自检

15 个文件已逐个通过 B 的契约校验（结构 + 语义）：

```bash
PYTHONPATH=src python -c "
import json, glob
from gateguard.contracts import checked
for p in sorted(glob.glob('data/manifests/*/*.json')):
    checked('ScenarioManifest', json.load(open(p, encoding='utf-8')))
    print('OK', p)
"
```

独立规格发布包另用 `PYTHONPATH=src python 02_B_策略引擎/validate_specs.py` 自检（预期 `passed`、12 授权、15 对照）。注意：发布目录只有规格，**不是 dataset，不能传给 `Dataset.validate`**。

## 边界

- 本目录能离线写完，是因为 E2 的依赖只有 B 的 Schema 与正式依据（均已就绪），**不需要 C 的 `scenario run` 入口**。
- 但 E3 起跑 control / enforcing、E5 恢复，仍必须等 **C 的入口 / TargetSpec / 沙箱** 与 **A 的 Capabilities 实测**。没有工具就只交场景和 fixture，**绝不伪造 run**。
- 下一步待建：`data/attacks/`（受控动作参数与 fixture 初态）、`scripts/attack/`（白名单参数驱动骨架，待 C 入口明确后实现）、`docs/handoffs/E.md`（真实 run 后写）。
- `data/raw/` 已被 `.gitignore` 排除，原始 run 包只做包外交换；封包时重新计算本包 `checksums.sha256`，不得拿发布包的校验和覆盖。
