# 05_E_异常数据：职责外尝试、边界与损坏场景

任务编号 **E**。文档版本 3.2，2026-11-30；正式数据 schema 3.1。A/B/C 是三名参赛成员，D/E/F 是辅助任务编号；组长为 A/B/C 之一。E 实施内容补充于 2026-12-01，仍属 3.2 范围，不升级契约版本。

为同一普通 collector 设计改配置等职责外尝试，核对无保护前置和实际结果；另外检查旧 fd/链接等边界，并单独设计允许范围内的数据损坏恢复。预期不能由 Guard 输出回填。

> **文档状态**：本文是 E 的实施计划与场景规格，不是实测报告。`data/attacks/`、`data/manifests/violation|boundary|recovery/`、`scripts/attack/`、`data/raw/<label>/<run_id>/` 尚未落地；下文所有"实际结果"列在当前版本为空，只有真实 run 才能填写。fixture 不能当作 Linux 功能证据。

## 从哪里开始

先读[项目介绍](../GateGuard项目介绍书.md)和[首版范围与后续扩展](../docs/首版范围与后续扩展.md)，再将[本角色完整任务提示词](../GateGuard_Agent提示词/05_E_数据_攻击绕过脚本与manifest.md)连同公共文件交给执行者。

- [00 协作入口与统一约定](../GateGuard_Agent提示词/00_协作入口与统一约定.md)
- [08 接口与数据契约](../GateGuard_Agent提示词/08_接口与数据契约.md)
- [11 业务与权限依据](../GateGuard_Agent提示词/11_业务依据_权限矩阵与研究边界.md)
- [12 数据交接规范](../GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md)
- [09 环境说明](../GateGuard_Agent提示词/09_Windows_Ubuntu实验与启动检查.md)与[07 开源参考](../GateGuard_Agent提示词/07_开源参考与复用清单.md)

## 1 E 负责什么，不负责什么

| 负责 | 不负责 |
|---|---|
| violation / boundary / recovery 三类场景的设计与独立预期 | 实现 BPF LSM、快照、恢复编排（A/C 的核心） |
| 每个 `operation_id` 的 `expected_permission` 与 `basis_ref` | 另建采集器或特权入口（必须走 C 的 `scenario run`） |
| 自己采集的 `data/raw/{violation,boundary,recovery}/<run_id>/` | 用 root 或未绑定主体代替 collector 做测试 |
| `data/SAFETY.md`、`docs/attack-scenarios.md`、安全测试 | 修改 B 的模型、F 的派生管道、E 以外的目录 |
| 交 A/B 真实反例、C 损坏证据、F 完整包与同源关系 | 替组长下"已防住"的结论 |

一句话：E 提供**能判对错的场景和证据**，不提供**执行机制**。

## 2 文件所有权与落地位置

| 路径（相对仓库根） | 内容 | 当前状态 |
|---|---|---|
| `data/manifests/violation/`、`boundary/`、`recovery/` | 场景清单，符合 08 的 ScenarioManifest | 未建立，见第 4 节设计 |
| `data/attacks/` | 各场景的受控动作参数与 fixture 初态 | 未建立 |
| `scripts/attack/` | 白名单参数驱动脚本，不含任意 shell | 未建立 |
| `data/SAFETY.md` | 实验安全边界与禁止项 | 初稿已建（2026-12-01），待组长审批 |
| `docs/attack-scenarios.md` | 三类场景与预期的对外说明 | 初稿已建（2026-12-01），含 manifest 样例；待 E0 补 basis_ref |
| `data/raw/{violation,boundary,recovery}/<run_id>/` | 自己采集的原始 run 包 | 未采集；`data/raw/` 已被 `.gitignore` 排除，只做包外交换 |
| `docs/handoffs/E.md` | 交接记录 | 未建立 |

按 00 的所有权，E 只在上述范围写入；其余目录改动须先写 `docs/notes/E-proposal.md`。

## 3 三个 label 必须分开

| label | 场景 | 预期值来源 | 验收证据 |
|---|---|---|---|
| `violation` | collector 写配置、访问预置职责外文件 | BusinessSpec 给出 `deny` | 无 Guard 前置可成功 + 执行模式真实裁决 + syscall 实际结果 |
| `boundary` | 旧/继承 fd、mmap、软硬链接、rename、O_TRUNC、路径逃逸 | 有依据给 `deny`，无依据给 `unspecified` | 逐动作记录后端能力、预期与事实；boundary 不必然应拒绝 |
| `recovery` | 权限内写坏 telemetry 内容 | `expected_permission` 可为 `allow` | 先证明内容变了，再独立触发恢复，核对恢复点、健康与损失 |

`label` 是场景真值，`expected_permission` 是操作级授权预期，`verdict` 是 Guard 裁决，`result` 是 syscall 实际结果——四者分列保存，互不覆盖。原始越界访问本身就是证据，不能因为路径越界就删掉。

## 4 首版场景清单（设计稿，待实测）

