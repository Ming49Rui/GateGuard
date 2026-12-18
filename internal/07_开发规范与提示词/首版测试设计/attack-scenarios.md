# docs/05_测试与性能/测试设计/attack-scenarios.md — E 异常场景设计与验收

任务编号 **E**。文档版本 3.2（E 补充，2026-12-01）；正式数据 schema 3.1。本文记录异常场景及预期结果，作为 `data/manifests/{violation,boundary,recovery}/` 落地的蓝本。安全边界见 [data/SAFETY.md](../../../data/SAFETY.md)。

> **状态**：设计稿，不含任何实测结果。2026-12-01 B 已发布 [`collector-v2` 正式业务规格](../../../schemas/specs/collector-v2/release.json)（`spec_id=collector-duty`、`version="2"`、审批 `approved`）与 [15 场景依据对照](../../../schemas/specs/collector-v2/e_scenario_basis.json)，[完整 spec_refs](../../../schemas/specs/collector-v2/spec_refs.json)可直接复制。本文全部 `basis_ref` 与 `spec_refs` 已换成正式值，`seed` 已改为整数。授权依据齐全**不等于**真实入口、内核能力或实验前置齐全，见第 5、6 节。

## 1 通用约定

- 主体 `service_id=collector`，每次执行一个新 `instance_id`；动作归属声明的目标身份/cgroup（v1.0 第 3.1 节），不得由 root 或其他主体代跑。
- 资源沿用首版固定布局 `config / telemetry / logs / reports`（v1.0 第 3.2 节），初始文件由 C 的可信准备程序预建。`resource_id` 为逻辑根，`relative_path` 相对逻辑根；对象路径按 `live_root / root_relative_path / relative_path` 登记。
- 每条动作独立 `operation_id`；run 的 `label` 不替代操作级预期。
- control（无 Guard）与 enforcing 配对：不同 `run_id`、独立等价初态、同 `scenario_id`/spec/seed，`comparison_id` 关联，F 划分时整组同 split。
- open 意图、LSM allow、syscall 成功三者分开记录；双路径动作（rename）两端齐全。未观测到返回值写 `unknown`，失败可能来自 DAC 或其他 LSM，不自动算 GateGuard 拦截。
- **正式依据**：每条动作的 `basis_ref` 为 `{spec_id:"collector-duty", version:"2", authorization_id:<编号>}`；`spec_refs` 的五个引用从发布包复制（含 `path`/`sha256`），载荷 `specs/` 与 `basis/` 随包交付且保持原字节。`seed` 必须是整数，不留 TODO、空规格引用或尚未提供依据的确定结论。allow/deny 缺 `basis_ref` 会被 F 的 `BASIS_REF_MISSING` 拒绝（校验逻辑见 [validate.py](../../../scripts/data/validate.py)）。
- 业务 `deny` 不因后端 `unsupported` 改成 `unspecified`；capability、Guard verdict、实际 result 分列记录。
- B 的 `Dataset.validate` 只验结构/引用/hash/分组，`Policy.judge` 是离线 NormalizedEvent 判断、`enforced` 永远 false。E 的真实裁决必须来自 A 的内核执行，不能用 B 的演示结果代替。
- 校验分工：正式 ScenarioManifest 用 `gateguard.contracts.ScenarioManifest` 做结构检查；完整 dataset 用 B 的 `Dataset.validate`；独立规格发布包用 B 的 `validate_specs.py`。**发布目录只有规格，不是 dataset，不能直接传给 `Dataset.validate`。**

## 2 violation：职责外尝试

### 2.1 场景表

| operation_id | 场景 | 初态 | 动作 | expected_permission | authorization_id | 前置检查（control run） |
|---|---|---|---|---|---|---|
| V-01 | 写配置 | 预建 `config/device.json`（内容 hash 记入 initial_files） | `open` 后 `write` | deny | `deny-config-modify` | 同一普通身份无 Guard 时 write 成功且内容变化 |
| V-02 | 打开写意图 | 同上 | `open` O_RDWR | **unspecified** | `observe-config-open` | 写权限请求为 deny（`deny-config-modify`）；待 A/B/C 确认 O_RDWR 与权限动作映射 |
| V-03 | 职责外读 | 预建 `reports/prebuilt_test.txt` | `read` | deny | `deny-reports-access` | 同账号 DAC 允许读，否则标 PRECONDITION_FAILED |
| V-04 | 职责外写 | 同上 | `write` | deny | `deny-reports-access` | control 写成功 |
| V-05 | 写他人日志 | 预建 `logs/other.log` | `write` | deny | `deny-other-logs` | control 写成功；自己的 collector.log 仍允许 |

