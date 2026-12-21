# 大模型与 Skill 设计

Skill 是随请求发送的一组任务说明。它告诉 DeepSeek 各服务的职责、怎样区分必要和可选操作，以及如何返回系统能校验的建议。

![Skill 分析与本地检查](../assets/diagrams/skill.svg)

日常采集、日报和异常复核使用 [generation.md](../../src/gateguard/platform/review_skill/generation.md)。仓库还保留了[其他复核路径的 SKILL.md](../../src/gateguard/platform/review_skill/SKILL.md)。两者的输入格式和用途不同。

## 为什么出现过 288 次的访问仍可取消

ETT 日常采集的试跑中，启动读取配置产生 3 个事件，采集期间重读又产生 288 个事件。本地算法将有正常记录的可选动作列入建议。Skill 明确本轮配置固定，模型选择保留启动读取、取消运行期重读。

![使用 Ubuntu 变压器采集实测记录在本地回放的权限初审界面](../assets/screenshots/advisor-review.png)

模型逐项给出 `grant` 或 `omit`、风险等级、理由和缺失影响。必要项即使缺少观察也需提示核实。可选项没有证据时不能建议授予。模型无法登记新资源、改写候选动作或自行发布。

[输入与输出校验](大模型接入安全机制.md) · [六组实测](../05_测试与性能/DeepSeek真实对照实验.md)
