# F 提案：更正"代码仍是 3.0"的三处表述

提出人：F ｜ 日期 2026-12-01 ｜ 涉及：文档措辞（不改数据、不改代码接口）

## 1 问题

提交 `ff4b5be`（计划调整）新增/修改的三处文字，称 F 的数据工具"仍按 3.0 编写、
代码尚未迁移"。这与仓库现状不符：`scripts/data` 在 `de4dfb5` 就已升到 3.1。

## 2 证据

| 事实 | 位置 |
|---|---|
| `SCHEMA_VERSION = "3.1"` | `scripts/data/_common.py` |
| `specs/` 引用结构 `{id, version, path, sha256}` 校验 | `_common.validate_ref` / `validate.py` |
| `NormalizedEvent` 派生与 `source_event_refs` | `scripts/data/normalize.py` |
| `learning-view.json` / `evaluation-view.json` | `scripts/data/split.py` |
| 九项小批数据准入 | `validate.py --gate` |
| 18 项自测通过（2026-12-01） | `scripts/data/tests/test_quality.py` |

`de4dfb5`（2026-11-27）的提交内容为 7 改 1 增，正是这次 3.1 迁移；它早于
`ff4b5be`（11-30）合并，因此三处文字是**在合并前的旧工作副本上写的**。

## 3 建议修改

| 文件 | 现有表述 | 建议 |
|---|---|---|
| `docs/数据契约衔接说明.md` | "scripts/data/_common.py 固定 SCHEMA_VERSION 为 3.0…代码尚未迁移" | 改为"已在 de4dfb5 迁移到 3.1；下文差异清单仅保留仍未接通的部分（B 的 Dataset.validate、C 的 recovery_report）" |
| `docs/首版范围与后续扩展.md` | 未涉及版本，可不动 | — |
| `06_F_数据整理/README.md` | "现有 3.0 初稿的差异见衔接说明" | 改为"工具已按 3.1 实现，未接通项见 docs/handoffs/F.md" |
| `GateGuard项目介绍书.md` §9 | "仓库已有 F 的数据工具初稿，仍按 3.0 格式编写" | 改为"F 的数据工具已按 3.1 实现，尚在 fixture 阶段，未接真实数据" |

## 4 影响与风险

- **B 接入校验时**会按文档以为要重写解析，重复劳动；
- 评审/答辩看到"代码 3.1、文档说 3.0"，会质疑过程记录可信度；
- 现在只在 fixture 上验证，说"已完成"也不对——建议措辞为"已实现、未接真实数据"。

## 5 F 已自行处理的部分

- `docs/data-quality.md` 文件头原被改成"历史 3.0、尚未迁移"（属 F 所有权文件，
  按 00 应先提案）。F 已按事实改回，并在文中注明与衔接说明的差异。
- 其余三处不是 F 的文件，**不直接修改**，请文件所有者（组长/B）按上表更新。
