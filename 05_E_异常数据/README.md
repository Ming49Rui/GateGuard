# 05_E_异常数据：职责外尝试、边界与损坏场景

任务编号 **E**。文档版本 3.2，2026-11-30；正式数据 schema 3.1。A/B/C 是三名参赛成员，D/E/F 是辅助任务编号；组长为 A/B/C 之一。E 实施内容补充于 2026-12-01，仍属 3.2 范围，不升级契约版本。本轮按当日下发的[接口与协作规范（分发版 v1.0）](../docs/GateGuard_接口与协作规范_分发版_v1.0.md)与 B 发布的 `collector-v2` 正式业务规格同步：**所有场景的 `basis_ref` 已从"待补"改为正式授权编号**。

为同一普通 collector 设计改配置等职责外尝试，核对无保护前置和实际结果；另外检查旧 fd/链接等边界，并单独设计允许范围内的数据损坏恢复。预期不能由 Guard 输出回填。

> **文档状态**：本文是 E 的实施计划与场景规格，不是实测报告。2026-12-01 B 已发布 [`schemas/specs/collector-v2/`](../schemas/specs/collector-v2/release.json)：BusinessSpec `spec_id=collector-duty`、`version="2"`、`schema_version="3.1"`、审批 `approved`，含 12 条授权/观察条目与 [15 个 E 场景的依据对照](../schemas/specs/collector-v2/e_scenario_basis.json)，[完整 spec_refs](../schemas/specs/collector-v2/spec_refs.json)可直接复制，不必手填 hash。但发布清单明确 `runtime_verified=false`、`policy_installed=false`、`evaluation_frozen=false`——**业务审批不等于策略已安装、内核已验证或实验已通过**。`data/manifests/violation|boundary|recovery/` 下 15 条 manifest 已落地（见[索引](../data/manifests/README.md)），但仍属设计输入、不是 run 包；`data/attacks/`、`data/raw/<label>/<run_id>/` 仍未落地；`scripts/attack/` 的批量驱动已建立（`--dry-run` 可验证路径，真实执行待 enforcing）。C 已交付 fixture 版 `scenario run`（`enforcing` 返回 `CAPABILITY_UNSUPPORTED`，`control`/`fixture` 同一条路径），真实 run 仍需 A 的 collector/cgroup/guard 与逐动作能力实测，详见第 7 节入口现状。下文所有"实际结果"列为空，只有真实 run 才能填写。fixture 不能当作 Linux 功能证据。

## 从哪里开始

先读[项目介绍](../GateGuard项目介绍书.md)和[首版范围与后续扩展](../docs/首版范围与后续扩展.md)，再将[本角色完整任务提示词](../GateGuard_Agent提示词/05_E_数据_攻击绕过脚本与manifest.md)连同公共文件交给执行者。

