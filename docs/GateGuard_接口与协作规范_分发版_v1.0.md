# GateGuard 接口与协作规范（分发版 v1.0）

编制日期：2026-12-01。分发对象：A、B、C、D、E、F 与组长。

| 项目 | 约定 |
|---|---|
| 本文件版本 | 分发文档 v1.0，不是新增数据格式版本 |
| 数据格式 | schema_version 固定为字符串 `3.1` |
| 当前实现 | B-0.1.0 离线工具；核对仓库提交 eaec627 |
| 确认依据 | 用户已确认 B 的首批字段细化与对接提案通过；本文件汇总该基线及后续执行要求 |
| 尚须留证的内容 | A/C 的真实启动、系统调用与内核能力，F 的正式接入，规则安装与恢复联调 |

**拿到本文件即可阅读共同规范，无需同时寻找其他聊天记录。运行代码和校验仍需仓库。** 文中“已有实现”表示仓库提供代码，不等于已经在真实 Linux 中验证。

阅读顺序：所有人先看第 1—3 节，再看自己的交付项；A/C 重点看第 4、9、10 节，B/F 重点看第 5—8 节，D/E 重点看第 3、5—7 节。文末附当前 B 模型的字段清单。

## 1. 项目范围与共同原则

项目解决的具体问题是：采集程序需要读配置、写采集数据和自己的日志，但不应修改配置或访问职责外文件。按职责整理候选规则，由 Linux 执行；权限内数据损坏后，另外进行一次手动停服恢复，并核对业务与合法数据损失。

首版限定 Ubuntu、一个普通 `collector` 服务及其登记子进程、一个专用 Btrfs live 区域、精确规则和简单目录规则、一个已检查恢复点、命令行操作及只读面板。配置和输出文件由可信准备程序预建。

- 电压、电流、device_id 和访问频次不能自行产生文件授权。权限依据来自经审核的业务职责。
- 区分三种记录：应当允许什么、实际发生了什么、Guard 作了什么裁决。三者不能互相回填。
- fixture 是测试样例；real 才表示真实采集证据。字段写成 real 仍须有来源，不能靠改标签把样例变成实测。
- 接口基线通过、岗位表审批、策略审批、Linux 能力验证、最终结论是不同事项，分别记录。已通过接口提案不自动批准所有业务权限或实验结果。
- 不支持、未验证和前置失败明确可见；不能当作 allow 或阻断成功。原始事实不因不合预期而删除。

## 2. 谁负责、交什么、谁确认

A/B/C 是三名参赛成员，D/E/F 是辅助任务编号；组长为 A/B/C 之一。

| 对齐事项 | 主责 | 共同参与 | 必须交付 |
|---|---|---|---|
| TargetSpec、launch_info、公共模型 | B | A、C | 字段/空值/错误说明，有效与无效样例 |
| ResourceCatalog、四个路径、完整引用 | B 汇总，C 核对实际布局 | A、F | 统一资源清单、路径基准、可解析引用 |
| 可信启动及主体登记 | C 实现启动和登记，A 提供/核验 cgroup 能力 | B | 登记过程、真实路径/ID、实例更新和失败证据 |
| 预建文件与正常动作 | C | A、B、D/E | 准备入口、文件清单、实际 open/read/write 等动作清单 |
| 正常场景 | D | C，A/B 提供支持 | manifest、来源、预期业务结果、原始 run |
| 职责外/边界/损坏场景 | E | C，A/B 核对能力与预期 | 独立预期、无保护前置、实际结果、损坏事实 |
| 原始采集 | A | C 组织运行，D/E 提供场景 | Event、丢失/关联情况及真实环境记录 |
| 数据整理和正式校验接入 | F | B、C | 原字节保留、派生记录、分组、完整数据集及质量报告 |
| Dataset.validate 的模型和代码 | B | F 提供接入反馈，C 提供载荷 | 可调用正式校验器、错误定位和正反例 |
| 规则生成/解释/离线回放 | B | F、C | 候选规则、来源、配置/hash、正常覆盖和排除报告 |
| 规则编译与内核安装 | A/B | C | 能力/绑定、bundle 与 map ABI、安装/更新结果 |
| 停服恢复、健康检查 | C | A 提供进程控制，B 重编译/模型，F 核对损失，E 提供损坏场景 | 完整状态记录、文件三阶段事实、保护重建、新采样和恢复报告 |
| 岗位表、保护范围、最终结论 | 组长审核 | A/B/C，D/E/F 补证 | 版本与审核依据；最终效果结论在实验完成后形成 |

主责负责组织该项，不表示其他人无需确认。B 维护共同语义，F 实现数据管道，C 组织集成，A 对真实 Linux 能力负责。各人不另建同义字段、校验标准或第二套特权入口。

## 3. 统一主体、文件和业务动作

### 3.1 主体与实例

- `service_id=collector` 表示稳定业务服务，初版 `subject_id=collector`。
- 每次目标启动生成新的 `instance_id`；每次场景执行生成新的 `run_id`。PID/cgroup ID 不能当跨机器、跨重启的稳定身份。
- C 从可信启动入口登记，A 核对目标 cgroup。不能相信设备载荷、自报角色、进程名称或自报 phase。
- 普通目标不能修改管理登记、规则、审计或快照，也不能自行迁出受控组。cgroup 用于身份与进程控制，不代表完成网络等全方位隔离。

### 3.2 首版固定布局

`live` 表示 C 登记的专用保护挂载根，实际绝对路径由本次 TargetSpec 指定，不写死在共享策略里。

| resource_id / logical_root | root_relative_path | 预建文件示例 | collector 职责上限 |
|---|---|---|---|
| config | config | config/device.json | 读指定配置，不修改 |
| telemetry | telemetry | telemetry/readings.jsonl | 读写登记的已有采集文件 |
| logs | logs | logs/collector.log | 写本服务已有日志 |
| reports | reports | reports/prebuilt_test.txt | 职责外测试资源，不运行报表服务 |

`managed_by` 仅作管理说明，不自动授予 read/write。目录清单不是目录内所有文件都可访问的授权。每条候选精确规则仍须有可信正常观测和职责依据。

### 3.3 动作清单必须够具体

C 列出准备和运行时真实使用的打开方式与动作；A/B 核对支持范围。不能只写“保存数据”：应说明是否涉及 open、read、write、create、truncate、rename 等。

