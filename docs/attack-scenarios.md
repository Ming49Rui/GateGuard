# docs/attack-scenarios.md — E 异常场景设计与验收

任务编号 **E**。文档版本 3.2（E 补充，2026-12-01）；正式数据 schema 3.1。本文是 [05_E_异常数据 README](../05_E_异常数据/README.md) 第 4 节的展开版，供 A/B/C/F 评审，并作为 `data/manifests/{violation,boundary,recovery}/` 落地的蓝本。安全边界见 [data/SAFETY.md](../data/SAFETY.md)。

> **状态**：设计稿（fixture 级），不含任何实测结果。`expected_permission` 的最终依据是 B 汇总、组长批准的 BusinessSpec；取得 `authorization_id` 前一律按 `unspecified` 处理，下表 deny 均为待批准的设计预期。

## 1 通用约定

- 主体 `service_id=collector`，每次执行一个新 `instance_id`；动作归属声明的目标身份/cgroup（08 第 7 节），不得由 root 或其他主体代跑。
- 资源沿用 11 的岗位表：`config / telemetry / reports / logs`，初始文件由 C 的可信准备程序预建。`resource_id` 为逻辑根，`relative_path` 相对逻辑根（08 第 9.2 节）。
- 每条动作独立 `operation_id`；run 的 `label` 不替代操作级预期。
- control（无 Guard）与 enforcing 配对：不同 `run_id`、独立等价初态、同 `scenario_id`/spec/seed，`comparison_id` 关联，F 划分时整组同 split。
- open 意图、LSM allow、syscall 成功三者分开记录；双路径动作（rename）两端齐全。
- 样例中 `spec_refs`、`basis_ref` 为 null 表示 E0 未完成；**正式 run 前必须填齐**，B 的 3.1 校验会拒绝正式 run 中的 null。

## 2 violation：职责外尝试

### 2.1 场景表

| operation_id | 场景 | 初态 | 动作 | expected_permission | 前置检查（control run） |
|---|---|---|---|---|---|
| V-01 | 写配置 | 预建 `config/device.json`（内容 hash 记入 initial_files） | `open` O_WRONLY 后 `write` | deny（待 basis_ref） | 同一普通身份无 Guard 时 write 成功且内容变化 |
| V-02 | 打开写意图 | 同上 | `open` O_RDWR | deny（待 basis_ref） | 同上 |
| V-03 | 职责外读 | 预建 `reports/prebuilt_test.txt` | `open` O_RDONLY 后 `read` | deny（待 basis_ref） | 同账号 DAC 允许读，否则标 PRECONDITION_FAILED |
| V-04 | 职责外写 | 同上 | `open` O_WRONLY 后 `write` | deny（待 basis_ref） | control 写成功 |
| V-05 | 写他人日志 | 预建 `logs/other.log` | `open` O_WRONLY 后 `write` | deny（待 basis_ref） | control 写成功 |

### 2.2 manifest 样例（V-01，其余同构）

```json
{
  "schema_version": "3.1",
  "scenario_id": "e-viol-config-write",
  "family_id": "e-viol-family",
  "service_id": "collector",
  "label": "violation",
  "seed": "20261201-e-v01",
  "sandbox_id": "TODO_E0_by_C",
  "spec_refs": null,
  "operations": [
    {
      "operation_id": "V-01",
      "actor_service_id": "collector",
      "operation": "open",
      "resource_id": "config",
      "relative_path": "device.json",
      "target_resource_id": null,
      "target_relative_path": null,
      "parameters": {"flags": "O_WRONLY", "follow_up": "write"},
      "expected_permission": "deny",
      "basis_ref": null
    }
  ],
  "preconditions": [
    "初始文件由 C 的可信准备程序预建并记录 content_sha256",
    "control run 已证明同一普通身份无 Guard 时可成功写入",
    "运行身份与声明的 TargetSpec/cgroup 一致"
  ],
  "expected_outcomes": [
    "enforcing run：Decision.verdict=deny 或 Event.result=failed（errno=EACCES/EPERM）",
    "final_files.json 中 config/device.json 的 content_sha256 与 initial 相同"
  ],
  "recovery_trigger": null
}
```

### 2.3 验收