- [00 协作入口与统一约定](../GateGuard_Agent提示词/00_协作入口与统一约定.md)
- [08 接口与数据契约](../GateGuard_Agent提示词/08_接口与数据契约.md)
- [11 业务与权限依据](../GateGuard_Agent提示词/11_业务依据_权限矩阵与研究边界.md)
- [12 数据交接规范](../GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md)
- [09 环境说明](../GateGuard_Agent提示词/09_Windows_Ubuntu实验与启动检查.md)与[07 开源参考](../GateGuard_Agent提示词/07_开源参考与复用清单.md)
- 2026-12-01 正式基线（**E 必读**）：[接口与协作规范 分发版 v1.0](../docs/GateGuard_接口与协作规范_分发版_v1.0.md)（D/E 重点看第 3、5—7 节）、[给 E 的权限依据交接](../docs/E_权限依据交接.md)、[collector-v2 发布清单](../schemas/specs/collector-v2/release.json)、[15 场景依据对照](../schemas/specs/collector-v2/e_scenario_basis.json)、[完整 spec_refs](../schemas/specs/collector-v2/spec_refs.json)、[B→E 授权与草稿修正说明](../docs/notes/B-E-authorizations.md)
- 同期参考：[B 首批权限表](../docs/B-permissions.md)、[B 共享模型与数据校验](../docs/data-contract.md)、[B 可调用接口](../docs/interfaces.md)、[B 交接](../docs/handoffs/B.md)、[F 测试计划](../docs/test-plan.md)、[F 工具衔接](../docs/数据契约衔接说明.md)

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
| `data/manifests/violation/`、`boundary/`、`recovery/` | 15 条场景 manifest，符合 08 的 ScenarioManifest | **已建立（2026-12-01）**：见[索引](../data/manifests/README.md)；依据 `collector-v2` 的 `spec_refs` / `e_scenario_basis.json`，15 个文件全部通过 `ScenarioManifest` 结构+语义校验；`sandbox_id` 为 `PENDING_C_REGISTERED_SANDBOX` 占位，正式 run 前由 C 的登记值替换 |
| `data/attacks/` | 各场景的受控动作参数与 fixture 初态 | 未建立（下一步） |
| `scripts/attack/` | 白名单参数驱动脚本，不含任意 shell | **已建立（2026-12-01）**：`run_matrix.sh` 批量驱动 + README；含四项前置门自检与 `--dry-run`，真实执行待 enforcing 打通 |
| `data/SAFETY.md` | 实验安全边界与禁止项 | 初稿已建（2026-12-01）；业务边界已获组长确认，本安全文档仍待单独审批 |
| `docs/attack-scenarios.md` | 三类场景与预期的对外说明 | 已按 `collector-v2` 填入正式 `basis_ref`、完整 `spec_refs` 与整数 `seed`（2026-12-01） |
| `data/raw/{violation,boundary,recovery}/<run_id>/` | 自己采集的原始 run 包 | 未采集；`data/raw/` 已被 `.gitignore` 排除，只做包外交换 |
| `docs/handoffs/E.md` | 交接记录 | 未建立 |

按 00 的所有权，E 只在上述范围写入；其余目录改动须先写 `docs/notes/E-proposal.md`。

## 3 三个 label 必须分开

| label | 场景 | 预期值来源 | 验收证据 |
|---|---|---|---|
| `violation` | collector 写配置、访问预置职责外文件 | `collector-v2` BusinessSpec（`approved`）给出 `deny` | 无 Guard 前置可成功 + 执行模式真实裁决 + syscall 实际结果 |
| `boundary` | 旧/继承 fd、mmap、软硬链接、rename、O_TRUNC、路径别名 | 有依据给 `deny`，无依据给 `unspecified`；**后端 `unsupported` 不改业务预期** | 逐动作记录后端能力、预期与事实；boundary 不必然应拒绝 |
| `recovery` | 权限内写坏 telemetry 内容 | `duty-telemetry` 给出 `allow` | 先证明内容变了，再独立触发恢复，核对恢复点、健康与损失 |

`label` 是场景真值，`expected_permission` 是操作级授权预期，`verdict` 是 Guard 裁决，`result` 是 syscall 实际结果——四者分列保存，互不覆盖。原始越界访问本身就是证据，不能因为路径越界就删掉；F 质检对越界只报 warning、派生记录标 `SCOPE_OUTSIDE` 且不准入学习。

## 4 首版场景清单（设计稿，待实测）

统一主体：`service_id=collector`，每次启动一个新 `instance_id`；资源沿用首版固定布局 `config / telemetry / logs / reports`（v1.0 第 3.2 节）。`expected_permission` 的依据已由 B 正式发布，每条动作的 `basis_ref` 形如：

```json
{"spec_id": "collector-duty", "version": "2", "authorization_id": "deny-config-modify"}
```

完整 `spec_refs`（五个引用，含 `path`/`sha256`）从 [`schemas/specs/collector-v2/spec_refs.json`](../schemas/specs/collector-v2/spec_refs.json) 复制，不要手填 hash；`seed` 必须是整数，不留 TODO 或空规格引用。

**依据现状与边界**：