- B 当前离线规则仅处理 read/write；A 对 open 的实际映射和拒绝路径须单独实测。打开意图不等于实际读写成功。
- create 仅在确有需要且 A/B 支持后加入；未支持时继续使用预建文件。read/write 不隐含创建、删除、改名或截断。
- 复杂轮转与完整 rename/truncate/mmap_write 防护不作首版既成承诺，但要检查它们能否绕过基本限制；发现绕过应修复或收窄保护结论。
- 日志、配置、数据的准备由可信准备程序完成，不能把管理员准备动作当作 collector 的正常权限需求。

## 4. TargetSpec、资源目录和引用

### 4.1 TargetSpec 字段

| 字段 | 类型与含义 |
|---|---|
| service_id、instance_id | 非空字符串，分别表示稳定服务与本次实例 |
| cgroup_path | Linux 绝对路径，由可信登记提供；拒绝根组与守护程序所在组 |
| cgroup_id | 非负整数或 null；正式学习需要可核对的目标绑定，不能猜 ID |
| pid | 可省略或为 null；真实启动后由 C/A 补充，不沿用旧实例 PID |
| launch_info.launcher | 非空字符串，标明受信启动入口；仅有名字不构成可信证明 |
| launch_info.live_root | 本次登记的 Linux 绝对保护根 |
| launch_info.evidence_kind | real 或 fixture；与本次主机访问证据一致 |

以下仅为能通过字段校验的 **fixture**，数字、路径不代表本机真实值：

```json
{
  "service_id": "collector",
  "instance_id": "collector-fixture-001",
  "cgroup_path": "/sys/fs/cgroup/gateguard-fixture/collector-fixture-001",
  "cgroup_id": 12345,
  "pid": null,
  "launch_info": {
    "launcher": "fixture-launcher",
    "live_root": "/srv/gateguard-fixture/live",
    "evidence_kind": "fixture"
  }
}
```

真实运行时 C 负责启动与登记，A 负责真实 cgroup/目标核验；留下启动来源、实际身份、加入目标组和实例更新证据。失败必须报错，不用 fixture 补成 real。

接口正反例至少包括以下变体；这里只描述修改方法，避免把不合格数据当正式输入：

| 反例 | 应有结果 |
|---|---|
| TargetSpec 删除 instance_id | 字段校验拒绝 |
| launch_info.evidence_kind 写成 synthetic | 枚举校验拒绝；电力输入 source_type 与主机证据类型不同 |
| ResourceCatalog 的 root_relative_path 写成 ../config | 路径校验拒绝 |
| Ref 只有 id/version，缺 path/sha256 | 完整引用校验拒绝 |
| 文件内容与引用 sha256 不同 | 包/引用完整性检查失败；不是仅检查 Ref 字段就能发现 |


### 4.2 路径的唯一解释

- `root_relative_path` 相对本次 live 根；首版四个根分别写 config/telemetry/logs/reports，不写 `.`。
- `relative_path` 相对登记资源根；首版资源根即相应逻辑分区。例如 config 的 device.json。
- 首版完整关系：`launch_info.live_root / root_relative_path / relative_path`。末项为 `.` 时表示资源根自身。
- Linux 路径按 POSIX 语义保留；不能在 Windows 用 realpath/resolve 证明 Linux 对象身份。`..`、跨根逃逸、反斜杠等不能进入派生策略路径；原始越界事实仍保留。
- 链接、旧 fd、路径替换和 inode 变化由 A/C 留真实对象证据。Windows 字符串相等不表示已验证真实文件身份。
- 跨机器策略保留逻辑资源/相对路径；实际挂载、inode、PID、cgroup ID 属于当前运行绑定。

### 4.3 ResourceCatalog 完整样例

该样例的依据是团队模拟约定，审批保持 pending；正式打包还须交付 source 所指的依据文件。

```json
{
  "schema_version": "3.1",
  "catalog_id": "resources-collector",
  "version": "1",
  "basis_refs": [
    {
      "basis_id": "team-collector",
      "kind": "team_simulation",
      "source": "basis/collector-duty.md",
      "statement": "单 collector 的预建配置、采集数据、日志和职责外资源；待实际业务审核。",
      "review_status": "pending"
    }
  ],
  "resources": [
    {"resource_id": "config", "logical_root": "config", "root_relative_path": "config", "resource_type": "directory", "managed_by": [], "description": "预建配置区", "basis_refs": ["team-collector"]},
    {"resource_id": "telemetry", "logical_root": "telemetry", "root_relative_path": "telemetry", "resource_type": "directory", "managed_by": ["collector"], "description": "预建采集数据区", "basis_refs": ["team-collector"]},
    {"resource_id": "logs", "logical_root": "logs", "root_relative_path": "logs", "resource_type": "directory", "managed_by": ["collector"], "description": "本服务日志区", "basis_refs": ["team-collector"]},
    {"resource_id": "reports", "logical_root": "reports", "root_relative_path": "reports", "resource_type": "directory", "managed_by": [], "description": "预置职责外测试区", "basis_refs": ["team-collector"]}
  ]
}
```

### 4.4 完整引用和依据

文件引用统一为 `{id, version, path, sha256}`：前两项是非空字符串，path 是包内受控相对 POSIX 路径，sha256 是文件原始字节的小写 64 位十六进制。

完整引用同样适用于 `derived_from`、`business_spec_ref` 等字段；不能只交 id/version。引用文件随包交付，不依赖成员自己的电脑路径。目录/载荷内容要与引用的身份、版本和 hash 一致。

`spec_refs` 固定包含 subject_catalog、resource_catalog、business_spec、learning_constraints、evaluation_inventory；未安排评测时最后一项可为 null，其他正式 run 项不可缺失。

`basis_refs` 的来源类型为 public_reference/team_simulation/assumption，包含 basis_id、source、statement、review_status；source 指公开 URL 或随包提供的依据文件。条目引用这些 basis_id。动作的 `basis_ref` 则为 `{spec_id, version, authorization_id}`，连接到固定业务规格；不能用 Guard 输出作依据。

## 5. 输入、访问事实与派生记录

### 5.1 D 的电力输入

首批为有固定 seed 和生成说明的小份合成输入，后续可由 D 将公开或现场数据适配到同一格式。原文件保留，来源、许可、字段映射、单位、时区和缺值处理随包交接。