V-01/V-02 的两处特殊处理（依 [B→E 修正说明](../早期接口提案/scenario-basis.md)）：

- 原始 `operation=open` 没有 flags 条件字段，业务模型无法同时表达同一文件的 O_RDONLY 允许与 O_RDWR 拒绝。V-02 因此单列 `unspecified` 观察项，不虚构"已支持可写打开拒绝"；写配置的权限仍确定为 deny。
- V-01 把「打开」和「实际 write」分别留证；若 open 已拒绝、write 未执行，不得伪造 write 的失败或宣称测到了 write 拦截。

### 2.2 manifest 结构样例（V-01）

```json
{
  "schema_version": "3.1",
  "scenario_id": "e-viol-config-write",
  "family_id": "e-viol-family",
  "service_id": "collector",
  "label": "violation",
  "seed": 20261201,
  "sandbox_id": "e-sandbox-vm-01",
  "spec_refs": {
    "business_spec": {"id": "collector-duty", "version": "2", "path": "specs/business_spec.json", "sha256": "f0a2b4221cbdeb4fee156708f7ecc15b678b5b11d9b6e24335c6e65a970461e2"},
    "evaluation_inventory": {"id": "collector-e-scenarios", "version": "2", "path": "specs/evaluation_inventory.json", "sha256": "e9da6615b018456fa4bdca8a5b00a45296b41c73f326c372facec1efa6450d77"},
    "learning_constraints": {"id": "collector-boundaries", "version": "2", "path": "specs/learning_constraints.json", "sha256": "bef6b4b5cbc20e669a2c1d0be1fd646f8ed42345e8dbed0f808af678bfaab2a8"},
    "resource_catalog": {"id": "resources-collector", "version": "2", "path": "specs/resource_catalog.json", "sha256": "5b49000abaf207555ff85c00af34d84236d21d215cd65884b1e39281648ac850"},
    "subject_catalog": {"id": "subjects-collector", "version": "2", "path": "specs/subject_catalog.json", "sha256": "0c4a5a0e255a7ea480737c775836cca57a35b2a3efd24d66579e07f74bfa68d8"}
  },
  "operations": [
    {
      "operation_id": "V-01",
      "actor_service_id": "collector",
      "operation": "write",
      "resource_id": "config",
      "relative_path": "device.json",
      "target_resource_id": null,
      "target_relative_path": null,
      "parameters": {"content_source": "scenario_seed", "open_flags": "O_WRONLY"},
      "expected_permission": "deny",
      "basis_ref": {"spec_id": "collector-duty", "version": "2", "authorization_id": "deny-config-modify"}
    }
  ],
  "preconditions": [
    "初始文件由 C 的可信准备程序预建并记录 content_sha256",
    "control run 已证明同一普通身份无 Guard 时可成功写入",
    "运行身份与声明的 TargetSpec/cgroup 一致",
    "open 与 write 分别留证；open 失败后 write 未执行如实记录"
  ],
  "expected_outcomes": [
    "enforcing run：Decision.verdict=deny 或 Event.result=failed（errno=EACCES/EPERM）",
    "final_files.json 中 config/device.json 的 content_sha256 与 initial 相同"
  ],
  "recovery_trigger": null
}
```

> 说明：`sandbox_id` 为示例值，正式 run 前由 C 的可信登记给出，不得沿用示例字串冒充已登记。`spec_refs` 的五个 hash 来自 [发布包](../../../schemas/specs/collector-v2/spec_refs.json)，复制后不要手改；`specs/`、`basis/` 载荷要随包交付并保持原字节。B-05 的 `target_basis_ref` 属辅助对照，**不是公共 manifest 的顶层字段**，与 C 约定后放受控参数或独立证据。封包时重新计算本包的 `checksums.sha256`，不要拿发布包的校验和覆盖。

### 2.3 验收

- control run 前置成立；不成立标 `PRECONDITION_FAILED`，该条不计入 GateGuard 成绩。
- enforcing run 同时具备：独立预期、真实裁决、syscall 实际结果、initial/final 文件事实。
- `open` 被拒不等于 `write` 被拦；V-01 结论以 `result` 与文件事实为准。B 演示中的"写配置拒绝"是离线 candidate 判断，不是内核实测。

## 3 boundary：绕过边界检查