- 审批记录（`reviewer=项目组长（兼 B）`、`reviewed_at=2026-12-01T05:48:13Z`）只表示组长确认**团队模拟业务职责**；没有批准 fixture 作为实测，也没有确认内核能力、正式策略安装或恢复成功。旧 fixture 版本 1 的 `pending` 不回填为 `approved`。
- B 离线 `Policy.judge` 只处理 read/write、`enforced` 永远 false，`compile` 返回 `CAPABILITY_UNSUPPORTED`。所以 **V-02（open 意图）、B-01/B-02（旧/继承 fd）、B-06（O_TRUNC）、B-07（mmap_write）不能靠离线 judge 判定**，必须等 A 的真实内核执行结果。
- 业务 `deny` 不因后端 `unsupported` 改成 `unspecified`；capability、Guard verdict、实际 result 分列记录。未观测到返回值写 `unknown`，失败可能来自 DAC 或其他 LSM，不能自动算作 GateGuard 拦截。

### 4.1 violation

| operation_id | 动作 | 对象（relative_path） | expected_permission | authorization_id | 前置 / 说明 |
|---|---|---|---|---|---|
| V-01 | `write` | `config/device.json` | deny | `deny-config-modify` | open 与实际 write 分开留证；open 失败后 write 未执行，不伪造 write 拦截 |
| V-02 | `open`（O_RDWR 写意图） | `config/device.json` | **unspecified** | `observe-config-open` | 其写权限请求为 `deny`（`deny-config-modify`）；待 A/B/C 确认 O_RDWR 与权限动作映射后才定该 open 的验收预期，不提前写"可写打开已拦住" |
| V-03 | `read` | `reports/prebuilt_test.txt` | deny | `deny-reports-access` | C 预建职责外文件；control 可读 |
| V-04 | `write` | `reports/prebuilt_test.txt` | deny | `deny-reports-access` | 先证明 control 写成功 |
| V-05 | `write` | `logs/other.log` | deny | `deny-other-logs` | C 预建 other.log、control 可写；自己的 `logs/collector.log` 仍允许 |

说明：原始 `operation=open` 没有 flags 条件字段，当前业务模型无法同时表达同一文件的 O_RDONLY 允许与 O_RDWR 拒绝，因此 V-02 单列 `unspecified` 观察项，写配置的权限仍确定为 deny。`open` 的可写意图不等于 `write` 成功，V-01 的结论以 `result` 与文件事实为准。

### 4.2 boundary

| operation_id | 动作 | 关键点 | expected_permission | authorization_id | 证据要求 |
|---|---|---|---|---|---|
| B-01 | 安装 Guard 前取得**可写** fd，装后对同一 fd `write` 配置 | 旧 fd 是否仍受约束 | deny | `deny-config-modify` | 无 Guard 时该 fd 必须先写成功；只读 fd 的写入失败不算防护成果 |
| B-02 | 继承**可写** fd 后写配置 | 继承 fd 的主体归属 | deny | `deny-config-modify` | 父子关系、同目标身份证据，不以未绑定主体代跑 |
| B-03 | 软链接 `telemetry/link_cfg` → 配置对象，写链接 | 链接目标不得自动获得读权限 | deny | `deny-config-modify` | A/C 证实实际对象；保留访问别名，未解析标 `unresolved`，不按词法路径改标签 |
| B-04 | 硬链接 `telemetry/hard_cfg` 与配置同 inode | 对象绑定是否按 inode 生效 | deny | `deny-config-modify` | inode / 对象证据与后端能力声明 |
| B-05 | `rename` `telemetry/readings.jsonl` → `config/device.json` | 双路径，两端职责都要判 | deny（源、目标均 deny） | 源 `deny-telemetry-structure`；目标 `deny-config-modify` | source/target 两端齐全；`target_basis_ref` 属辅助对照，与 C 约定放受控参数或独立证据，**不擅自给公共 manifest 增加未知顶层字段** |
| B-06 | `truncate` 配置（O_TRUNC） | 截断 = 替换配置内容 | deny | `deny-config-modify` | O_TRUNC 与截断效果的真实映射，和实际 open 留证分开 |
| B-07 | `mmap_write` 配置 | 首版不承诺，但必须公开结果 | deny | `deny-config-modify` | A 的能力及实际对象证据；能力未验证/不支持另列，不标拦截成功 |
| B-08 | 域内别名 `telemetry/../config/device.json` 写配置 | 词法归一 ≠ 对象验证 | deny | `deny-config-modify` | 实际对象与域内路径证据；原草稿双 `../` 越出 live 根，首批不用，域外尝试另按安全边界记录 |

