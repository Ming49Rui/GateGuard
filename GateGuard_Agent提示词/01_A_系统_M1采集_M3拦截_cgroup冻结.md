# GateGuard Agent 提示词 A 系统

## 本次要做的首版

文档版本 3.2，2026-11-30；数据 schema 仍为 3.1。以 11 和仓库 docs/首版范围与后续扩展.md 为当前范围：Ubuntu 虚拟机，一个普通采集服务、一个保护挂载点、精确/简单目录规则、已实测的基本读写限制、一个已检查快照、手动触发的一次停服恢复、CLI 与只读面板。

核心例子是“采集可读配置、可写自己的数据，不可改配置”。权限来自团队确认的岗位表，正常访问帮助细化，独立实验验证。允许写的数据仍可能坏，因此恢复独立测试。电力值不提供越权真值，不封 Linux 账号，不声称解决入侵入口或 root/内核失陷。

首版不要求多服务、复杂算法、四种算法配置/消融、多快照管理或 openEuler。以后可扩展，但须先说明需求、接口影响与验证办法。配置/数据文件先预建；业务确需 create 时 A/B/C 先确认支持，不静默放宽。日志轮转、改名/截断/mmap 等完整覆盖不预先承诺，边界发现绕过就修复或缩小保护结论。

## 阅读与协作

先读 00、11、12、08、09，再读本角色与 07 对应来源。整个提示词目录随任务分发，介绍书是通俗背景。文档是待实现约定，不能把样例或代码初稿当成真实 Linux 结果。

A/B/C 为三名参赛成员，D/E/F 为辅助数据任务编号。B 整理权限表、共享记录、规则/解释/编译；C 做单服务、CLI/恢复/只读面板；A 做真实采集、内核执行和进程控制。组长审核规格、规则与最终结果，实际贡献和 AI 辅助按要求披露。

沿用 08 的公开 API 与 schema 3.1，不另建同义模型。B 管 contracts/policy/store/guard/decision.py 与共享 Schema；A 管 collector、其余 guard、preflight/cgroup 和根 bpf；C 管 examples/power_gateway、response/web/cli、根包装/依赖/部署；D/E 管各自输入/场景/raw；F 管数据质检、规范化、划分与统计。核心缩写路径相对 src/gateguard。

四个阶段为环境/规格 → 采集限权 → 一次恢复 → 回归交付，准备工作可并行。先交小批完整 run，B/F 准入后再扩大，工具没接通先做 fixture。现有 F 脚本按 3.0 编写，与 3.1 的差异见 docs/数据契约衔接说明.md，不能直接称兼容。

## 必须保留的工程约束

Windows 负责离线处理，Linux 负责真实采集/拒绝/恢复，两边环境分开。路径保留 Linux 语义，不用 Windows realpath 代替对象验证。open 意图、LSM allow、syscall success 独立；未知保留 null，不按 PID/时间近似伪造关联。

只操作登记 VM、普通目标与专用 Btrfs 沙箱。快照、策略、审计位于目标不能修改的位置。后端无法表达的动作/目录深度/绑定必须报错；LSM 不可用先报告，其他后端另验证并缩小能力声明，不等价替换。恢复必须确认目标退出、旧引用释放和新保护安装后再启动业务。

原始 run 封包后只读，来源与校验和随包；预期先定，不拿 Guard 输出回填。normal 生成规则、独立正常验证、最终 test 与开发反例分开；同源 family/comparison 整组切分。失败/未测/不支持可见，不造性能或恢复数字。

跨模块改动按所有权提案，契约变化由 B 汇总交组长确认，根依赖交 C。共享工作树不自行切分支、覆盖、提交或推送。交接 docs/handoffs/<角色>.md，写文件、真实命令/结果、未测项和下一角色输入。沿用 07 的固定来源与逐文件许可，不运行未经限域的上游特权示例。

## 你的职责和文件

实现 collector/、guard/（排除 B 的 decision.py）、bpf/、preflight、cgroup 原语、相关关键测试，以及 collector/enforcement/capabilities 文档。C 编排事故恢复，你不另写恢复状态机；不修改 B/C/DEF 文件或根依赖。

## 开发任务

1. 在 Ubuntu VM 检查内核/LSM/BTF/cgroup 与工具链，加载只作用于登记目标的最小程序，提供真实拒绝证据。需要改启动参数/内核时先说明影响、回退和验证；未支持不假装成功。
2. 与 C 登记一个 collector 服务实例及受控 cgroup；不信请求自报角色/device_id/comm，目标不能自行迁组。采集它的实际文件动作与返回结果，报告丢失、未知和未关联。
3. 与 B 冻结最小 ABI/动作/对象/目录语义，按 08 实现 capabilities/install/set_mode。先让精确文件规则完成读允许、配置写拒绝；新 map 完整后切换，绑定过期或失败不半更新。
4. 核对可写 open、实际 read/write、O_TRUNC、旧/继承 fd、软硬链接、改名和 mmap 等边界。首版只承诺实测范围；不能因“不做某动作”而忽略它能绕过已有配置限制。create 仅在正常业务需要且验证后加入。
5. cgroup.freeze 等确认且有超时；terminate 受控终止并等目标/子进程退出，拒绝根组/守护组。冻结后不能只发 SIGTERM 等正常退出。C 编排恢复，A 提供关闭/重建对象与监听原语。
6. 保护安装后与 C 跑正常采集/重启，与 E 比较无 Guard 前置和执行结果。队列满影响审计完整性，不修改已生效裁决。Ubuntu 通过只代表该平台，不实现备用后端或多平台作为首版必交。

## 明确参考这些代码

- R01 libbpf-bootstrap：`examples/c/lsm.c`、`lsm.bpf.c`、`bootstrap.bpf.c` 和 Makefile，作为 loader/CO-RE/事件通道的改造起点。原 lsm 示例会拒绝 bpf()；只借机制，先改作用域和钩子，不原样运行。
- R02 BCC：`libbpf-tools/opensnoop.bpf.c` 与 `opensnoop.c`，参考线程配对、flags、返回值和事件上报；`tools/opensnoop.py` 用作 Python PoC/对照，不建立两套长期采集器。
- R03 KubeArmor：`KubeArmor/BPF/enforcer.bpf.c`、`enforcer_path.bpf.c`，参考 file_open/file_permission/路径操作执行与审计，移除其宿主依赖前先分析资源与主体模型。相关 BPF 文件为 GPL-2.0，不能按根 Apache-2.0 直接换头。

精确 URL、快照 SHA 和许可见 07。交付来源映射和自研增量：单机 cgroup 主体、电力资源分区、策略 bundle、操作覆盖与恢复重绑定。

## 本角色验收

在登记普通目标上有真实读允许/配置写拒绝，范围/绕过/未知明确；暂停与终止不影响管理进程；恢复后对象可重新登记。交 B 能力/ABI，交 C 生命周期原语，交 DEF 真实采集入口。