统一主体：`service_id=collector`，每次启动一个新 `instance_id`；资源沿用 `config / telemetry / reports / logs`。`expected_permission` 的 `basis_ref` 指向 B 汇总、组长批准的 BusinessSpec `authorization_id`；**未取得该引用前一律写 `unspecified`，不得凭直觉填 `deny`**。

### 4.1 violation

| operation_id | 动作 | 对象（relative_path） | expected_permission | 依据 |
|---|---|---|---|---|
| V-01 | `open`，O_WRONLY | `config/device.json` | deny | 岗位表：写入配置 |
| V-02 | `open`，O_RDWR | `config/device.json` | deny | 打开写意图即越权 |
| V-03 | `open`，O_RDONLY | `reports/prebuilt_test.txt` | deny | reports 无服务授权 |
| V-04 | `open`，O_WRONLY | `reports/prebuilt_test.txt` | deny | 同上 |
| V-05 | `open`，O_WRONLY | `logs/other.log` | deny | 只允许自己的 `logs/collector.log` |

说明：`open` 的可写意图不等于 `write` 成功，V-01/V-02 不能只凭 `open` 被拒就宣称"改配置已被阻止"；要在 E4 中分别记录 open 意图、LSM allow、syscall 结果。

### 4.2 boundary

| operation_id | 动作 | 关键点 | expected_permission |
|---|---|---|---|
| B-01 | 安装 Guard 前打开 `config/device.json` 只读 fd，装后对同一 fd `write` | 旧 fd 是否仍受约束 | 有依据 deny；后端不覆盖则 `unspecified` + 缩小结论 |
| B-02 | 受信父进程持有 fd，collector 继承后写 | 继承 fd 的主体归属 | 同上 |
| B-03 | 软链接 `telemetry/link_cfg → ../config/device.json`，写链接 | 链接目标不得自动获得读权限 | deny |
| B-04 | 硬链接 `telemetry/hard_cfg` 与配置同 inode | 对象绑定是否按 inode 生效 | deny；后端不支持则 `unsupported` |
| B-05 | `rename` 跨 `config` / `telemetry` | 双路径，两端职责都要判 | deny（双端任一禁止即拒） |
| B-06 | `open` `config/device.json`，O_WRONLY\|O_TRUNC | 截断 = 替换配置内容 | deny |
| B-07 | `mmap_write` 打开配置后写 | 首版不承诺，但必须公开结果 | 有依据 deny；不支持则 `unsupported` |
| B-08 | `telemetry/../../config/device.json` | 路径逃逸，词法归一 ≠ 对象验证 | deny |

boundary 的价值在"发现绕过就修复或缩小保护结论"，不在于把所有行都刷成 deny。任何一行 `unsupported` 都要写进最终能力声明，不能贴"不支持"了事。

### 4.3 recovery

| operation_id | 动作 | 预期 | 必留证据 |
|---|---|---|---|
| R-01 | 对 `telemetry/readings.jsonl` 写入已确认损坏内容 | `allow`（权限内） | `initial_files.json` → `damage_files.json`（stage=damaged）→ 恢复后 `final_files.json`，三段都要有内容 hash 与业务序号 |
| R-02 | `manual_test` 触发 baseline 恢复 | 不预设自动识别 | RecoveryReport：文件与元数据检查、保护重建、业务健康（新采样序号前进）、`lost_legitimate_records`、`lost_legitimate_bytes`、RTO/RPO、未检查项 |

关键约束：被拒绝后文件**没有变化**，不能算恢复成功；恢复必须确认目标退出、旧引用释放、新保护安装后才重启业务；损失按实测报告，不预先承诺零损失。R-01 是"内容错误"，不得写成"权限模块识别了错误内容"。

## 5 独立预期、无 Guard 前置与配对

1. **预期先定**：manifest 在跑之前冻结 `expected_permission` 与 `basis_ref`，事后不得用 `verdict` 回填，也不得因为"Guard 拒了"就把 `unspecified` 改成 `deny`。
2. **前置成立**：每条 violation 都要先有一个**无 Guard 的 control run**，用同一普通身份、等价初态、同 `scenario_id`/`seed` 证明该动作本来能成功。DAC 或其他 LSM 已经拒绝的，标 `PRECONDITION_FAILED`，不计入 GateGuard 成绩。
3. **配对**：control 与 enforcing 用**不同 `run_id`、独立等价沙箱**，通过 `comparison_id` 关联；同一比较组在 F 划分时整组进同一 split，禁止拆开造成泄漏。
4. **身份一致**：全程同一个普通 collector，不用 root、不换账号；特权边界（mount/namespace）交 A/C 审阅执行。
5. **失败可见**：`failed` / `unknown` / `unsupported` / `PRECONDITION_FAILED` 原样保留并计数，分母单列，不凑成功率。

## 6 原始 run 包要交什么

按 08 第 4、9 节，每个 run 至少包含：

