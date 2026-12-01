# GateGuard Agent 提示词 E 异常场景与采集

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

负责 data/attacks/、data/manifests/violation/、boundary/、recovery/、scripts/attack/、data/SAFETY.md、docs/attack-scenarios.md、对应安全测试和自己采集的 raw/{violation,boundary,recovery}/<run_id>/。准备与执行受控场景，不实现 BPF 或快照核心。

## 开发任务

1. 围绕同一个 collector 设计：改配置、访问预置职责外文件、未授权写入；权限内破坏 telemetry 单列 recovery。每个 operation_id 有独立 expected_permission 与依据，不能由裁决回填。
2. 先做 dry-run/场景清单，仅操作登记合成沙箱；真正执行用 C 的统一入口和 A 的目标身份。无 Guard 时若 DAC/其他 LSM 已拒绝，标 PRECONDITION_FAILED，不计本项目成功。
3. 控制与执行运行使用不同 run 和独立等价初态，同 scenario/spec/seed 并以 comparison_id 关联。前置、动作实际结果、文件变化和裁决分别留证；不使用 root 冒充普通服务测试。
4. 软硬链接、旧/继承 fd、O_TRUNC、rename、mmap 等作为必要边界验证，不要求全部功能开发完成，但发现可绕过已有承诺时不能只贴“不支持”。mount/namespace 特权用例交 A/C。
5. 在已有写权限的数据文件中制造已确认损坏，权限预期可为 allow；不假装自动识别。manual_test 触发一次 baseline 恢复，保留损坏前、损坏后、恢复后的文件与业务序号。
6. 保留失败、绕过、未测和未支持，按 08/12 交完整包。开发看过的反例标 development，最终测试独立。真实产品公告只支持动机，合成场景不声称复现真实 CVE。

## 明确参考这些代码

- R07 Linux selftests 的 `tools/testing/selftests/landlock/fs_test.c`：参考文件权限、链接、改名等边界测试的构造方法；这些是 Landlock 语义，需改写为 GateGuard 的预期和主体模型。
- R07 的 `tools/testing/selftests/bpf/progs/lsm.c` 与 `prog_tests/test_lsm.c`：参考如何加载、限制目标并核对 LSM 结果。当前正确路径是 test_lsm.c，不能继续引用不存在的 prog_tests/lsm.c。
- 上游用例含版本相关与特权操作，先由 A/C 审阅，只改造适合本项目沙箱的部分，不能直接跑整套自测或把结果当成本项目覆盖率。上述文件 SPDX 为 GPL-2.0，复制时保留其条件。

## 本角色验收与交接

预期与结果独立，无 Guard 前置成立，目标身份一致；恢复有三份事实。交 A/B 真实边界、C 损坏证据、F 完整包和分组关系；未防住如实保留。