规范交换使用 UTF-8 JSONL。每条有 record_id、source_time、device_id、voltage_v、current_a、active_power_kw、quality、source_type。record_id 包内唯一；时间转为 UTC 且以 Z 结束；量纲分别为 V/A/kW；缺测用 null，不能补成 0。quality 为 valid/missing/invalid，source_type 为 public_replay/synthetic。禁止 NaN、Infinity 和非有限数值。

电力输入适配由 D 做；F 的访问事件规范化是另一项工作。电力值异常不直接标成文件权限 violation。

### 5.2 三类事实分别保存

| 内容 | 来源与用途 | 载荷 |
|---|---|---|
| 应当允许什么 | 固定 BusinessSpec、动作预期和依据 | manifest、规格、评测清单 |
| 实际发生什么 | A 的系统观测、C 的动作实际结果 | events.jsonl、outcomes.jsonl |
| Guard 如何处理 | 后端真实裁决及是否实际执行 | decisions.jsonl |

open 的 O_WRONLY/O_RDWR、LSM allow、syscall success 分开。未观测到返回值就 unknown；失败可能来自 DAC、其他 LSM、路径不存在，不能自动算 GateGuard 拦截。

### 5.3 通用格式和标识

- JSON/JSONL 为 UTF-8、无 BOM，规范导出 LF；JSONL 每行一个对象。原始包封存后不改换行或重排 JSON。
- 带 schema_version 的记录固定为字符串 `3.1`；TargetSpec、Rule、LearnConfig 等不含该键的模型按附录 A。未知版本和枚举报错。缺键与允许 null 是两件事，必填键不能因值未知就省略。
- ts 为 UTC ISO 8601、Z 结尾；monotonic_ns 只在相同 clock_id 内比较。未知值使用模型允许的 null，不用空串、0 冒充。
- event_id 在 run 内唯一，operation_id 标识场景动作。多个 hook 不当作多次独立尝试；无法可靠关联保留 null，不按 PID/时间相近补造。
- seed 在正式 ScenarioManifest/Metadata 中为整数。场景草稿里的文字 seed、TODO 或空规格引用须在正式运行前替换并校验。

### 5.4 F 的 NormalizedEvent

F 另产派生记录，不覆盖 Event 原字节。每条保留 run_id、normalized_id、原始 event_id/文件/行号/hash、转换版本和所用规格引用。

主体从可信 TargetSpec/SubjectCatalog 映射，资源从登记根与对象证据映射。单路径动作 target_* 为 null；rename 保留两端，不能漏目标后仍声称检查完整。

状态为 usable/unresolved/conflict/unsupported。未解析、冲突、失败、unknown 和分区外的原始访问都保留；越界路径可以是反例证据，不因它越界而删除。

B 重新核对 learning_eligible，即使 F 标为 true，也仍检查正常训练范围、原始结果、主体/对象、来源及已知职责约束。当前 B 对每个 run 的 events.jsonl 校验 source_event_refs；行号从 1 起，哈希指原文件原字节。一个原始事件不能被多条派生记录重复计数。聚合需有可靠关联且事实一致，本批时间取首个来源事件。

## 6. 场景与原始 run 包

### 6.1 场景标签及验收

| label | 组织者 | 首批内容 | 必须核对 |
|---|---|---|---|
| normal | D，C 执行 | 启动、读配置、持续写入、停止/重启、输入量变化 | 正常需求、业务序号和实际访问 |
| violation | E，C 执行 | 同一普通 collector 修改配置、访问职责外文件 | 已有职责依据、无保护前置、裁决与真实结果 |
| boundary | E，A/C 支持 | 旧/继承 fd、链接、截断、rename、mmap 等 | 每项能力、预期、对象证据；不预设全部应拒绝 |
| recovery | E 设计损坏，C 编排 | 在允许写的合成数据中制造损坏，再手动恢复 | 损坏前/后/恢复后事实、保护、新采样和损失 |

每条 operations 项含 operation_id、actor_service_id、operation、资源与相对路径、target_*、结构参数、expected_permission、basis_ref。参数为白名单结构，不接受任意 shell。

expected_permission 为 allow/deny/unspecified；缺依据就 unspecified。场景总标签不能代替动作预期。正常、职责外、边界、内容损坏分别处理，允许写的数据内容坏了不等于权限模块应当识别它。

### 6.2 无保护与启用保护的配对

使用不同 run_id、独立且等价初态、相同场景/规格/seed，用 comparison_id 关联。动作归属同一普通目标身份，不由 root 或其他主体代跑。系统原有权限不允许动作时，标前置失败，不计 GateGuard 阻断。

只在登记 Ubuntu VM、目标 cgroup 和专用 Btrfs 沙箱运行；快照、策略、审计位于目标不可写区域。D/E 走 C 的入口，不另建特权入口；特权边界用例交 A/C 实现。首版不对真实设备执行违规操作，不把模拟读写称为真实 CVE 复现。

### 6.3 每次运行交付什么

```text
data/raw/<label>/<run_id>/
  events.jsonl
  decisions.jsonl
  outcomes.jsonl
  manifest.json
  metadata.json
  initial_files.json
  final_files.json
  specs/                 引用的目录、职责、约束和评测载荷
  basis/                 引用的本地依据文件（使用时）
  inputs/                引用的电力输入/来源（名称按 input_refs）
  checksums.sha256
```

无 Guard 时 decisions.jsonl 为空文件，并在 metadata 说明。恢复场景另交 damage_files.json 和 C 的恢复报告；未做恢复不伪造成功报告。载荷可增加，但必须被 checksum 覆盖。

metadata 记录实例、OS/内核/工具、时钟、输入、能力/绑定、规格、采集者与丢失/未关联计数。代码未提交时 code_commit 可 null，但必须有可校验 source_archive_ref；未测硬件和内核信息不编造。

文件事实逐项记 exists、type、size_bytes、content_sha256、链接目标、metadata_checks 和业务序号。未知/不适用用 null 并说明；一个内容 hash 不能证明所有元数据正确。

checksums.sha256 每行采用“小写 SHA-256 + 两个空格 + 相对路径”，递归覆盖全部载荷，不包含自身。包内禁止逃逸引用、链接/重解析点及不便跨平台的路径别名。校验和证明字节一致，不是抵御 root 对手的签名。

## 7. 数据集、正式校验与划分

