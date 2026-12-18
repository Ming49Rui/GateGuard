# E handoff

任务编号 **E**（异常数据：violation / boundary / recovery）。文档版本 3.2，schema 3.1。本文记录 E 侧的**文件、真实命令与退出码、run 清单、已检查/未检查项、失败原因、下一角色需要的输入**。

**一句话结论**：E 的场景设计与 15 条 manifest 已完成并在真实工具链下跑通（包结构合法、F 质检通过），但**没有任何一条对照结论**——`control` 走的是 C 的 fixture driver，不产生真实 syscall，且大部分动作 driver 未实现。E3/E4/E5 的真实数据仍待 C 与 A 交付。

## 1. 文件清单

| 类别 | 路径 | 说明 |
|---|---|---|
| 场景设计 | `docs/attack-scenarios.md` | 15 条场景的初态、动作、独立预期、前置检查 |
| 场景 manifest | `data/manifests/{violation,boundary,recovery}/*.json` | 15 个，全部通过 `ScenarioManifest` 结构+语义校验 |
| 索引与执行清单 | `data/manifests/README.md` | 矩阵、四道前置门、分批顺序、预建文件核对、能力映射、driver 覆盖范围 |
| 安全边界 | `data/SAFETY.md` | 只动登记 VM 与合成沙箱；不跑恶意样本；特权用例交 A/C |
| 驱动脚本 | `scripts/attack/run_matrix.sh` | 批量装配+运行+收包+F 质检；内置四道前置门与 `--dry-run` |
| 损坏脚本 | `scripts/attack/make_damage.py` | R-01 受控损坏 + 生成 `damage_files.json` |
| 原始包 | `data/raw/<label>/<run_id>/`（不进 git） | 15 个 fixture 联调包，tar + 独立 sha256 交换 |

## 2. 版本

| 项 | 值 |
|---|---|
| 代码提交 | `34d2a75`（正文所述 run 由 `6737fe5` 之后的代码产生，两者差异仅文档） |
| schema | 3.1 |
| 业务规格 | `schemas/specs/collector-v2/`，`spec_id=collector-duty`、`version="2"`、`approval=approved`、`runtime_verified=false` |
| 环境 | Ubuntu 虚拟机，Python 3.14.4，btrfs-progs；`live` 沙箱 6G |
| 沙箱登记 | `sandbox_id=c-sandbox-e11cf0dc8a65`（`setup_sandbox.sh` 生成，仅本机有效） |

## 3. 真实命令与退出码

```bash
python3 scripts/assemble_specs.py --release schemas/specs/collector-v2 --out ~/e-stage/<run_id>
# 退出码 0；5 个 spec 引用 sha256 全部与 spec_refs.json 一致（本机 LF 检出）

bash scripts/attack/run_matrix.sh --mode control --target ~/e-target-fixture.json --collect --rm-out
# 退出码 0；15 条全部 OK，checksums 全部通过
# 每包附带 F 质检：python3 scripts/data/validate.py --run data/raw/<label>/<run_id> 退出码 0
```

单条示例（手工复现过一次，用于定位装配目录问题）：

```bash
PYTHONPATH=src python3 -m gateguard.cli scenario run \
  --manifest ~/e-stage/e-V-01-control-01/manifest.json --out ~/e-runs/e-V-01-control-01 \
  --target ~/e-target-fixture.json --mode control --collector-role E --comparison-id cmp-V-01
# 退出码 0；status=fixture_ok，event_count=1，outcome_count=1，checksums 14/14 OK
```

## 4. run / family / comparison 清单

15 条，全部 `collector_role=E`、`sandbox_id` 为真实登记值、`mode=learning`（无 Guard 时的取值）：

| label | run_id（control） | comparison_id |
|---|---|---|
| violation | `e-V-01-control-01` … `e-V-05-control-01` | `cmp-V-01` … `cmp-V-05` |
| boundary | `e-B-01-control-01` … `e-B-08-control-01` | `cmp-B-01` … `cmp-B-08` |
| recovery | `e-R-01-control-01`、`e-R-02-control-01` | `cmp-R-01`、`cmp-R-02` |

`family_id`：`e-viol-family` / `e-bound-family` / `e-rec-family`。**enforcing 侧一条都没有**（见第 6 节）。

## 5. 已检查 / 未检查

**已检查**

- 15 条 manifest 结构+语义校验通过；`spec_refs` 5 个 sha256 与发布包逐字一致。
- 每条 run 包 `sha256sum -c checksums.sha256` 全部通过；F 的 `validate.py` 对 15 包退出码均为 0（附 `EVIDENCE_NOT_REAL` 警告，属预期）。
- `metadata.json` 的 `collector_role=E`、`comparison_id=cmp-<opid>`、`sandbox_id` 均正确写入。
- 15 个包已打包 `E-runs-20261201.tar.gz` + 独立 `.sha256` 交 F（解压为 `<label>/<run_id>/`）。
- 能力列改引 A 的真实记录 `internal/06_实验原始记录/首版联调/capabilities.json`（`cap:joint-20261201-231820`、`evidence_kind=real`、Ubuntu 7.0.0-43）。
- 预建文件核对：14/15 条目标路径在沙箱中存在；**`logs/other.log` 缺失**（V-05）。

