# 04_D_正常数据：小批输入与正常场景

任务编号 **D**。文档版本 3.2，2026-11-30；正式数据 schema 3.1。A/B/C 是三名参赛成员，D/E/F 是辅助任务编号；组长为 A/B/C 之一。

先用固定 seed 的合成电力 JSONL 接通输入，记录生成依据；用 C 的统一入口和 A 的采集器准备正常启动、持续采样、停止/重启的小批真实 run。公开数据适配可以后续增加。

## 从哪里开始

先读[项目介绍](../GateGuard项目介绍书.md)和[首版范围与后续扩展](../docs/首版范围与后续扩展.md)，再将[本角色完整任务提示词](../GateGuard_Agent提示词/04_D_数据_正常workload与baseline.md)连同公共文件交给执行者。

- [00 协作入口与统一约定](../GateGuard_Agent提示词/00_协作入口与统一约定.md)
- [08 接口与数据契约](../GateGuard_Agent提示词/08_接口与数据契约.md)
- [11 业务与权限依据](../GateGuard_Agent提示词/11_业务依据_权限矩阵与研究边界.md)
- [12 数据交接规范](../GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md)
- [09 环境说明](../GateGuard_Agent提示词/09_Windows_Ubuntu实验与启动检查.md)与[07 开源参考](../GateGuard_Agent提示词/07_开源参考与复用清单.md)

## 现在能看到什么

2026-12-01 已交付 D 的首版输入与正常场景，全部为 **fixture / synthetic**。按组长要求，
D 的产物全部留在本目录内，目录结构对应 08 §4，将来可整目录搬走（见
[docs/data-normal.md](docs/data-normal.md) §0 的 `git mv` 清单）：

| 位置 | 内容 |
|---|---|
| [data/inputs/](data/inputs/README.md) | 3 个输入包（240 / 96 / 24 条）：CSV 源 + JSONL + 行映射 + provenance + 预建 live 文件 |
| [data/workloads/](data/workloads/README.md) | 4 份业务配置（批次、质量规则、重启策略），给 C 的提案 |
| [data/manifests/normal/](data/manifests/normal/README.md) | B 的五个规格副本 + 4 个 `label=normal` 的 ScenarioManifest |
| [data/raw/](data/raw/README.md) | 4 个 fixture run 包（启动/重启/换输入/独立检查） |
| [data/run-bundles/](data/run-bundles/normal-start-001/README.md) | 4 个**可直接交给 C 运行**的场景包：`manifest.json` + `specs/` + `basis/` + `inputs/` + `target.template.json` |
| [scripts/data/prepare_power.py](scripts/data/prepare_power.py) | 唯一生成入口：`inputs` / `manifests` / `runs` / `bundles` / `verify` |
| [scripts/data/check_real_run.py](scripts/data/check_real_run.py) | 真实 run 验收检查器：证据是否 real、记录是否新增、有没有误拦截 |
| [docs/data-normal.md](docs/data-normal.md) | 输入、场景覆盖、命令、已检查/未检查项的完整说明 |
| [docs/real-run-plan.md](docs/real-run-plan.md) | 真实运行计划：给 C 的对接契约、场景清单、验收顺序 |
| [docs/handoffs/D.md](docs/handoffs/D.md) | 交接记录：文件、命令与退出码、hash、下一角色输入 |

覆盖启动、持续采样、停止/重启、换输入、独立正常检查；缺测与非法输入**保留并标记**，
不写 0、不删行。没有 Ubuntu 采集、没有内核保护、没有真实系统调用 —— fixture 通过结构
校验不等于真实限权或恢复通过。

已对齐组长 2026-12-01 发布的[《接口与协作规范（分发版 v1.0）》](../docs/GateGuard_接口与协作规范_分发版_v1.0.md)：
`live/` 按 §3.2 给出 config/telemetry/logs/reports 四个根，输入字段按 §5.1，run 包按
§6.3；逐条对照见 [docs/data-normal.md §8](docs/data-normal.md)。v1.0 没有改 schema。

## 在本机运行与校验

纯标准库，Python 3.12，无需第三方依赖。命令可以在仓库根执行（生成器默认路径与 cwd 无关）：

```powershell
$env:PYTHONUTF8 = '1'
python 04_D_正常数据/scripts/data/prepare_power.py inputs          # 已存在会拒绝，确认重建加 --force
python 04_D_正常数据/scripts/data/prepare_power.py manifests       # 默认复用本目录已有的 specs
python 04_D_正常数据/scripts/data/prepare_power.py runs
python 04_D_正常数据/scripts/data/prepare_power.py verify
python scripts/data/validate.py --run 04_D_正常数据/data/raw/normal/normal-start-001
```

- 规格载荷的原产地是 B 的 `02_B_策略引擎/make_demo.py`（需 `PYTHONPATH=src`）；D 只
  复制同字节文件，不手改规格。首次生成或 B 升级规格后，用 `--specs-from <B 的 specs 目录>`
  指定来源；日常重建用默认值即可。
- 输出根可用 `--inputs-root` / `--manifests-root` / `--workloads-root` / `--raw-root`
  指到别处，交给 C/F 时不必改代码。
- 只运行 D 自己的生成与校验；`scripts/data/validate.py`（F 的工具）只读取调用，不修改。

## 怎样交接

按环境/职责 → 采集限权 → 一次恢复 → 回归交付推进，准备可以并行。先交少量完整 run，通过检查后再扩大；fixture 不能算真实 Linux 功能证据。

实现文件按 00 的所有权放入共享工程，个人目录留任务笔记。共同字段交 B 汇总、根依赖交 C。组长审核岗位表、规则和结论，不由辅助任务替代。交接写 `docs/handoffs/D.md`（本目录内为 [docs/handoffs/D.md](docs/handoffs/D.md)），记录文件、实际命令/结果、未测/不支持项和下一角色输入。

当前文档是开发目标。以后新增模块先说明需求、接口影响和验收，再更新范围与任务，不以文档存在宣称功能完成。