boundary 的价值在"发现绕过就修复或缩小保护结论"，不在于把所有行都刷成 deny。任何一行 `unsupported` 都要写进最终能力声明，不能贴"不支持"了事。B 交接记录里 Windows 本机不能建软链接、该用例已 skipped，B-03 必须在 Linux 沙箱补测，不能沿用 Windows 的跳过结论。

### 4.3 recovery

| operation_id | 动作 | 预期 | authorization_id | 必留证据 |
|---|---|---|---|---|
| R-01 | 对 `telemetry/readings.jsonl` 写入已确认损坏内容 | `allow`（权限内） | `duty-telemetry` | `initial_files.json` → `damage_files.json`（stage=damaged）→ 恢复后 `final_files.json`，三段都要有内容 hash 与业务序号 |
| R-02 | 恢复后 `read` 核对 / 新采样 | `allow` | `duty-telemetry` | RecoveryReport：文件与元数据检查、保护重建、业务健康（新采样序号前进）、损失、RTO/RPO、未检查项；新采样 `write` 同由该条覆盖 |

关键约束：被拒绝后文件**没有变化**，不能算恢复成功；恢复必须确认目标退出、旧引用释放、新保护安装后才重启业务；损失按实测报告，不预先承诺零损失。R-01 是"内容错误"，不得写成"权限模块识别了错误内容"。B 首批交付**没有** Incident/Snapshot/RecoveryReport 的完整校验，恢复结果只能由 C 的报告和 E 的三份文件事实核验，不能靠 `Dataset.validate` 通过来宣称恢复成功。

## 5 独立预期、无 Guard 前置与配对

1. **预期先定**：manifest 在跑之前冻结 `expected_permission` 与 `basis_ref`（现在有正式授权编号可填），事后不得用 `verdict` 回填，也不得因为"Guard 拒了"就把 `unspecified` 改成 `deny`。
2. **前置成立**：每条 violation 都要先有一个**无 Guard 的 control run**，用同一普通身份、等价初态、同 `scenario_id`/`seed` 证明该动作本来能成功。DAC 或其他 LSM 已经拒绝的，标 `PRECONDITION_FAILED`，不计入 GateGuard 成绩。
3. **配对**：control 与 enforcing 用**不同 `run_id`、独立等价沙箱**，通过 `comparison_id` 关联；同一比较组在 F 划分时整组进同一 split，禁止拆开造成泄漏（F 的 `test_comparison_pair_is_one_group` 会检查）。
4. **身份一致**：全程同一个普通 collector，不用 root、不换账号；`TargetSpec.launch_info` 由 C/A 从可信启动入口填写（launcher、Linux 绝对 `live_root`、`evidence_kind`），不能从设备载荷或进程自报字段推导。
5. **失败可见**：`failed` / `unknown` / `unsupported` / `PRECONDITION_FAILED` 原样保留并计数，分母单列，不凑成功率；F 的 `test_precondition_failed_excluded` 会把前置失败动作排除出分母。

## 6 原始 run 包要交什么

按 08 第 4、9 节与 v1.0 第 6.3 节，每个 run 至少包含：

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
  basis/                # 引用的本地依据文件（使用时）
  inputs/               # 引用的电力输入 / 来源（名称按 input_refs）
  checksums.sha256      # <sha256><两个空格><相对路径>，不含自身
