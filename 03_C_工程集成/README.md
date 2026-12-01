# 03_C_工程集成：单服务、恢复与统一入口

集成交付更新：真实正常记录到标准数据包、精确规则学习、审核发布、内核限权、停服恢复及实时操作已通过完整联调。统一入口为 `gateguard live` / `workflow run`，详见根目录 README；自动验收审批与人工审批明确区分。

任务编号 **C**。文档版本 3.2，2026-11-30；正式数据 schema 3.1。A/B/C 是三名参赛成员，D/E/F 是辅助任务编号；组长为 A/B/C 之一。

实现一个 collector、可信启动和资源登记、CLI、一次手动停服恢复及只读面板。配置/输出文件先预建，恢复后先装新保护再启动。暂不做报表/维护服务、多快照或操作面板。

## 从哪里开始

先读[项目介绍](../GateGuard项目介绍书.md)和[首版范围与后续扩展](../docs/首版范围与后续扩展.md)，再将[本角色完整任务提示词](../GateGuard_Agent提示词/03_C_工程_M4回滚_M5面板_CLI部署.md)连同公共文件交给执行者。

- [00 协作入口与统一约定](../GateGuard_Agent提示词/00_协作入口与统一约定.md)
- [08 接口与数据契约](../GateGuard_Agent提示词/08_接口与数据契约.md)
- [11 业务与权限依据](../GateGuard_Agent提示词/11_业务依据_权限矩阵与研究边界.md)
- [12 数据交接规范](../GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md)
- [09 环境说明](../GateGuard_Agent提示词/09_Windows_Ubuntu实验与启动检查.md)与[07 开源参考](../GateGuard_Agent提示词/07_开源参考与复用清单.md)

## 怎样交接

按环境/职责 → 采集限权 → 一次恢复 → 回归交付推进，准备可以并行。先交少量完整 run，通过检查后再扩大；fixture 不能算真实 Linux 功能证据。

实现文件按 00 的所有权放入共享工程，个人目录留任务笔记。共同字段交 B 汇总、根依赖交 C。组长审核岗位表、规则和结论，不由辅助任务替代。交接写 `docs/handoffs/C.md`，记录文件、实际命令/结果、未测/不支持项和下一角色输入。

当前文档是开发目标。以后新增模块先说明需求、接口影响和验收，再更新范围与任务，不以文档存在宣称功能完成。

## C 代码入口（给组员）

C 的代码按 00 的所有权放在仓库根，不复制到本目录；从这里直接点：

| 内容 | 路径 |
|---|---|
| 模拟 collector / health | [src/gateguard/gateway.py](../src/gateguard/gateway.py) |
| fixture ScenarioRunner | [src/gateguard/scenario.py](../src/gateguard/scenario.py) |
| CLI | [src/gateguard/cli.py](../src/gateguard/cli.py) |
| 只读面板 | [src/gateguard/web/](../src/gateguard/web/) |
| 恢复状态机骨架 | [src/gateguard/response/state.py](../src/gateguard/response/state.py) |
| 恢复 job 编排 | [src/gateguard/response/service.py](../src/gateguard/response/service.py) |
| 规格装配 | [scripts/assemble_specs.py](../scripts/assemble_specs.py)、[docs/notes/C-spec-assembly.md](../docs/notes/C-spec-assembly.md) |
| 真实 TargetSpec 模板 | [examples/power_gateway/target.real.template.json](../examples/power_gateway/target.real.template.json) |
| 沙箱登记说明 | [docs/notes/C-sandbox-registration.md](../docs/notes/C-sandbox-registration.md) |
| 模拟网关包装 | [examples/power_gateway/](../examples/power_gateway/) |
| 沙箱/预建脚本 | [scripts/setup_sandbox.sh](../scripts/setup_sandbox.sh)、[scripts/setup_live_tree.sh](../scripts/setup_live_tree.sh) |
| 真实 TargetSpec 登记 | [scripts/register_target.py](../scripts/register_target.py) |
| GuardAdapter / policy install | [src/gateguard/enforcing.py](../src/gateguard/enforcing.py)、[docs/notes/C-guard-adapter.md](../docs/notes/C-guard-adapter.md) |
| systemd/部署 | [deploy/](../deploy/) |
| C 测试 | [tests/](../tests/) |
| 交接记录 | [docs/handoffs/C.md](../docs/handoffs/C.md) |

当前分支：`main`。
当前状态：fixture collector/scenario/panel 可跑；`policy install` 已接 B `Policy.compile` 和 A `Guard`，但真实安装需要同一轮生成的 approved Profile + real Capabilities/Bindings + root；`scenario run --mode enforcing` 尚未接统一真实入口。