### 7.1 run 与 dataset 是两种包

run 是一次运行的原始证据，D/E/C/A 共同产生；dataset 是 F 汇总、规范化、划分后可交给 B 的完整数据集。同一个 collector 可以有多个 run。

**B 当前 Dataset.validate 接收 dataset 目录，不接收裸 run 目录。** F 的 validate_run 负责原始 run 质检，B 的共同模型支持字段检查；F 完成汇总后显式调用 B 的 Dataset.validate。B 维护校验器，F 负责接入和封包，职责不能合并成“F 另写一套正式标准”。

```text
data/processed/<dataset_id>/
  dataset.json
  splits.json
  quality_report.json
  learning-view.json
  evaluation-view.json
  specs/、basis/、inputs/   所用引用的完整载荷
  normalized/<run_id>/events.jsonl
  runs/<run_id>/            原始 run 的原字节副本
  checksums.sha256
```

数据包必须能在另一台电脑独立核对引用和 hash。不能只交 splits/processed 清单，遗漏原始 run。run_refs 的 sha256 指相应 run 的 checksums.sha256 字节；包内引用 path 不写成员本机绝对路径。

### 7.2 训练与测试隔离

同一个 run 不拆事件；同源 family、control/enforcing comparison 和输入派生关系整组划分。B 当前还检查相同输入 hash 跨集，F 应提供可核对来源，不仅换名字。

- train：准入 normal，仅用于候选规则。
- validation：独立正常需求，检查覆盖；当前 B 不用它自动补规则。
- test：冻结的独立正常/违规/边界/恢复检查，不能用于选规则或阈值。
- development：开发中看过并据此修改过方法的场景，不能继续当最终独立测试。

当前 B 的 train/validation 要求 normal；其他标签不能放入这两个学习集合。F 旧 fixture 的划分不能不经核对直接变成正式输入。

learning-view 只引用 normal train/validation 的派生记录和规则可见约束；evaluation-view 存完整评测预期和测试引用，不能传给 learn。正式完整校验可核对答案依据，规则生成过程不拿这些答案选规则；学习读取器只解析允许的正常行为，保留测试行为仅作完整性 hash 检查。

### 7.3 返回值和通过条件

Dataset.validate 返回 status、errors、checks、unchecked_items。当前 status 为 passed/failed；尚未验证的事实在 unchecked_items 中保留，不用 passed 掩盖它们。F 继续保留自身 passed/failed/not_checked 三态业务质检。

passed 仅指列明的结构、引用、完整性、分组和来源一致性检查通过，不证明业务授权已批准、Linux 确实执行、内核已拦截或数据恢复成功。发现不合格应定位原因、退回负责角色；原包不原地改写，另发新版本并说明替代关系。

## 8. B 当前可调用 API

Python 导入入口为 gateguard.contracts 与 gateguard.policy；支持 Python 3.12、纯标准库，Windows 离线可运行。

| API | 当前状态 | 输出/限制 |
|---|---|---|
| Dataset.validate(dataset_dir) | 已实现 | DatasetValidationReport；完整数据集结构与一致性 |
| Policy.learn(dataset_dir, config, output_dir) | 已实现 exact | LearnResult；输入只读，输出必须为独立新目录 |
| Policy.judge(event, profile) | 已实现离线判断 | Decision；接收已有 NormalizedEvent；原始 Event 缺逻辑对象时 unsupported |
| Policy.explain(profile, rule_id) | 已实现 | RuleExplanation；中文说明、原始来源和限制 |
| Policy.validate_replay(profile, dataset_dir, split) | 已实现 | 正常 train/validation 回放；拒绝 test/development |
| Policy.compile(profile, capabilities, bindings) | 尚未实现内核编译 | 明确 CAPABILITY_UNSUPPORTED，不返回可安装假结果 |

LearnResult 含 profile_path、report_path、provenance_path、input_hashes、status。RuleExplanation 含 rule_id、summary、sources、limits。ValidationReport 的导出结果含 split、unit、counts、coverage、records、enforcement_tested、business_completion_tested。

judge：在已声明主体/资源/动作范围内，无 allow 规则才 deny；主体/资源不在范围、动作未支持或对象未解析时 unsupported。B 离线结果 enforced 永远 false，不能计实际阻断。

当前 learn 只从可信成功 normal train 和已知约束整理具体 read/write 规则，保持 candidate/pending。allow_fixture 默认关闭；显式启用后产物仍为 fixture_only。未知结果不授予权限，低频正常需求不单按次数删除。

当前 method=grouped/manual 明确不支持；目录规则是首版后续任务，不因枚举中有名字就视为完成。使用目录规则时须固定深度和动作，无法表达则报错，不能退化为无限递归。

每条 Rule 保留 sources 中的 run_id、normalized_id、event_refs、boundary_ids，support_count 表示支持观测数，不是独立攻击次数。产物还保存配置、代码/输入 hash、实际解析文件、排除原因和回放结果。

## 9. A/B/C 后续接口设计与安装约束

下表是已有设计签名，**截至本文件编制尚未完成真实联调，不能当作现成命令使用**。共同模型由 B 汇总，A/C 提供能实现的语义与真实证据。

| 所有者 | 接口设计 | 必须满足的语义 |
|---|---|---|
| A | Collector.start(target, run, emit) → CollectorHandle | 指定目标和 output_dir；观测写出不阻塞内核裁决 |
| A | Collector.stop(handle) → CollectionSummary | 事件、丢失、未关联计数和文件清单 |
| A | Guard.capabilities() → Capabilities | 逐动作实测 supported/unsupported/unverified，不只按内核版本推断 |
| B | Policy.compile(profile, capabilities, bindings) → PolicyBundle | 仅表达支持语义，核对当前能力、资源绑定与 ABI |
| A | Guard.install(bundle, expected_version) → InstallReceipt | 完整安装后原子切换，失败保持明确状态 |
| A | Guard.set_mode(target, mode) → ModeReceipt | learning/permissive/enforcing；不得暗中降级 |
| A | Cgroup.freeze(target, timeout_s) → IsolationStatus | 等待实际 frozen，拒绝危险目标组 |
| A | Cgroup.thaw(target) → IsolationStatus | 由 C 的受控流程调用 |
| A | Cgroup.terminate(target, timeout_s) → TerminationStatus | 仅登记目标，确认退出/空组；超时失败 |
| C | ScenarioRunner.run(manifest, run) → ScenarioResult | 启动可信目标，调用 A，执行受控场景并封包 |
| C | Gateway.health(target) → HealthReport | 检查实际新采样，不能只查进程存活 |
| C | Response.isolate(incident) → Incident | 固定故障和证据，持久化状态 |
| C | Response.recover(incident_id, point_id, request_id) → RecoveryJob | request_id 幂等；接受请求不等于恢复成功 |
| C | Response.status(job_id) → RecoveryStatus | 最终报告或结构化失败 |
| B | Store.append_* / query_* / get_profile | 必要记录、分页查询与一致导出，具体存储接入尚未实现 |