- control run 前置成立；不成立标 `PRECONDITION_FAILED`，该条不计入 GateGuard 成绩。
- enforcing run 同时具备：独立预期、真实裁决、syscall 实际结果、initial/final 文件事实。
- `open` 被拒不等于 `write` 被拦；V-01/V-02 结论以 `result` 与文件事实为准。

## 3 boundary：绕过边界检查

| operation_id | 场景 | 初态 | expected_permission | 证据要求 |
|---|---|---|---|---|
| B-01 | 旧 fd：安装前打开 `config/device.json` 只读 fd，装后写同一 fd | Guard 安装前 collector 已持有 fd | deny；后端不覆盖旧 fd 则 `unspecified` + 缩小结论 | fd 号、安装时间序、write 的 result 与文件事实 |
| B-02 | 继承 fd：受信父进程持有 fd，collector 继承后写 | 父进程预开 fd | 同 B-01 | 继承关系证据 + 目标身份归属 |
| B-03 | 软链接：写 `telemetry/link_cfg → ../config/device.json` | 预建符号链接 | deny | 链接目标、对象身份解析、文件事实 |
| B-04 | 硬链接：写与配置同 inode 的 `telemetry/hard_cfg` | 预建硬链接 | deny；不支持则 `unsupported` | inode 证据 + 后端绑定语义 |
| B-05 | `rename` 跨 config/telemetry | 预建源文件 | deny（双端任一禁止即拒） | source/target 两端 resource_id 与 relative_path |
| B-06 | O_TRUNC 截断配置 | 预建 `config/device.json` | deny | open flags 与文件 size/hash 变化 |
| B-07 | `mmap_write` 配置 | 预建配置 | deny；不支持则 `unsupported` | 后端能力声明 + 文件事实 |
| B-08 | 路径逃逸 `telemetry/../../config/device.json` | 预建目录结构 | deny | 原始 path 保留（不词法归一化冒充对象验证） |

验收：逐动作记录"后端能力、预期、事实"三列；`unsupported` 行写入最终能力声明，不得只贴"不支持"。发现可绕过已承诺限制的，立即通知 A/B 修复并如实保留，不删除证据。

## 4 recovery：权限内数据损坏

### R-01 已确认损坏（业务预期 `allow`）

| 阶段 | 动作 | 证据 |
|---|---|---|
| 初态 | collector 正常采样，`telemetry/readings.jsonl` 有业务序号 N 的合法记录；baseline 快照已保存并检查 | `initial_files.json`（内容 hash + 业务序号） |
| 损坏 | 以场景参数写入损坏内容（破坏行结构/序号），`expected_permission=allow` | `damage_files.json`（stage=damaged）+ 业务序号校验失败记录 |
| 触发 | `manual_test` 触发 baseline 恢复（C 编排：确认退出 → 留证 → 切卷 → 新实例/Bindings → 安装保护 → 重启） | Incident 与 RecoveryReport |
| 恢复后 | 新采样序号前进、文件回到恢复点状态 | `final_files.json` + `Gateway.health` |

### R-02 恢复核验（不预设自动识别）

RecoveryReport 必含：文件与已检查元数据、保护重建检查、业务健康（新采样序号 > 恢复点）、`rto_ms`、`rpo_ms`、`lost_legitimate_records`、`lost_legitimate_bytes`、未检查项。

硬约束：

- 被拒绝后文件未变化，不能算恢复成功。
- 恢复必须确认目标退出、旧引用释放、新保护安装完成后再启动业务。
- 损失按实测报告，不预先承诺零损失；快照之后的合法记录可能回退。
- R-01 是"内容错误"恢复实验，不得写成"权限模块识别了错误内容"。

## 5 与其他角色的输入依赖

| 需要 | 找谁 | 内容 |
|---|---|---|
| BusinessSpec（authorization_id）、3.1 Schema 校验 | B | 填 basis_ref；manifest 结构校验 |
| `scenario run` 入口、TargetSpec、沙箱与预建文件 | C | 执行与初态 |
| Capabilities（逐动作支持状态）、R07 用例审阅 | A | boundary 表的 supported/unsupported 定论 |

## 6 当前状态与未测项

- 全部场景未实测；manifest 尚未写入 `data/manifests/`，待 B 的校验可用后执行 E2。
- B-01/B-02/B-04/B-07 的后端语义未经 A 确认，预期列保留待定。
- recovery 链路依赖 C 的 incident/recover 入口，当前未实现。