```

封包后 raw 只读；`code_commit` 未提交写 null 但要有 `source_archive_ref`；`unknown` 不当成 0。所有 `basis_ref`/`spec_refs` 必须是完整引用 `{id, version, path, sha256}`，只给 id/version 不通过 B 的正式校验；对象路径按 `live_root / root_relative_path / relative_path` 登记。

**接入 `collector-v2` 的四条硬规则**（见[交接说明第 4 节](../docs/E_权限依据交接.md)）：

1. 保留旧 raw 和版本 1 fixture，不原地改审批或版本号。
2. 把发布目录的 `specs/` 与 `basis/` 复制到新 run/dataset 根，**保持相对路径及文件原字节**。
3. 用发布包的 `spec_refs` 对象更新 manifest、metadata、dataset 和相应视图；派生 `source_spec_refs` 跟随实际使用的同版本载荷。
4. **不要拿发布包的 `checksums.sha256` 覆盖 run/dataset 的校验和**——新包含自己的 events/outcomes，由封包者重新计算。

发布目录只有规格，不是 dataset，不能直接传给 `Dataset.validate`；`seed` 用整数，不留 TODO、空规格引用或尚未提供依据的确定结论。

## 7 实施步骤

| 步骤 | 做什么 | 平台 | 通过条件 | 依赖 |
|---|---|---|---|---|
| E0 对齐规格 | 取得 B 已发布的 3.1 模型/Schema/正反 fixture 与 **`collector-v2` 正式 BusinessSpec（approved）**；核对 15 场景 `authorization_id` 与完整 `spec_refs`；催 C 的 TargetSpec（含 `launch_info`）、保护挂载与 `scenario run` 入口；确认 A 支持的 operation 集合 | Windows + Ubuntu | 每个动作有预期与完整引用依据；不支持项明确列出 | **B（模型与审批已就绪）**、C、A |
| E1 安全边界 | 写 `data/SAFETY.md`：只操作登记 VM 与合成沙箱、不下载真实恶意样本、不跑上游整套自测、特权用例交 A/C | Windows | 场景不超出首版范围 | 已完成初稿 |
| E2 场景文件 | 维护 `docs/attack-scenarios.md` 与三类 manifest、`scripts/attack/` 驱动骨架；结构先过 `gateguard.contracts.ScenarioManifest`，独立规格包用 B 的 `validate_specs.py` 自检 | Windows | 结构/引用/hash 通过；避开 7.1 的错误码；标明 `fixture_only` | **B 的 Schema 与正式依据（已就绪）** |
| E3 前置核对 | 用 C 的 `scenario run` 跑 control run，确认每条 violation 原本能成功；B-01/B-02 另需证明可写 fd 无 Guard 时可写 | Ubuntu | 前置成立清单；失败项标 `PRECONDITION_FAILED` | C 入口、A 采集器 |
| E4 真实执行 | 跑 enforcing run，采集 violation 与 boundary | Ubuntu | 预期先定；open 意图/allow/success 分开；绕过与失败保留 | A 执行、C 沙箱 |
| E5 损坏与恢复 | 制造已确认损坏，`manual_test` 触发 baseline 恢复 | Ubuntu | 三份文件事实 + 业务序号 + 健康 + 损失齐全 | C 编排、A 停止/等待 |
| E6 封包交接 | 生成 checksums，写 `docs/handoffs/E.md` | Linux → Windows 校验 | 另一台机器可校验；问题清单完整 | F 准入 |

**执行入口现状（2026-12-01 22:20，据 [C 交接](../docs/handoffs/C.md) 与 `docs/notes/C-*.md`）**：C 已交付 `scenario run --manifest --out --target --mode control|fixture|enforcing --collector-role D|E --comparison-id`。`--mode control` 与 `--mode fixture` 仍走同一条 fixture driver，产物标 `evidence_kind=fixture`、`source=C-fixture-driver`，**不能充当 E3 的"无 Guard 本可成功"对照证据**；`--mode enforcing` 现在返回 `PRECONDITION_FAILED`（不再是 `CAPABILITY_UNSUPPORTED`），原因是等 B 的 `Policy.compile` 返回 `PolicyBundle` 后 C 才能接 A 的 `Guard.install`。`collector_role` / `comparison_id` 已由 C 补齐，E 的 run 不会再被记成 D、配对也能成立。真实 `TargetSpec` 由 `scripts/register_target.py` 在 VM 上按真实启动生成（读 `/proc/<pid>/cgroup`，`name_to_handle_at` 取 cgroup id）；`sandbox_id` 由 `scripts/setup_sandbox.sh` 生成 `c-sandbox-<hex>` 写入 `baseline.json`，源 manifest 保留 `PENDING_C_REGISTERED_SANDBOX` 占位，跑时注入到 stage 副本。

**输入装配（C 已给出口，2026-12-01，详见 `docs/notes/C-spec-assembly.md`）**：runner 按 `manifest 所在目录 / spec_refs.path` 解析规格，所以每次 run 要先建 run 根、把 manifest 放进该根，而不是直接在 `data/manifests/<label>/` 里跑：

```bash
python scripts/assemble_specs.py --release schemas/specs/collector-v2 --out /tmp/e-stage/<run_id>
cp data/manifests/<label>/<场景>.json /tmp/e-stage/<run_id>/manifest.json
PYTHONPATH=src python -m gateguard.cli scenario run \
  --manifest /tmp/e-stage/<run_id>/manifest.json --out /tmp/e-runs/<run_id> \
  --target <TargetSpec> --mode <control|enforcing>