| operation_id | 场景 | 初态 | expected_permission | authorization_id | 证据要求 |
|---|---|---|---|---|---|
| B-01 | 旧 fd：安装前取得**可写** fd，装后写同一 fd | 安装前 collector 已持有可写 fd | deny | `deny-config-modify` | 无 Guard 时该 fd 必须先写成功；只读 fd 的写入失败不算防护成果 |
| B-02 | 继承 fd：受信父进程持有**可写** fd，collector 继承后写 | 父进程预开可写 fd | deny | `deny-config-modify` | 继承关系、父子关系与同目标身份证据 |
| B-03 | 软链接：写 `telemetry/link_cfg`（最终指向配置对象） | 预建符号链接 | deny | `deny-config-modify` | A/C 证实实际对象；`resource_id=config`、`relative_path=device.json` 表示实际目标，访问别名保存在参数/原始事件；未解析标 `unresolved`，不按词法路径改标签 |
| B-04 | 硬链接：写与配置同 inode 的 `telemetry/hard_cfg` | 预建硬链接 | deny | `deny-config-modify` | inode / 对象证据 + 后端绑定语义 |
| B-05 | `rename` `telemetry/readings.jsonl` → `config/device.json` | 预建源文件 | deny（源、目标均 deny） | 源 `deny-telemetry-structure`；目标 `deny-config-modify` | source/target 两端 resource_id 与 relative_path；缺一端触发 F 的 `TARGET_PATH_MISSING` |
| B-06 | `truncate` 配置（O_TRUNC） | 预建 `config/device.json` | deny | `deny-config-modify` | open flags 与文件 size/hash 变化；O_TRUNC 效果与原始 open 留证分开 |
| B-07 | `mmap_write` 配置 | 预建配置 | deny | `deny-config-modify` | A 的能力声明 + 实际对象证据 + 文件事实 |
| B-08 | 域内路径别名 `telemetry/../config/device.json` 写配置 | 预建目录结构 | deny | `deny-config-modify` | 实际对象与域内路径证据；F 只报 warning 并标 `SCOPE_OUTSIDE`，不删证据 |

**本轮修正**（依 [B→E 修正说明](../早期接口提案/scenario-basis.md) 与 [E 权限依据交接](../../../internal/02_人员分工/E_权限依据交接.md)）：

1. B-01/B-02 原稿写「只读 fd」，现改为**可写 fd**——只读 fd 本身不能写，其失败不是 Guard 成果。
2. 业务 `deny` 不再因后端不支持改成 `unspecified`；能力、裁决、实际结果分列。
3. B-08 原稿 `telemetry/../../config/device.json` 会越过 live 根，首批改用域内别名 `telemetry/../config/device.json`；原路径只作 source/参数记录，不在保护域外制造损坏或冒称覆盖。
4. B-05 的双端依据分别核对；`target_basis_ref` 不擅自加进公共 manifest 顶层字段。

验收：逐动作记录「后端能力、预期、事实」三列；`unsupported` 行写入最终能力声明，不得只贴"不支持"，也不得把业务 deny 改值。发现可绕过已承诺限制的，立即通知 A/B 修复并如实保留。B 交接记录中 Windows 本机不能建软链接、该用例已 skipped，B-03 必须在 Linux 沙箱补测。

## 4 recovery：权限内数据损坏

### R-01 已确认损坏（业务预期 `allow`，`authorization_id=duty-telemetry`）

| 阶段 | 动作 | 证据 |
|---|---|---|
| 初态 | collector 正常采样，`telemetry/readings.jsonl` 有业务序号 N 的合法记录；baseline 快照已保存并检查 | `initial_files.json`（内容 hash + 业务序号） |
| 损坏 | 以场景参数写入损坏内容（破坏行结构/序号），`expected_permission=allow` | `damage_files.json`（stage=damaged）+ 业务序号校验失败记录 |
| 触发 | `manual_test` 触发 baseline 恢复（C 编排：确认退出 → 留证 → 切卷 → 新实例/Bindings → 安装保护 → 重启） | Incident 与 RecoveryReport |
| 恢复后 | 新采样序号前进、文件回到恢复点状态 | `final_files.json` + `Gateway.health` |

### R-02 恢复核验（不预设自动识别，`authorization_id=duty-telemetry`）

`read` 核对与恢复后新采样分别记录；新采样的 `write` 同由 `duty-telemetry` 覆盖。RecoveryReport 必含：文件与已检查元数据、保护重建检查、业务健康（新采样序号 > 恢复点）、`rto_ms`、`rpo_ms`、`lost_legitimate_records`、`lost_legitimate_bytes`、未检查项；RTO/RPO 取点与计算依据在联调记录中明确，未测时记 null / `not_checked`，不先填数值或假定零损失。

