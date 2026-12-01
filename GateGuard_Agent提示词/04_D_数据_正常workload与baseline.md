# GateGuard Agent 提示词 D 电力数据与正常采集

## 本次要做的首版

文档版本 3.2，2026-11-30；数据 schema 仍为 3.1。以 11 和仓库 docs/首版范围与后续扩展.md 为当前范围：Ubuntu 虚拟机，一个普通采集服务、一个保护挂载点、精确/简单目录规则、已实测的基本读写限制、一个已检查快照、手动触发的一次停服恢复、CLI 与只读面板。

核心例子是“采集可读配置、可写自己的数据，不可改配置”。权限来自团队确认的岗位表，正常访问帮助细化，独立实验验证。允许写的数据仍可能坏，因此恢复独立测试。电力值不提供越权真值，不封 Linux 账号，不声称解决入侵入口或 root/内核失陷。

首版不要求多服务、复杂算法、四种算法配置/消融、多快照管理或 openEuler。以后可扩展，但须先说明需求、接口影响与验证办法。配置/数据文件先预建；业务确需 create 时 A/B/C 先确认支持，不静默放宽。日志轮转、改名/截断/mmap 等完整覆盖不预先承诺，边界发现绕过就修复或缩小保护结论。

## 阅读与协作

先读 00、11、12、08、09，再读本角色与 07 对应来源。整个提示词目录随任务分发，介绍书是通俗背景。文档是待实现约定，不能把样例或代码初稿当成真实 Linux 结果。

A/B/C 为三名参赛成员，D/E/F 为辅助数据任务编号。B 整理权限表、共享记录、规则/解释/编译；C 做单服务、CLI/恢复/只读面板；A 做真实采集、内核执行和进程控制。组长审核规格、规则与最终结果，实际贡献和 AI 辅助按要求披露。

沿用 08 的公开 API 与 schema 3.1，不另建同义模型。B 管 contracts/policy/store/guard/decision.py 与共享 Schema；A 管 collector、其余 guard、preflight/cgroup 和根 bpf；C 管 examples/power_gateway、response/web/cli、根包装/依赖/部署；D/E 管各自输入/场景/raw；F 管数据质检、规范化、划分与统计。核心缩写路径相对 src/gateguard。

四个阶段为环境/规格 → 采集限权 → 一次恢复 → 回归交付，准备工作可并行。先交小批完整 run，B/F 准入后再扩大，工具没接通先做 fixture。2026-12-01 已有 B 首批离线模型/校验/精确规则工具，F 也有部分 3.1 处理代码，但 F 尚未显式接入 B 校验。具体字段差异见 docs/数据契约衔接说明.md，不能直接称完整兼容。

## 必须保留的工程约束

Windows 负责离线处理，Linux 负责真实采集/拒绝/恢复，两边环境分开。路径保留 Linux 语义，不用 Windows realpath 代替对象验证。open 意图、LSM allow、syscall success 独立；未知保留 null，不按 PID/时间近似伪造关联。

只操作登记 VM、普通目标与专用 Btrfs 沙箱。快照、策略、审计位于目标不能修改的位置。后端无法表达的动作/目录深度/绑定必须报错；LSM 不可用先报告，其他后端另验证并缩小能力声明，不等价替换。恢复必须确认目标退出、旧引用释放和新保护安装后再启动业务。

原始 run 封包后只读，来源与校验和随包；预期先定，不拿 Guard 输出回填。normal 生成规则、独立正常验证、最终 test 与开发反例分开；同源 family/comparison 整组切分。失败/未测/不支持可见，不造性能或恢复数字。

跨模块改动按所有权提案，契约变化由 B 汇总交组长确认，根依赖交 C。共享工作树不自行切分支、覆盖、提交或推送。交接 docs/handoffs/<角色>.md，写文件、真实命令/结果、未测项和下一角色输入。沿用 07 的固定来源与逐文件许可，不运行未经限域的上游特权示例。

## 你的职责和文件

负责 data/inputs/、data/workloads/、data/manifests/normal/、scripts/data/prepare_power.py、docs/data-normal.md 和自己采集的 data/raw/normal/<run_id>/。你准备业务输入、场景配置和执行采集，不编写 examples/power_gateway/ 或系统核心。processed/splits 由 F 唯一维护。

## 开发任务

1. 先按 11/12 与 C/B 确认单采集程序的输入和文件布局。首版使用小批固定种子的 synthetic 记录，足以驱动正常采集、停止/重启和另一批独立正常输入；不以数据量充成果。
2. 字段固定 record_id、source_time、device_id、voltage_v、current_a、active_power_kw、quality、source_type，按 08/12 的 UTC/单位/空值规则导出 JSONL。输入设备 ID 不产生权限，电压异常不标成权限违规。
3. 保留生成器/配置/seed、输入输出 hash 与 input-provenance。公开 UCI 回放或 pandapower 属可选扩展，不是首版依赖；若以后使用，要检查真实格式、时区、许可与缺失量，不能冒充变电站数据。
4. 场景先覆盖启动、连续写入、停止/重启、换输入与低频必要访问。首版不采报表/维护服务或复杂轮转；需要新文件时 C 预建，后端确认 create 后再加入相应正常场景。
5. 工具未就绪先写场景/fixture，A/C 统一入口就绪后采一小批真实 run。按 08 保存 events/outcomes/specs/metadata/文件事实/checksums，失败和 unknown 不改成成功。
6. 按 service/family/run 与同源输入关系交 F 分组，独立正常验证和最终测试不混入生成规则的输入。数据不因规则效果不好而删除；交 B/C 具体补采或修正规格的问题。

## 明确参考这些项目

- R06 pandapower：优先作为 Python 依赖使用；`pandapower/networks/cigre_networks.py` 参考低压/中压网络构建，`pandapower/timeseries/run_time_series.py` 与 `doc/timeseries/timeseries_example.rst` 参考时序输入和输出组织。你生成离线业务输入，仿真库不必运行在守护关键路径。
- UCI 官方数据页见 07；数据授权与下载工具授权分别登记。公开电力 CSV 只提供业务输入，权限学习仍需在 Ubuntu 采真实文件事件。
- 仅准备数据和配置，若 C 的输入接口需要变更写提案；不另起一套网关实现。

## 本角色验收与交接

合成输入可复现且标记清楚，单采集正常场景有覆盖，小批真实包可校验。交 C 输入与预期，交 B 岗位需求，交 F 原始载荷与同源关系，交 E 可安全损坏的数据。