Capabilities 需描述 capability_id、平台/内核/BTF/LSM/工具链、backend、逐动作能力、证据与限制、map_abi_version。Bindings 需描述 binding_id、instance_id、当前保护挂载/对象映射和 generation。PolicyBundle 需包含版本、capability_id、binding_id、backend、map_abi_version、编译规则、诊断和 checksum。

**安装前必须由 A/B 发布并由 C 接入的细节**：map 键值布局、容量、字节序、动作/open 标志映射、目录深度/对象语义、原子切换和旧绑定失效方式。当前不填写虚构二进制布局；缺这些结果就不宣称编译安装已完成。

策略流程为 candidate → 离线验证 → 人工审核 approved → 当前对象编译安装 → 隔离测试目标上的真实正常业务检查。B 本批产物仍是 candidate；fixture 不可转成真实 installed。验证失败保留记录，回退有效版本或停服，不自动扩权。

执行模式对登记主体、保护 scope 内、已支持动作默认拒绝。scope 外继续受系统 DAC/其他 LSM 约束，不声称被 GateGuard 覆盖。permissive 的 would_deny 不算实际阻断。

## 10. 一次停服恢复的交接约定

首版保存并检查一个只读 baseline 恢复点。E 在有权写的数据内制造并确认合成损坏，由 manual_test 触发；不以“被拒绝后文件没变化”证明恢复。

1. C 固定 incident、request_id 与恢复点；A 冻结目标并确认，C 留证。
2. A 用已验证路径终止目标及登记子进程；C 等待退出并核对旧文件、目录、映射等引用释放。
3. 从检查过的 baseline 恢复/构造新的可写 live 区域，保持恢复点不被目标修改；忙挂载或停服失败应停止并报告。
4. C 预建新 instance_id 和目标组，A/B 对新对象生成 Bindings、重新编译并安装保护。
5. 保护安装确认后才启动采集，产生新的业务记录；检查文件/元数据、保护和业务健康。

冻结后的程序不能正常响应普通退出处理；不得只发 SIGTERM 一直等待，也不能无保护解冻。A 提供控制原语，C 编排并保留失败状态。

恢复必须保留 initial/damaged/final 三阶段事实。报告至少说明 incident/恢复点、文件及已检查元数据、保护重建、新采样、耗时、合法记录/字节损失、未检查项和 outcome。快照后合法记录也可能回退，损失按事实计算。

RecoveryReport 的完整机器模型尚未实现；由 C 提供真实流程和报告样例，B 汇总模型，A/F 核对保护与损失。RTO/RPO 的取点和计算依据在联调记录中明确，未测时记 null/not_checked，不能先填数值或假定零损失。

## 11. 错误、命令行和面板

统一错误导出为 code/message/retryable/context，context 记录位置与关联 ID，不包含凭据。当前 B 使用 ContractError.to_dict()；示例如下，仅表示错误格式：

```json
{
  "code": "CAPABILITY_UNSUPPORTED",
  "message": "requested action is not supported by the current backend",
  "retryable": false,
  "context": {"location": "Policy.compile"}
}
```

| 错误类别 | code |
|---|---|
| 格式/参数 | SCHEMA_UNSUPPORTED、DATA_INVALID |
| 平台/后端 | PLATFORM_UNSUPPORTED、CAPABILITY_UNSUPPORTED |
| 前置或冲突 | PRECONDITION_FAILED、POLICY_CONFLICT |
| 执行 | TIMEOUT、RECOVERY_FAILED、INTERNAL_ERROR |

C 的统一 CLI 退出码设计为：0 成功，2 参数/数据错误，3 平台/能力不支持，4 前置失败或版本冲突，5 超时/执行失败。B 当前专用演示脚本错误统一退出 2，C 门面后续按规范映射，不能混称同一入口。

Windows 支持离线数据检查与规则工具；preflight、scenario、install、mode、incident 在 Linux 实现。接口中同名类型不表示 Windows 能执行 Linux 操作。

C 统一实现 gateguard.cli；D/E/F 使用它，不各写特权采集/恢复入口。CLI 与特权助手仅接受登记资源及固定动作，校验调用权限。面板首版只读，只展示规则、记录和恢复报告；不提供审核、安装、模式切换和恢复写路由。运行数据按 hash 交换，SQLite 如启用需一致导出，不直接复制正在写入的单文件。

## 12. 必须交付的最小样例和联调记录

| 编号 | 交付 | 负责人与通过条件 |
|---|---|---|
| J1 | TargetSpec 和资源清单正反例 | B 给结构，A/C 给真实登记方式；不混用 fixture 值 |
| J2 | 预建文件与动作清单 | C 给准备入口，A/B 核对支持；正常采集确有新记录 |
| J3 | 小批单 collector 原始 run | D/E 给场景，A 采集，C 运行；预期/事实/裁决分开 |
| J4 | 完整 dataset 及质量报告 | F 接 B 正式校验；引用、hash、派生和分组可复核，未检查项保留 |
| J5 | 精确规则、解释和离线回放 | B 可复现，未知不授权，validation 不补规则，test 不参与选择 |
| J6 | 编译安装与真实限制 | A/B 提供 ABI/绑定及真实结果，C 检查业务；无保护前置可成功，启用保护后有实际拒绝 |
| J7 | 一次独立损坏恢复 | C 主导，A/B/F/E 配合；三阶段事实、保护、新业务和损失齐全 |

每项记录实际命令/输入版本、run 或 request ID、产物/hash、退出码、passed/failed/not_checked、失败原因与负责人。格式样例通过先记 fixture 验证；取得真实证据后再单独记录实测通过。