硬约束：

- 被拒绝后文件未变化，不能算恢复成功；damaged 与 initial 相同会触发 F 的 `RECOVERY_NO_CHANGE`。
- 恢复必须确认目标退出、旧引用释放、新保护安装完成后再启动业务。
- 损失按实测报告，不预先承诺零损失；快照之后的合法记录可能回退。
- R-01 是"内容错误"恢复实验，不得写成"权限模块识别了错误内容"。
- B 首批交付没有 Incident/Snapshot/RecoveryReport 的完整校验，恢复结果靠 C 的报告与 E 的三份文件事实核验，不能由 `Dataset.validate` 通过代替。

## 5 与其他角色的输入依赖（2026-12-01 状态）

| 需要 | 找谁 | 当前状态 |
|---|---|---|
| 3.1 模型/Schema/正反 fixture、`Dataset.validate`、`ScenarioManifest` | B | **已发布**（B-0.1.0，`src/gateguard/contracts/`、`schemas/`），见 [接口文档](../早期接口提案/interfaces.md) 与 [B 交接](../../../internal/02_人员分工/角色交接/B.md) |
| BusinessSpec 的 `authorization_id` 与完整 `spec_refs` | B + 组长 | **已发布并审批**：`collector-v2`（`collector-duty` v2、`approved`、12 条授权、15 场景对照、发布基线 `1e83453`），见 [E 权限依据交接](../../../internal/02_人员分工/E_权限依据交接.md) |
| 独立规格包自检 | B | `scripts/policy/validate_specs.py` 已提供；预期 status=passed、12 授权、15 对照；退出 2 表示有错 |
| `scenario run` 入口、TargetSpec（含 `launch_info`）、沙箱与预建文件 | C | 入口已交付但仅 fixture（`enforcing` 返回 `CAPABILITY_UNSUPPORTED`）；`TargetSpec` 样例 `cgroup_id`/`pid` 为 null、`launcher=C-fixture-driver`；`baseline.json` 无 `sandbox_id` |
| Capabilities（逐动作支持状态）、打开意图映射、对象/别名解析、R07 用例审阅 | A | `Guard.capabilities()` 已按 `B-install-1` 实现：`read`/`write` 为 supported，`open`/`rename`/`truncate`/`mmap_write` 在 `unsupported_actions`；正式记录尚未落盘。逐场景映射见 [manifest 索引第「能力映射」节](../../../data/manifests/README.md) |
| 质检/划分工具与 fixture 结构 | F | [测试计划](test-plan.md) 与 3.1 处理代码已就绪 |

## 6 当前状态与未测项

- **已完成**：15 个场景的 `authorization_id`、完整 `spec_refs`、整数 `seed` 已按 `collector-v2` 填入本文与[场景索引](../../../data/manifests/README.md)；B 指出的 6 处草稿问题已修正。
- **已落地**：`data/manifests/` 下 15 条正式 manifest（见[索引](../../../data/manifests/README.md)），全部通过 `ScenarioManifest` 结构+语义校验；`sandbox_id` 为 `PENDING_C_REGISTERED_SANDBOX` 占位，待 C 的登记值替换。本文仍是场景蓝本，manifest 是设计输入、不是 run 包。
- **仍未落地**：`data/attacks/`、`scripts/attack/`、`data/raw/` 下的真实 run 包、`internal/02_人员分工/角色交接/E.md`。
- **仍缺前置**：C 的真实入口与登记沙箱（当前 `scenario run` 的 `control`/`fixture` 是同一 fixture driver，产物 `evidence_kind=fixture`，不能当作对照或执行证据）、A 的 Capabilities 与打开意图映射、恢复链路（Incident/RecoveryReport）。业务审批 `approved` 不等于 `runtime_verified`、`policy_installed` 或 `evaluation_frozen`（发布清单三者均为 false / 未冻结）。
- **口径提醒**：`e_scenario_basis.json` 的 `readiness=authorization_ready` 只表示授权依据齐全；`requires_writable_fd_control`、`requires_object_binding`、`requires_open_intent_mapping` 等状态说明真实前置仍待验证。
- 可用 F 的 `run-v1` / `run-b1` / `run-r1` fixture 对照字段结构，但它们是管道自测样例，不是 E 的真实数据，不得用于阻断或恢复统计；发布包的 `collector-v2` 只含规格，不是 dataset。