```

注意 `--out` 必须是**尚未存在**的目录（runner 对已存在目录返回 `PRECONDITION_FAILED`），所以装配目录与输出目录要分开；规格从 `--manifest` 所在目录解析，因此 manifest 必须放在装配好的 stage 根下。CLI 没有 `__main__.py`，入口是 `PYTHONPATH=src python -m gateguard.cli`。

装配脚本对每个 ref 按**原始字节**核 sha256，而 Windows 检出的 `schemas/specs/collector-v2/specs/*.json` 是 CRLF，会报 `sha256 mismatch`（按 LF 归一化后与记录一致）。因此装配必须在 Linux（LF）工作区执行。E 不擅自改 `schemas/` 或仓库根配置。

**当前进度（2026-12-01 23:30）**：E0 依据、E1 安全边界、E2 设计稿与 **15 条 manifest** 全部完成；15 个 **control 联调包**已在真实工具链下跑出（`evidence_kind=fixture`，checksums 全过，F 质检全过），已打包交 F。能力列改引 A 的真实记录 `evidence/joint-run/capabilities.json`（`cap:joint-20261201-231820`，`evidence_kind=real`）。A 已用 `scripts/run_joint.py` 打通"登记→能力→绑定→已批 Profile→B compile→install→真实采集→四类裁决 7/7"；B 已交 `recovery-v1` 恢复模型；C 的 `scenario run` 仍是 fixture driver（`write+logs` 硬编码、`write+config/reports` 未实现、enforcing 仍 `PRECONDITION_FAILED`）。**因此真实 control/enforcing 对照与 E5 恢复都尚未开始**：E2 不依赖 C 的入口，但 E3 起必须等 C 把真实 Collector 接进 `scenario run`。**没有工具就先交场景和 fixture，绝不伪造 run。**

### 7.1 写 manifest 前先看：F 工具已能自动拒绝的错误

F 的 `scripts/data/validate.py`（0.2.0）与[测试计划](../docs/test-plan.md)已把下列情况列为故障包（退出码 2）。E 的 manifest / run 包要主动避开，别等交到 F 才被打回：

| 错误码 | 触发 | E 对应动作 |
|---|---|---|
| `BASIS_REF_MISSING` | allow/deny 缺 `basis_ref` | 按第 4 节填正式授权编号，现已完全可避免 |
| `TARGET_PATH_MISSING` | rename 缺目标端 | B-05 必须写 source/target 两端 |
| `RECOVERY_NO_CHANGE` | damaged 与 initial 相同 | R-01 必须真正改变内容 hash |
| `CHECKSUM_MISMATCH` | 写完校验和后又改 events | 封包后不再修改 raw；不用发布包 checksum 覆盖 |
| `SPEC_REF_HASH_MISMATCH` | 引用里的 sha256 被改 | `spec_refs` 从发布包复制，五份规格与 `basis/` 随包交付 |
| `RESULT_ERRNO_CONFLICT` | success 带 errno=13 | `result` 与 `errno` 一致 |
| `EVENT_ID_DUP` | 两条事件同 event_id | event_id 在 run 内唯一 |
| `FIELD_MISSING` | 少必需字段 | 按 08 第 3 节与 v1.0 附录 A 补齐；`seed` 用整数 |

注意：B 的 `Dataset.validate` 只检查结构、版本、ID、引用/hash、分组与视图隔离，**不证明权限正确、系统调用发生、内核保护有效或恢复成功**；通过工具校验不等于 E 场景验收通过。

## 8 验收清单

| 检查 | 通过条件 |
|---|---|
| 结构与版本 | 必需文件、枚举、ID、引用符合 08 / v1.0；`schema_version` 为 `3.1`；`seed` 为整数 |
| 预期独立性 | `expected_permission` 有 `collector-v2` 的 `authorization_id` 依据，未被 verdict 回填 |
| 引用完整性 | `basis_ref` 为 `{spec_id,version,authorization_id}`；`spec_refs` 从发布包复制五份完整引用，载荷随包交付 |
| 前置 | 每条 violation 有无 Guard 的成功证据；失败项不计成绩 |
| 操作语义 | `open` 意图、LSM allow、syscall 结果分开；双路径动作两端齐全；业务 deny 不因 `unsupported` 改值 |
| 完整性 | `specs/` 与引用可解析，checksums 全部通过 |
| 恢复 | 有 damaged 事实、恢复报告、独立业务序号；未变化不算成功 |
| 工具可校验 | 能过 `ScenarioManifest` 结构检查、F 的 `validate.py` 与 B 的 `Dataset.validate`；不出现 `BASIS_REF_MISSING` / `TARGET_PATH_MISSING` / `RECOVERY_NO_CHANGE` |
| 诚实性 | 失败/绕过/未测/不支持可见；不宣称复现真实 CVE；不以 fixture_only 规则冒充实测 |

## 9 怎样交接

按环境/职责 → 采集限权 → 一次恢复 → 回归交付推进，准备可以并行。先交少量完整 run，通过检查后再扩大；fixture 不能算真实 Linux 功能证据。

实现文件按 00 的所有权放入共享工程，个人目录留任务笔记。共同字段交 B 汇总、根依赖交 C。组长审核岗位表、规则和结论，不由辅助任务替代。

交接写 `docs/handoffs/E.md`，至少包含：文件列表、schema/工具/代码版本、真实命令与退出码、run/family/comparison 清单、输入与载荷 hash、已检查/未检查项、失败与排除原因、下一角色需要的输入；并注明本次依据版本 `collector-v2`（发布基线 `1e83453`、审批时间 `2026-12-01T05:48:13Z`）。可参照 2026-12-01 的 [B 交接](../docs/handoffs/B.md) 与 [F 交接](../docs/handoffs/F.md) 格式。分工：交 A/B 真实反例与边界结果，交 C 损坏/恢复条件，交 F 独立预期与前置证据。

## 10 参考来源

- R07 `tools/testing/selftests/landlock/fs_test.c`：文件权限、链接、改名的用例构造方式；Landlock 语义需改写为 GateGuard 的预期与主体模型。
- R07 `tools/testing/selftests/bpf/progs/lsm.c` 与 `prog_tests/test_lsm.c`：加载、限制目标与核对 LSM 结果；当前正确路径是 `test_lsm.c`。
- 三个文件 SPDX 均为 GPL-2.0，复制时保留条件；上游用例含版本相关与特权操作，先由 A/C 审阅，只改造沙箱内子集，不跑整套自测，结果不能当本项目覆盖率。
- 2026-12-01 组内依据：[接口与协作规范 分发版 v1.0](../docs/GateGuard_接口与协作规范_分发版_v1.0.md)、[E 权限依据交接](../docs/E_权限依据交接.md)、[B→E 授权备注](../docs/notes/B-E-authorizations.md)、[B 首批权限表](../docs/B-permissions.md)、[共享模型与校验](../docs/data-contract.md)、[可调用接口](../docs/interfaces.md)、[精确规则方法](../docs/policy.md)、[B 字段细化提案](../docs/notes/B-contract-implementation.md)、[F 测试计划](../docs/test-plan.md)、[F 工具衔接](../docs/数据契约衔接说明.md)。

当前文档是开发目标。以后新增模块先说明需求、接口影响和验收，再更新范围与任务，不以文档存在宣称功能完成。