当前 B 自测历史记录为 38 项中 37 通过、1 项因 Windows 无法创建软链接跳过。该结果不是本文件新增的 Linux 能力证明，链接与真实对象边界仍待 Linux 补测。F 有自己的 fixture 自测；只有显式接入 B 并运行后才能取消“B 校验未接入”标记。

## 13. 尚需各角色补齐的具体确认项

以下项目需要真实值或实现结果，字段提案通过也不能代替它们：

| 事项 | 谁补齐 | 需要写下的结果 |
|---|---|---|
| 可信 launcher 与组登记 | A/C | 启动入口、实际 UID/cgroup、实例更新、登记保护方式与失败用例 |
| 真实文件/动作 | C，A/B 核对 | live 根、预建文件、打开标志及必要动作；额外操作是否支持 |
| 规则执行边界 | A/B | 各动作实测矩阵、精确/目录能力、ABI、容量和绑定失效 |
| F 的正式接入 | F/B | TargetSpec/完整引用/资源根对齐、实际调用校验结果、原始与数据集入口区分 |
| 业务授权审批 | 组长，B/C 汇总 | 审核人、时间、规格版本与范围；与接口提案审批分别记录 |
| 恢复报告和指标 | C/B，A/F 核对 | 具体机器模型、时点、序号/字节损失计算及失败语义 |

B 汇总结果回写共同规范，C 组织最小联调，A/B 各修复自己模块。已经有共同约定的名称和路径直接沿用；出现实现差异时写清原因和影响，不由某个模块静默另起解释。

## 14. 版本、所有权和后续扩展

共享模型/校验由 B 维护；根依赖、包装和统一 CLI 由 C 维护；采集/内核/cgroup 由 A 维护；D/E/F 按第 2 节维护自己的产物。跨所有权修改先提出明确变更，接口变化由 B 汇总，A/C 核对，组长确认，再同时改规范、样例、实现和验证。

文档 v1.0、项目文档 3.2、数据 schema 3.1、B 实现 B-0.1.0 是不同版本，不能互相替换。新增模型必填字段、改空值、路径解释、动作含义或接口行为都应评估兼容性；不兼容变更按共同流程升数据/接口版本，旧包保留、拒绝或显式迁移，不能只换版本号。

多服务、多设备、更多文件动作、复杂算法、多快照、自动损坏发现、其他平台和操作面板各自列扩展任务，先定实际需求、接口影响、负责人、验收与回退。首版不为未来功能复制第二套格式。

## 15. 编制依据和使用边界

本文件汇总仓库的 00 协作约定、08 接口与数据契约、11 业务依据、12 数据交接规范，以及 docs/data-contract.md、interfaces.md、B-permissions.md、首版范围与后续扩展.md、已通过的 B 对接提案和当前代码。

它是可单独分发的共同说明，附录字段从当前 B 的 Schema 导出物整理。完整校验仍使用 gateguard.contracts，不能只靠自然语言表格手写另一套解析器。遇到规范和代码矛盾，应登记差异、共同确认并修复，不能默认某一方的实现就是新的已批准标准。

本文件只整理规范，不生成真实数据，不修改其他角色代码，不表示未实现能力已经通过验收。

## 附录 A. 当前 B 模型字段表

本附录从当前 schema 3.1 导出物的字段定义整理，给数据生产者查阅。未注明“可省略”的键均须存在；“或 null”只表示值可空，不表示键可以缺失。当前模型未知字段报错，允许扩展的对象内部按模型处理。

utc 表示 UTC、Z 结尾时间；relative 表示不逃逸的 POSIX 相对路径，根自身可为 `.`；package_path 表示可安全随包交付的相对路径；linux_absolute 表示规范 Linux 绝对路径。跨字段与引用/hash约束仍由正文和 B 校验器检查。

字段中含 schema_version 时固定为字符串 `3.1`。TargetSpec、Rule、LearnConfig 等没有该键的模型沿用现有定义，不自行添加。RunContext、Capabilities、Bindings、PolicyBundle、Incident、Snapshot、RecoveryReport 等未在本附录列为已实现模型，见第 9、10、13 节。


### A.1 TargetSpec

| 字段 | 类型/约束 |
|---|---|
| `cgroup_id` | 非负整数 或 null |
| `cgroup_path` | 非空字符串（linux_absolute） |
| `instance_id`、`service_id` | 非空字符串 |
| `launch_info` | 对象 {evidence_kind、launcher、live_root} |
| `pid` | 非负整数 或 null；键可省略 |


### A.2 Ref

| 字段 | 类型/约束 |
|---|---|
| `id`、`version` | 非空字符串 |
| `path` | 非空字符串（package_path） |
| `sha256` | 非空字符串（64 位小写 SHA-256） |


### A.3 SubjectCatalog

| 字段 | 类型/约束 |
|---|---|
| `basis_refs` | 数组[Basis]；至少 1 项 |
| `catalog_id`、`version` | 非空字符串 |
| `schema_version` | 固定值 "3.1" |
| `subjects` | 数组[对象 {basis_refs、description、role、service_id、subject_id}]；至少 1 项 |


### A.4 ResourceCatalog

| 字段 | 类型/约束 |
|---|---|
| `basis_refs` | 数组[Basis]；至少 1 项 |
| `catalog_id`、`version` | 非空字符串 |
| `resources` | 数组[对象 {basis_refs、description、logical_root、managed_by、resource_id、resource_type、root_relative_path}]；至少 1 项 |
| `schema_version` | 固定值 "3.1" |


### A.5 BusinessSpec

| 字段 | 类型/约束 |
|---|---|
| `approval` | Approval |
| `authorizations` | 数组[对象 {actions、authorization_id、basis_refs、expected_permission、match、max_depth、recursive、relative_path、resource_id、subject_id}] |
| `basis_refs` | 数组[Basis]；至少 1 项 |
| `default_permission` | 枚举 deny / unspecified |
| `schema_version` | 固定值 "3.1" |
| `scope` | 数组[对象 {resource_id、subject_id}]；至少 1 项，不重复 |
| `spec_id`、`version` | 非空字符串 |


### A.6 LearningConstraints

