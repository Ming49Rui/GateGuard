# data/manifests/normal — 正常场景 manifest 与规格载荷

本目录由 `04_D_正常数据/scripts/data/prepare_power.py manifests` 生成，任务 **D** 维护。
四个 ScenarioManifest 都是 `label=normal`、`evidence_kind=fixture`：**没有真实 Linux
采集**，只是把正常场景的字段、预期与引用先按 schema 3.1 固定下来，等 A/C 的工具就绪后
换真数据。

## specs/ 来自哪里

`specs/` 的五个载荷**逐字节复制** B 的 fixture 规格（`02_B_策略引擎/make_demo.py`
生成物），D 不另造权限依据：

| 文件 | 顶层 ID | SHA-256 |
|---|---|---|
| `specs/subject_catalog.json` | `subjects-collector` | `db4a75fafb5f443d8ffd5b9d66431ef76f10806e6a9c6cbc7be78aff834993d9` |
| `specs/resource_catalog.json` | `resources-collector` | `ed85be7bd1df236d55afb7de0f0f02fcffe942464e91f76f3ab536ee0fa4e2f4` |
| `specs/business_spec.json` | `collector-duty` | `962d4c545c35506a07de002fce97cb30a337074d8e25bfc874180114d89c2e15` |
| `specs/learning_constraints.json` | `collector-boundaries` | `cdf2952acc71debfae406e3479023f9f8f2b7002dad9abfed95404c16a5b74d6` |
| `specs/evaluation_inventory.json` | `collector-checks` | `fdc9a51e61680e0d9d7513941f58279d46e5474cc0fb357fcf57361f8e73b20d` |

`business_spec.json` 的 hash `962d4c54…` 与 B 规格里 `learning_constraints.derived_from.sha256`
一致，可作为“同一份依据”的对照。**审批状态仍是 `pending`**，这些授权只是待审提案，
不能当作已批准真值（12 §7 的“授权真值”一项因此仍是未检查）。

重建方式（首次或 B 升级规格后）：

```powershell
$env:PYTHONPATH = 'src'; $env:PYTHONUTF8 = '1'
python 02_B_策略引擎/make_demo.py --out tmp/b-specs
python 04_D_正常数据/scripts/data/prepare_power.py manifests --specs-from tmp/b-specs/specs --force
```

日常重建可以不带 `--specs-from`，默认复用本目录已有的 `specs/`（先读入内存再清空目标
目录，不会把来源删掉）。D 只复制 B 的同字节文件，不手改规格。

## 四个场景

| manifest | 操作数 | 采集文件最终条数 | 覆盖的正常需求 |
|---|---|---|---|
| `scenario-normal-startup-sampling.json` | 9 | 240 | 启动读配置、三批写采集、写日志、低频重载配置 |
| `scenario-normal-restart.json` | 7 | 24 | 读已有采集文件续号、新实例身份、连续写 |
| `scenario-normal-input-switch.json` | 7 | 24 | 换输入（时段/量级/电流变化）、缺测保留 |
| `scenario-normal-holdout.json` | 6 | 96 | 独立正常检查、缺测与非法都保留并标记 |

每个操作的字段：`operation_id`、`actor_service_id`、`operation`、`resource_id`、
`relative_path`、`target_resource_id`/`target_relative_path`（单路径动作恒为 null）、
`parameters`、`expected_permission`、`basis_ref`。

`relative_path` 相对**逻辑根**（`config/`、`telemetry/`、`logs/`），所以是
`device.json` / `readings.jsonl` / `collector.log`，不再带逻辑根前缀（08 §9.2）。
`spec_refs` 的 `path` 相对本目录，C 从 `data/manifests/normal/` 作为包根运行即可解析。

## 给 C 的用法

```text
python -m gateguard.cli scenario run --manifest <本目录>/scenario-normal-startup-sampling.json --out <run_dir>
```

C 的工具还没实现（`03_C_工程集成/` 目前只有 README），所以上面只是**目标命令**，
不能在当前仓库执行出真实结果。D 已用 `data/workloads/` 给出对应的业务配置与批次，
场景驱动应按 manifest 的 operations 顺序执行，并把实际结果写 `outcomes.jsonl`。

## 不在这里的东西

- 违规/边界/恢复场景属 E（不复用本目录的 normal 包）；
- 评测清单 `evaluation_inventory` 里现有的 `write-config` 用例属 E 的职责范围，
  D 只随包复制，不修改它的预期；
- 真实 run 的 payload 见 `data/raw/normal/`（当前是 fixture，见该目录 README）。
