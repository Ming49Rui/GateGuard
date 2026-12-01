# 06_F_数据整理：质检、划分与结果核验

任务编号 **F**。文档版本 3.2，2026-11-30；正式数据 schema 3.1。A/B/C 是三名参赛成员，D/E/F 是辅助任务编号；组长为 A/B/C 之一。

先与 B 对齐正式 3.1 模型和 fixture，再做小批包质检、可追溯派生记录、family/comparison 分组、封包和统计。保留原始字节与未知/失败。现有 3.0 初稿的差异见[衔接说明](../docs/数据契约衔接说明.md)。

## 从哪里开始

先读[项目介绍](../GateGuard项目介绍书.md)和[首版范围与后续扩展](../docs/首版范围与后续扩展.md)，再将[本角色完整任务提示词](../GateGuard_Agent提示词/06_F_评测_数据管道切分指标复现.md)连同公共文件交给执行者。

- [00 协作入口与统一约定](../GateGuard_Agent提示词/00_协作入口与统一约定.md)
- [08 接口与数据契约](../GateGuard_Agent提示词/08_接口与数据契约.md)
- [11 业务与权限依据](../GateGuard_Agent提示词/11_业务依据_权限矩阵与研究边界.md)
- [12 数据交接规范](../GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md)
- [09 环境说明](../GateGuard_Agent提示词/09_Windows_Ubuntu实验与启动检查.md)与[07 开源参考](../GateGuard_Agent提示词/07_开源参考与复用清单.md)

## 怎样交接

按环境/职责 → 采集限权 → 一次恢复 → 回归交付推进，准备可以并行。先交少量完整 run，通过检查后再扩大；fixture 不能算真实 Linux 功能证据。

实现文件按 00 的所有权放入共享工程，个人目录留任务笔记。共同字段交 B 汇总、根依赖交 C。组长审核岗位表、规则和结论，不由辅助任务替代。交接写 `docs/handoffs/F.md`，记录文件、实际命令/结果、未测/不支持项和下一角色输入。

当前文档是开发目标。以后新增模块先说明需求、接口影响和验收，再更新范围与任务，不以文档存在宣称功能完成。

## 怎么跑（fixture 自检）

核心实现在共享目录 `scripts/data/`（C 的 CLI 与 B 的流程都要调用，不在这里放第二份）。
本目录只放入口脚本，与 B 的 `02_B_策略引擎/run_demo.py` 同类：

```powershell
python 06_F_数据整理/run_checks.py        # 生成 fixture → 划分 → 质检 → 九项准入 → 自测
python 06_F_数据整理/run_checks.py --keep # 复用已有 tmp/fixtures
```

产物在 `tmp/fixtures/`（已 gitignore）。真实 run 包到位后，把
`scripts/data/split.py --raw` 指向实际目录即可；D 目前的包在
`04_D_正常数据/data/raw/`，不是仓库根的 `data/raw/`。

细节见 [docs/data-quality.md](../docs/data-quality.md)、
[docs/test-plan.md](../docs/test-plan.md)、[docs/handoffs/F.md](../docs/handoffs/F.md)。