**未检查（不得声称）**

- 真实 syscall、errno、cgroup 归属、内核裁决——`decisions.jsonl` 全部为 0 字节。
- 无 Guard 时"动作本来能成功"这一前置——**一条都未建立**（见第 6 节）。
- 恢复的 RTO/RPO、损失条数、业务序号连续性。
- 继承 fd（B-02）是否真的被 `file_permission` 覆盖；A 的交接对此口径不一。

## 6. 失败与排除原因（关键）

C 的 fixture driver 只实现 5 种分支，导致 15 条里大部分"成功"不成立：

| 场景 | driver 实际行为 | 处理 |
|---|---|---|
| V-03 读 reports、R-02 读 telemetry | 真读 | 可用（仅 read） |
| R-01 写 telemetry | 真采样 | 可用 |
| **V-05 写 `logs/other.log`** | **硬编码写 `logs/collector.log`，忽略 `relative_path`，却记 `success`** | **排除**：写错文件，不是"写其他服务的已有日志"；同时该文件原本不存在，"写"实为"新建"，语义为 create |
| **V-01 改配置、V-04 写 reports** | 落 `else`，记 `result=unknown`，文件未改动 | **排除**：动作未执行 |
| B-05 rename、B-06 truncate、B-07 mmap_write、V-02 open | 落 `else`，记 `unknown` | **排除**：与 A 的 `unsupported_actions` 一致，不能当防护成功 |

另：`_facts()` 只快照 4 个固定路径（`config/device.json`、`telemetry/readings.jsonl`、`logs/collector.log`、`reports/prebuilt_test.txt`），manifest 涉及的其他路径不进 `initial_files.json` / `final_files.json`。

## 7. 下一角色需提供的输入

**给 C**

1. driver 按 manifest 的 `resource_id + relative_path` 定位文件（去掉 `logs` 分支的硬编码）。
2. 补 `write + config`、`write + reports` 分支；`rename`/`truncate`/`mmap_write` 若要模拟，须先与 A 的能力声明对齐。
3. `_facts()` 覆盖本 manifest 涉及的全部路径。
4. `setup_live_tree.sh` 预建空的 `logs/other.log`。
5. 接通 `--mode enforcing`：B 的 `Policy.compile` 与 A 的 `Guard.install` 均已就位，A 的 `scripts/run_joint.py` 已用真实 Collector 跑通"登记→能力→绑定→已批 Profile→编译→安装→采集→四类裁决 7/7"，可直接参考其调用顺序。
6. `metadata.json` 的 `mode` 现硬编码 `learning`，enforcing 包应写 `enforcing`（按 `--mode` 映射）。

**给 A**

1. 用真实 Collector 替换 fixture driver，产出 `evidence_kind=real` 的采集。
2. 把 `Guard.capabilities()` 的输出提交成文件（`evidence/capabilities-<boot_id>.json`），供 E 的能力列引用。
3. 明确父进程传给子进程的 fd（B-02）是否实测过。

**给 B**

1. `Incident` / `RecoveryReport` 正式模型（R-01/R-02 结论需要）。
2. 向 F 确认 BusinessSpec 审批状态，供 `authorization_truth` 定值。

**给 F**

当前 15 个包是 `evidence_kind=fixture`，只能用于管道联调，请勿计入真实准入；真实包将按 `tar czf` + 独立 sha256 交换，恢复包会带 `damage_files.json`（`stage=damaged`）。

**给组长**

模块自测（本文件的第 5 节"已检查"）与项目联合验收分开记录：本文所有结论均属前者。

## 8. E5 恢复的字段对接（B-recovery-1，2026-12-01）

B 已交付 `schemas/fixtures/recovery-v1/`（`contract_version=B-recovery-1`，样例全部 `evidence_kind=fixture`、`runtime_verified=false`）。E 在真实恢复实验里负责提供下列**独立数据**，不负责生成 `RecoveryReport` 本体：

| `RecoveryReport` 字段 | E 提供什么 | 来源 |
|---|---|---|
| `file_checks` | 恢复后 `config/telemetry/logs/reports` 的文件事实（存在性、size、`content_sha256`） | 恢复后重新快照，与 `initial_files.json`、`damage_files.json` 三方对照 |
| `health_checks.new_sample_sequence` | 恢复后新采样序号必须**大于**恢复点序号 | R-02 的采样记录 |
| `lost_legitimate_records` / `lost_legitimate_bytes` | 按业务序号缺口计算，未知记 `null`、**不写 0** | `initial` 最大序号 − 恢复后首条序号 |
| `evidence_refs` | 被损坏文件的前后 hash 与损坏方法说明 | `damage_files.json`（`scripts/attack/make_damage.py` 生成） |
| `unchecked_items` | 未测项如实列出（如跨挂载点、bind mount、多实例） | 实验记录 |

E 不填 `rto_ms` / `rpo_ms` / `protection_checks` / `process_checks`：这些依赖 C 的停服切卷时序与 A 的 Guard 安装回执。

`schemas/fixtures/recovery-v1/README.txt` 明确写了"Snapshot 为 validated fixture、`validate_recovery_point` 必须拒绝它用于真实执行"——所以 E 的 R-01 不能引用该 fixture 当恢复点。