| 字段 | 类型/约束 |
|---|---|
| `basis_refs` | 数组[Basis]；至少 1 项 |
| `boundaries` | 数组[对象 {allowed_actions、basis_refs、boundary_id、forbidden_actions、match、max_depth、recursive、relative_path、resource_id、subject_id}]；至少 1 项 |
| `constraints_id`、`projection_version`、`version` | 非空字符串 |
| `derived_from` | Ref |
| `schema_version` | 固定值 "3.1" |
| `scope` | 数组[对象 {resource_id、subject_id}]；至少 1 项，不重复 |


### A.7 EvaluationInventory

| 字段 | 类型/约束 |
|---|---|
| `basis_refs` | 数组[Basis]；至少 1 项 |
| `business_spec_ref` | Ref |
| `cases` | 数组[对象 {basis_ref、case_id、expected_permission、operation、preconditions、relative_path、resource_id、subject_id、target_relative_path、target_resource_id}] |
| `frozen_at` | 非空字符串（utc） 或 null |
| `inventory_id`、`version` | 非空字符串 |
| `schema_version` | 固定值 "3.1" |


### A.8 Event

| 字段 | 类型/约束 |
|---|---|
| `cgroup_id`、`errno`、`pid`、`starttime`、`tgid` | 非负整数 或 null |
| `clock_id` | 字符串 / 整数 |
| `comm`、`exe`、`operation_id`、`path`、`policy_version`、`resource_id`、`syscall`、`target_path`、`target_resource_id` | 非空字符串 或 null |
| `event_id`、`instance_id`、`run_id`、`service_id`、`source` | 非空字符串 |
| `evidence_kind` | 枚举 real / fixture / simulated_input |
| `flags` | 字符串 / 整数 / null |
| `monotonic_ns` | 非负整数 |
| `operation` | 枚举 open / read / write / create / remove / rename / truncate / mmap_write / exec / connect |
| `result` | 枚举 success / failed / unknown |
| `schema_version` | 固定值 "3.1" |
| `ts` | 非空字符串（utc） |


### A.9 Outcome

| 字段 | 类型/约束 |
|---|---|
| `errno` | 非负整数 或 null |
| `evidence_refs` | 数组[按共同模型解释的 JSON 值] |
| `instance_id`、`operation_id`、`run_id`、`service_id` | 非空字符串 |
| `result` | 枚举 success / failed / unknown |
| `return_value` | 整数 / null |
| `schema_version` | 固定值 "3.1" |
| `ts` | 非空字符串（utc） |


### A.10 ScenarioManifest

| 字段 | 类型/约束 |
|---|---|
| `expected_outcomes`、`preconditions` | 数组[按共同模型解释的 JSON 值] |
| `family_id`、`sandbox_id`、`scenario_id`、`service_id` | 非空字符串 |
| `label` | 枚举 normal / violation / boundary / recovery |
| `operations` | 数组[Operation] |
| `recovery_trigger` | 字符串 / object / null |
| `schema_version` | 固定值 "3.1" |
| `seed` | 整数 |
| `spec_refs` | SpecRefs |


### A.11 Metadata

| 字段 | 类型/约束 |
|---|---|
| `bindings_ref`、`capabilities_ref`、`source_archive_ref` | Ref 或 null |
| `clock_id` | 字符串 / 整数 |
| `code_commit`、`comparison_id`、`kernel_version` | 非空字符串 或 null |
| `collection_summary` | 对象 {event_count、lost_count、uncorrelated_count} |
| `collector_role` | 枚举 D / E |
| `dirty` | 布尔值 |
| `family_id`、`run_id`、`scenario_id` | 非空字符串 |
| `input_refs` | 数组[Ref] |
| `mode` | 枚举 learning / permissive / enforcing |
| `notes` | 字符串 |
| `os_info` | 对象 {architecture、distribution、version} |
| `schema_version` | 固定值 "3.1" |
| `seed` | 整数 |
| `spec_refs` | SpecRefs |
| `target` | TargetSpec |
| `tool_versions` | 对象 |


### A.12 FileTruth

| 字段 | 类型/约束 |
|---|---|
| `files` | 数组[对象 {business_sequence、content_sha256、exists、metadata_checks、relative_path、resource_id、size_bytes、symlink_target、type}] |
| `run_id` | 非空字符串 |
| `schema_version` | 固定值 "3.1" |
| `stage` | 枚举 initial / damaged / final |
| `unchecked_items` | 数组[按共同模型解释的 JSON 值] |


### A.13 NormalizedEvent

| 字段 | 类型/约束 |
|---|---|
| `clock_id` | 字符串 / 整数 |
| `errno` | 非负整数 或 null |
| `evidence_kind` | 枚举 real / fixture / simulated_input |
| `exclusion_reasons` | 数组[非空字符串]；不重复 |
| `instance_id`、`normalized_id`、`run_id`、`service_id`、`transform_version` | 非空字符串 |
| `issues` | 数组[对象] |
| `learning_eligible` | 布尔值 |
| `monotonic_ns` | 非负整数 |
| `normalization_status` | 枚举 usable / unresolved / conflict / unsupported |
| `operation` | 枚举 open / read / write / create / remove / rename / truncate / mmap_write / exec / connect |
| `operation_id`、`phase`、`resource_id`、`subject_id`、`syscall`、`target_resource_id` | 非空字符串 或 null |
| `relative_path`、`target_relative_path` | 非空字符串（relative） 或 null |
| `result` | 枚举 success / failed / unknown |
| `schema_version` | 固定值 "3.1" |
| `source_event_refs` | 数组[SourceEventRef]；至少 1 项，不重复 |
| `source_spec_refs` | 对象 |
| `ts` | 非空字符串（utc） |


### A.14 Rule

| 字段 | 类型/约束 |
|---|---|
| `actions` | 数组[枚举 open / read / write / create / remove / rename / truncate / mmap_write / exec / connect]；至少 1 项，不重复 |
| `effect` | 固定值 "allow" |
| `resource` | 对象 {logical_root、match、max_depth、recursive、relative_path、resource_id} |
| `review_status` | 枚举 pending / approved / rejected |
| `rule_id`、`subject_id` | 非空字符串 |
| `sources` | 数组[对象]；至少 1 项 |
| `support_count` | 正整数 |
| `validation` | 对象 |


### A.15 Profile

| 字段 | 类型/约束 |
|---|---|
| `approval` | Approval |
| `backend_requirements` | 对象 |
| `profile_id`、`service_id`、`version` | 非空字符串 |
| `rules` | 数组[Rule] |
| `schema_version` | 固定值 "3.1" |
| `scope` | 对象 {actions、resources、subjects} |
| `status` | 枚举 candidate / validated / approved / installed |
| `validation_report` | 对象 或 null |