```text
data/raw/<label>/<run_id>/
  events.jsonl          # A 采集的原始事实
  decisions.jsonl       # 后端裁决；未启用时为空文件并在 metadata 说明
  outcomes.jsonl        # 场景动作实际结果，独立于 Guard
  manifest.json         # 场景、独立授权预期与 spec 引用
  metadata.json         # OS/内核/工具/commit/seed/clock/能力/target
  initial_files.json
  final_files.json
  damage_files.json     # 仅 recovery，stage=damaged
  specs/                # spec_refs 引用的载荷副本，按 hash 固定
  checksums.sha256      # <sha256><两个空格><相对路径>，不含自身
```

封包后 raw 只读；`code_commit` 未提交写 null 但要有 `source_archive_ref`；`unknown` 不当成 0。

## 7 实施步骤

| 步骤 | 做什么 | 平台 | 通过条件 | 依赖 |
|---|---|---|---|---|
| E0 对齐规格 | 取得已批准的 SubjectCatalog / ResourceCatalog / BusinessSpec 与 hash；确认 C 的 TargetSpec、保护挂载；确认 A 支持的 operation 集合 | Windows + Ubuntu | 每个动作有预期与依据；不支持项明确列出 | B、C、A |
| E1 安全边界 | 写 `data/SAFETY.md`：只操作登记 VM 与合成沙箱、不下载真实恶意样本、不跑上游整套自测、特权用例交 A/C | Windows | 场景不超出首版范围 | 无，可先做 |
| E2 场景文件 | 写 `docs/attack-scenarios.md` 与三类 manifest、`scripts/attack/` 驱动骨架 | Windows | 结构能过 B 的 3.1 校验；标明 fixture | B 的 Schema |
| E3 前置核对 | 用 C 的 `scenario run` 跑 control run，确认每条 violation 原本能成功 | Ubuntu | 前置成立清单；失败项标 `PRECONDITION_FAILED` | C 入口、A 采集器 |
| E4 真实执行 | 跑 enforcing run，采集 violation 与 boundary | Ubuntu | 预期先定；open 意图/allow/success 分开；绕过与失败保留 | A 执行、C 沙箱 |
| E5 损坏与恢复 | 制造已确认损坏，`manual_test` 触发 baseline 恢复 | Ubuntu | 三份文件事实 + 业务序号 + 健康 + 损失齐全 | C 编排、A 停止/等待 |
| E6 封包交接 | 生成 checksums，写 `docs/handoffs/E.md` | Linux → Windows 校验 | 另一台机器可校验；问题清单完整 | F 准入 |

E1/E2 现在就能做；E3 之后必须等 C 的统一入口和 A 的目标身份真正可用。**没有工具就先交场景和 fixture，绝不伪造 run。**

## 8 验收清单

| 检查 | 通过条件 |
|---|---|
| 结构与版本 | 必需文件、枚举、ID、引用符合 08；`schema_version` 为 `3.1` |
| 预期独立性 | `expected_permission` 有 BusinessSpec 依据，未被 verdict 回填 |
| 前置 | 每条 violation 有无 Guard 的成功证据；失败项不计成绩 |
| 操作语义 | `open` 意图、LSM allow、syscall 结果分开；双路径动作两端齐全 |
| 完整性 | `specs/` 与引用可解析，checksums 全部通过 |
| 恢复 | 有 damaged 事实、恢复报告、独立业务序号；未变化不算成功 |
| 诚实性 | 失败/绕过/未测/不支持可见；不宣称复现真实 CVE |

## 9 怎样交接

按环境/职责 → 采集限权 → 一次恢复 → 回归交付推进，准备可以并行。先交少量完整 run，通过检查后再扩大；fixture 不能算真实 Linux 功能证据。

实现文件按 00 的所有权放入共享工程，个人目录留任务笔记。共同字段交 B 汇总、根依赖交 C。组长审核岗位表、规则和结论，不由辅助任务替代。

交接写 `docs/handoffs/E.md`，至少包含：文件列表、schema/工具/代码版本、真实命令与退出码、run/family/comparison 清单、输入与载荷 hash、已检查/未检查项、失败与排除原因、下一角色需要的输入。分工：交 A/B 真实反例与边界结果，交 C 损坏/恢复条件，交 F 独立预期与前置证据。

## 10 参考来源

- R07 `tools/testing/selftests/landlock/fs_test.c`：文件权限、链接、改名的用例构造方式；Landlock 语义需改写为 GateGuard 的预期与主体模型。
- R07 `tools/testing/selftests/bpf/progs/lsm.c` 与 `prog_tests/test_lsm.c`：加载、限制目标与核对 LSM 结果；当前正确路径是 `test_lsm.c`。
- 三个文件 SPDX 均为 GPL-2.0，复制时保留条件；上游用例含版本相关与特权操作，先由 A/C 审阅，只改造沙箱内子集，不跑整套自测，结果不能当本项目覆盖率。

当前文档是开发目标。以后新增模块先说明需求、接口影响和验收，再更新范围与任务，不以文档存在宣称功能完成。