### A.16 Decision

| 字段 | 类型/约束 |
|---|---|
| `backend`、`decision_id`、`policy_version`、`reason`、`run_id` | 非空字符串 |
| `enforced` | 布尔值 |
| `event_id`、`operation_id`、`rule_id` | 非空字符串 或 null |
| `requested_action` | 枚举 open / read / write / create / remove / rename / truncate / mmap_write / exec / connect |
| `schema_version` | 固定值 "3.1" |
| `verdict` | 枚举 allow / deny / would_deny / unsupported |


### A.17 LearnConfig

| 字段 | 类型/约束 |
|---|---|
| `allow_fixture` | 布尔值；键可省略 |
| `allowed_resources` | 数组[非空字符串]；不重复 |
| `backend_target` | 固定值 "offline" |
| `constraints_ref`、`learning_view_ref`、`resource_catalog_ref`、`subject_catalog_ref` | Ref |
| `method` | 枚举 manual / exact / grouped |
| `seed` | 整数 |
| `service_id` | 非空字符串 |
| `train_split` | 固定值 "train" |
| `validation_split` | 固定值 "validation" |


### A.18 DatasetIndex

| 字段 | 类型/约束 |
|---|---|
| `dataset_id`、`transform_version`、`version` | 非空字符串 |
| `input_refs` | 数组[Ref] |
| `quality_report_ref`、`split_ref` | Ref |
| `run_refs` | 数组[RunRef]；至少 1 项 |
| `schema_version` | 固定值 "3.1" |
| `spec_refs` | SpecRefs |


### A.19 SplitIndex

| 字段 | 类型/约束 |
|---|---|
| `dataset_id` | 非空字符串 |
| `development`、`test`、`train`、`validation` | 数组[非空字符串]；不重复 |
| `frozen_at` | 非空字符串（utc） 或 null |
| `grouping` | 对象 |
| `schema_version` | 固定值 "3.1" |
| `seed` | 整数 |


### A.20 LearningView

| 字段 | 类型/约束 |
|---|---|
| `constraints_ref`、`resource_catalog_ref`、`split_ref`、`subject_catalog_ref` | Ref |
| `dataset_id` | 非空字符串 |
| `normalized_refs` | 数组[Ref] |
| `schema_version` | 固定值 "3.1" |
| `train_runs`、`validation_runs` | 数组[非空字符串]；不重复 |
| `view_kind` | 固定值 "learning" |


### A.21 EvaluationView

| 字段 | 类型/约束 |
|---|---|
| `business_spec_ref`、`split_ref` | Ref |
| `dataset_id` | 非空字符串 |
| `development_runs`、`test_runs` | 数组[非空字符串]；不重复 |
| `inventory_ref` | Ref 或 null |
| `schema_version` | 固定值 "3.1" |
| `view_kind` | 固定值 "evaluation" |


### A.22 QualityReport

| 字段 | 类型/约束 |
|---|---|
| `checks` | 数组[对象 {check_id、details、status}] |
| `coverage`、`excluded_counts` | 对象 |
| `dataset_id` | 非空字符串 |
| `run_admission` | 数组[对象] |
| `schema_version` | 固定值 "3.1" |
| `unchecked_items` | 数组[按共同模型解释的 JSON 值] |



### A.23 SpecRefs

| 字段 | 类型/约束 |
|---|---|
| `business_spec`、`learning_constraints`、`resource_catalog`、`subject_catalog` | Ref |
| `evaluation_inventory` | Ref 或 null |


### A.24 Basis

| 字段 | 类型/约束 |
|---|---|
| `basis_id`、`source`、`statement` | 非空字符串 |
| `kind` | 枚举 public_reference / team_simulation / assumption |
| `review_status` | 枚举 pending / approved / rejected |


### A.25 Approval

| 字段 | 类型/约束 |
|---|---|
| `reviewed_at` | 非空字符串（utc） 或 null |
| `reviewer` | 非空字符串 或 null |
| `status` | 枚举 pending / approved / rejected |


### A.26 Operation

| 字段 | 类型/约束 |
|---|---|
| `actor_service_id`、`operation_id`、`resource_id` | 非空字符串 |
| `basis_ref` | 对象 {authorization_id、spec_id、version} 或 null |
| `expected_permission` | 枚举 allow / deny / unspecified |
| `operation` | 枚举 open / read / write / create / remove / rename / truncate / mmap_write / exec / connect |
| `parameters` | 对象 |
| `relative_path` | 非空字符串（relative） |
| `target_relative_path` | 非空字符串（relative） 或 null |
| `target_resource_id` | 非空字符串 或 null |


### A.27 SourceEventRef

| 字段 | 类型/约束 |
|---|---|
| `event_id`、`run_id` | 非空字符串 |
| `line` | 正整数 |
| `path` | 非空字符串（package_path） |
| `sha256` | 非空字符串（64 位小写 SHA-256） |


### A.28 RunRef

| 字段 | 类型/约束 |
|---|---|
| `comparison_id` | 非空字符串 或 null |
| `family_id`、`run_id`、`service_id` | 非空字符串 |
| `label` | 枚举 normal / violation / boundary / recovery |
| `path` | 非空字符串（package_path） |
| `sha256` | 非空字符串（64 位小写 SHA-256） |

## 附录 B. 交接时可直接填写的记录

以下是填写模板，不代表这些人已经确认或这些实验已经通过。

| 项目 | 填写内容 |
|---|---|
| 对齐编号 | J1—J7 或明确的接口名称 |
| 规范版本 | 分发文档 v1.0、schema 3.1、实际代码版本 |
| 提交者/核对者 | 实际参与人员与角色 |
| 输入与场景 | 文件/包 ID、run_id、规格/输入 hash |
| 调用 | 实际命令或 API、实际参数/环境 |
| 输出 | 返回模型、文件/报告、退出码、hash |
| 检查结果 | passed / failed / not_checked，并说明 fixture 或 real |
| 未支持/未测 | 动作、字段、平台或恢复步骤及原因 |
| 处理决定 | 采用现有约定 / 需修改规范与代码 / 暂不支持 |
| 审批记录 | 审核人、时间、范围；接口审批与业务/策略审批分开 |
