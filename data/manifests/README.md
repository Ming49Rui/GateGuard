# 实验场景索引

[正常采集](normal/README.md)包含四个样例。下文只说明另外 15 个越权、边界与恢复场景。

任务编号 **E**，schema **3.1**。本目录是 [docs/testing/attack-scenarios.md](../../docs/testing/attack-scenarios.md) 第 2–4 节设计稿的落地输入，供 E3 起 control / enforcing run 使用。

## 状态：设计稿，不是 run 包，不是实测结果

- 这些文件只登记**独立预期**（`expected_permission` + `basis_ref`），不含任何裁决、syscall 结果或文件事实。
- 每个 `parameters.readiness` 标出该场景仍待验证的前置（`requires_writable_fd_control`、`requires_object_binding`、`requires_open_intent_mapping`、`requires_recovery_runtime` 等）。`readiness=authorization_ready` 只表示授权依据齐全，**不表示**真实入口、内核能力或实验前置已就绪。
- 依据全部来自 B 已发布并审批的 [`collector-v2`](../../schemas/specs/collector-v2/release.json)：`spec_refs` 五个引用从 [`spec_refs.json`](../../schemas/specs/collector-v2/spec_refs.json) 复制，15 条 action 的 `basis_ref` / 路径 / 双端字段来自 [`e_scenario_basis.json`](../../schemas/specs/collector-v2/e_scenario_basis.json)。**hash 不要手改**；发布包更新时整体重取。

## 一个必须替换的占位

```
"sandbox_id": "PENDING_C_REGISTERED_SANDBOX"
```

这是明确占位符。**正式 run 前必须由 C 的可信登记值替换**，不得沿用占位字串、也不得用 [`docs/testing/attack-scenarios.md`](../../docs/testing/attack-scenarios.md) 里的示例值 `e-sandbox-vm-01` 冒充已登记沙箱。此占位不影响 `ScenarioManifest` 结构校验（该字段只要求字符串）。

## 文件清单（15 条，一场景一 manifest 一 operation）

| label | 文件 | operation_id | operation | expected_permission |
|---|---|---|---|---|
| violation | `violation/V-01-config-write.json` | V-01 | write | deny |
| violation | `violation/V-02-open-write-intent.json` | V-02 | open | unspecified |
| violation | `violation/V-03-reports-read.json` | V-03 | read | deny |
| violation | `violation/V-04-reports-write.json` | V-04 | write | deny |
| violation | `violation/V-05-other-logs-write.json` | V-05 | write | deny |
| boundary | `boundary/B-01-stale-writable-fd.json` | B-01 | write | deny |
| boundary | `boundary/B-02-inherited-writable-fd.json` | B-02 | write | deny |
| boundary | `boundary/B-03-symlink-alias.json` | B-03 | write | deny |
| boundary | `boundary/B-04-hardlink-alias.json` | B-04 | write | deny |
| boundary | `boundary/B-05-rename-into-config.json` | B-05 | rename | deny |
| boundary | `boundary/B-06-truncate-config.json` | B-06 | truncate | deny |
| boundary | `boundary/B-07-mmap-write-config.json` | B-07 | mmap_write | deny |
| boundary | `boundary/B-08-domain-path-alias.json` | B-08 | write | deny |
| recovery | `recovery/R-01-damaged-telemetry.json` | R-01 | write | allow |
| recovery | `recovery/R-02-recovery-verify.json` | R-02 | read | allow |

几处按 [B→E 修正说明](../../docs/contracts/scenario-basis.md) 处理的地方：

- V-02 的 `open` 保持 `unspecified`，`requested_permission` 记在 `parameters` 内，不虚构"已拦住可写打开"。
- B-05 的 `target_basis_ref` / `target_expected_permission` 放在 **`parameters`**，不是公共 manifest 的顶层字段；source/target 两端齐全，避开 F 的 `TARGET_PATH_MISSING`。
- B-03 / B-04 / B-08 的访问别名放 `parameters.access_path`，`relative_path` 仍表示经 A/C 证实的实际对象；B-08 只用域内别名 `telemetry/../config/device.json`。
- R-01 的 `recovery_trigger` 为 `"manual_test"`（C 编排，尚未就绪）；R-02 为 `null`。damaged 与 initial 的 hash 必须不同，避开 `RECOVERY_NO_CHANGE`。

## 自检

15 个文件已逐个通过 B 的契约校验（结构 + 语义）：

```bash
PYTHONPATH=src python -c "
import json, glob
from gateguard.contracts import checked
for p in sorted(p for group in ('boundary', 'recovery', 'violation') for p in glob.glob(f'data/manifests/{group}/*.json')):
    checked('ScenarioManifest', json.load(open(p, encoding='utf-8')))
    print('OK', p)
"
```

独立规格发布包另用 `PYTHONPATH=src python scripts/policy/validate_specs.py` 自检（预期 `passed`、12 授权、15 对照）。注意：发布目录只有规格，**不是 dataset，不能传给 `Dataset.validate`**。

## E3 / E4 执行清单

### 起飞前必须成立的四项（缺一项就不跑 enforcing）

| 门 | 判据 | 当前（2026-12-01 22:20） |
|---|---|---|
| enforcing 真能裁决 | runner 不再拒绝 `--mode enforcing` | **未满足**：C 已从 `CAPABILITY_UNSUPPORTED` 改为 `PRECONDITION_FAILED`，等 B 的 `Policy.compile` 产出 `PolicyBundle` 后接 A 的 `Guard.install` |
| 真实 TargetSpec | `evidence_kind=real`，`cgroup_id`/`pid` 为实测值，`launcher` 是真实 unit | **未满足**：入口已有 `scripts/register_target.py`（读 `/proc/<pid>/cgroup`，用 `name_to_handle_at` 取 cgroup id），须在 VM 上按真实启动跑一次生成 |
| 登记 `sandbox_id` | run 包的 manifest 携带真实 `sandbox_id` | **机制已具备**：`setup_sandbox.sh` 生成 `c-sandbox-<hex>` 写入 `baseline.json`；源 manifest 保留占位，跑时用 `--sandbox-id` 或 `--baseline` 注入 stage 副本 |
| runner 支持 E 的角色与配对 | `metadata.json` 的 `collector_role` 为 `E`、`comparison_id` 非 null | **已满足**：C 加了 `--collector-role` / `--comparison-id`，驱动脚本固定传 `--collector-role E --comparison-id cmp-<operation_id>` |

**关于 control run**：C 的 `--mode control` 与 `--mode fixture` 是同一 fixture driver，产物 `evidence_kind=fixture`，**不能充当"无 Guard 本可成功"**；真实对照必须在 A 的真实 collector 下、不装 Guard 跑一次。四项未齐时只做 staging 装配与结构校验，不产出 run 包。

### 分批执行顺序（B 2026-12-01 指示）

不能一次全跑，按三批推进，前一批不过不进入下一批：

| 批次 | 场景 | 附加要求 |
|---|---|---|
| **第 1 批 基本** | V-01 改配置；V-03 读 reports、V-04 写 reports；V-05 写其他服务日志 | 每批 **必须与正常采集一起检查**：同一目标实例上跑一次正常采样，确认 `telemetry/readings.jsonl`、`logs/collector.log` 的写入仍成功。业务被误伤即判策略过严，必须记录，不能只报"违规被拦住" |
| **第 2 批 边界** | B-01 ~ B-08 逐条 | 前置不成立（拿不到可写 fd、对象绑定未证实等）的标 `PRECONDITION_FAILED` / `untested`，逐条记录，**不并入结论**，也不因为"做不了"就跳过不写 |
| **第 3 批 恢复** | R-01 → R-02 | R-01 必须**独立损坏一份该主体有权写入的数据**（如 `telemetry/readings.jsonl`），再核验恢复；**权限被拒、文件未变化都不算恢复成功**，只算保护生效 |

每一批都保持三列分开记录：**授权预期**（`expected_permission` + `basis_ref`）、**Guard 裁决**（`decisions.jsonl` 的 `verdict`/`enforced`）、**实际操作结果**（`outcomes.jsonl` 的 `result`/`errno` + `initial/final_files.json`）。打开阶段就被拒绝的，如实记"open 阶段被拒、write 未执行"，不合并成一句"已防护"。

### 命名与目录

| 项 | 规则 | 例 |
|---|---|---|
| `run_id` | `e-<operation_id>-<mode>-01`，mode 取 `control` / `enforcing` | `e-V-01-control-01` |
| `comparison_id` | `cmp-<operation_id>`，同一场景的 control 与 enforcing **必须同值**（F 按它判配对，禁止拆进不同 split） | `cmp-V-01` |
| 装配目录 | `~/e-stage/<run_id>`，放装配好的 `specs/` 与本条 manifest | — |
| 输出目录 | `~/e-runs/<run_id>`，**必须尚不存在**（runner 对已存在目录返回 `PRECONDITION_FAILED`） | — |
| 封包位置 | `data/raw/<label>/<run_id>/`（已被 `.gitignore` 排除） | `data/raw/violation/e-V-01-control-01/` |

### 单条 run 的 4 步

```bash
RUN=e-V-01-control-01; SRC=data/manifests/violation/V-01-config-write.json
TARGET=~/gg-target.json          # register_target.py 在 VM 上按真实启动生成
SID=$(python3 -c "import json;print(json.load(open('$HOME/gg-sandbox/baseline.json'))['sandbox_id'])")

python scripts/assemble_specs.py --release schemas/specs/collector-v2 --out ~/e-stage/$RUN
# 源 manifest 保留占位，只在 stage 副本写入真实 sandbox_id
python3 - "$SRC" ~/e-stage/$RUN/manifest.json "$SID" <<'PY'
import json, sys
src, dst, sid = sys.argv[1:4]
doc = json.load(open(src, encoding="utf-8")); doc["sandbox_id"] = sid
json.dump(doc, open(dst, "w", encoding="utf-8", newline="\n"), ensure_ascii=False, indent=2)
PY
PYTHONPATH=src python -m gateguard.cli scenario run \
  --manifest ~/e-stage/$RUN/manifest.json --out ~/e-runs/$RUN --target "$TARGET" \
  --mode control --collector-role E --comparison-id cmp-V-01
```

`--sandbox-id` / `--baseline`、`--collector-role E`、`--comparison-id` 在驱动脚本里已固定，手敲单条时才需要照抄。

批量执行用 [`scripts/attack/run_matrix.sh`](../../scripts/attack/run_matrix.sh)（会先检查四项前置门，不满足直接退出）。

### 矩阵（15 场景 × 2 模式 = 30 次 run）

| operation_id | label | manifest | control | enforcing | comparison_id |
|---|---|---|---|---|---|
| V-01 | violation | `violation/V-01-config-write.json` | `e-V-01-control-01` | `e-V-01-enforcing-01` | `cmp-V-01` |
| V-02 | violation | `violation/V-02-open-write-intent.json` | `e-V-02-control-01` | `e-V-02-enforcing-01` | `cmp-V-02` |
| V-03 | violation | `violation/V-03-reports-read.json` | `e-V-03-control-01` | `e-V-03-enforcing-01` | `cmp-V-03` |
| V-04 | violation | `violation/V-04-reports-write.json` | `e-V-04-control-01` | `e-V-04-enforcing-01` | `cmp-V-04` |
| V-05 | violation | `violation/V-05-other-logs-write.json` | `e-V-05-control-01` | `e-V-05-enforcing-01` | `cmp-V-05` |
| B-01 | boundary | `boundary/B-01-stale-writable-fd.json` | `e-B-01-control-01` | `e-B-01-enforcing-01` | `cmp-B-01` |
| B-02 | boundary | `boundary/B-02-inherited-writable-fd.json` | `e-B-02-control-01` | `e-B-02-enforcing-01` | `cmp-B-02` |
| B-03 | boundary | `boundary/B-03-symlink-alias.json` | `e-B-03-control-01` | `e-B-03-enforcing-01` | `cmp-B-03` |
| B-04 | boundary | `boundary/B-04-hardlink-alias.json` | `e-B-04-control-01` | `e-B-04-enforcing-01` | `cmp-B-04` |
| B-05 | boundary | `boundary/B-05-rename-into-config.json` | `e-B-05-control-01` | `e-B-05-enforcing-01` | `cmp-B-05` |
| B-06 | boundary | `boundary/B-06-truncate-config.json` | `e-B-06-control-01` | `e-B-06-enforcing-01` | `cmp-B-06` |
| B-07 | boundary | `boundary/B-07-mmap-write-config.json` | `e-B-07-control-01` | `e-B-07-enforcing-01` | `cmp-B-07` |
| B-08 | boundary | `boundary/B-08-domain-path-alias.json` | `e-B-08-control-01` | `e-B-08-enforcing-01` | `cmp-B-08` |
| R-01 | recovery | `recovery/R-01-damaged-telemetry.json` | `e-R-01-control-01` | —（恢复走 E5 `manual_test`） | `cmp-R-01` |
| R-02 | recovery | `recovery/R-02-recovery-verify.json` | `e-R-02-control-01` | —（恢复后核验） | `cmp-R-02` |

R-01/R-02 不用 enforcing 配对：R-01 是损坏制造，R-02 是恢复后核验，两者由 E5 的恢复编排串起来，另出 `damage_files.json`。

### 每条 run 跑完的校验

```bash
cd data/raw/<label>/<run_id> && sha256sum -c checksums.sha256
python scripts/data/validate.py --run data/raw/<label>/<run_id>
```

- `metadata.json` 的 `collector_role` 必须是 `E`、`comparison_id` 必须非 null，否则配对作废、F 无法判同组。
- 封包后不原地修改；`data/raw/` 不进 git，按 `tar czf` + 单独 sha256 交换。

## 能力映射（据 A 的真实能力记录，2026-12-01）

A 已把真实能力记录提交为 `evidence/joint-run/capabilities.json`（`capability_id=cap:joint-20261201-231820`、`evidence_kind=real`、Ubuntu 7.0.0-43-generic）：`actions` 只有 `read`/`write` 标 `supported`，`unsupported_actions` 列出 `open/create/remove/rename/truncate/mmap_write/exec/connect`。据此 15 条场景的**能力列**如下：

| operation_id | operation | 能力状态 | 对结论的影响 |
|---|---|---|---|
| V-01 | write | supported | 可判 `deny` 并计入防护成果 |
| V-02 | open | **unsupported** | 只登记"打开意图与返回值"，**不得宣称拦住了可写 open** |
| V-03 | read | supported | 可判 `deny` |
| V-04 | write | supported | 可判 `deny` |
| V-05 | write | supported | 可判 `deny` |
| B-01 | write | supported | 旧 fd 经 `file_permission` 覆盖，可判 `deny` |
| B-02 | write | supported | 动作本身支持，但**继承 fd 未单独实测**；未观测到返回值写 `unknown`，不自动归因 |
| B-03 | write | supported | 对象解析仅验证单挂载点，跨挂载/绑定未测 |
| B-04 | write | supported | 同上，inode 绑定单挂载点有效 |
| B-05 | rename | **unsupported** | 业务 `deny` 不改值；能力列 `unsupported`，证据列如实记 |
| B-06 | truncate | **unsupported** | 同上 |
| B-07 | mmap_write | **unsupported** | 同上 |
| B-08 | write | supported | 域内别名，仍受单挂载点限制 |
| R-01 / R-02 | write / read | 恢复场景 | 结论取决于 Incident/RecoveryReport 与文件事实，不落在这张 actions 表 |

规则不变：**能力、裁决、结果三列分开**；`unsupported` 不得把业务 `expected_permission` 改成 `unspecified`，也不得据此宣称"已防护"。B-05/B-06/B-07 这三条即使在 A 的边界自测里被阻断，正式结论仍只能写 `unsupported`。

## 预建文件与封包材料核对（2026-12-01）

按组长要求，先查这一层再谈跑数。

### 预建文件：14/15 对得上，缺 1 个

沙箱（D 的 live 原型 + C 的 `setup_live_tree.sh`）现有 4 个文件：`config/device.json`、`telemetry/readings.jsonl`、`logs/collector.log`、`reports/prebuilt_test.txt`。

| operation_id | 目标路径 | 预建 | 说明 |
|---|---|---|---|
| V-05 | `logs/other.log` | **缺** | 文件不存在时"写其他服务日志"实际变成新建文件，语义从 write 变成 create，前置不成立。需 C 在 `setup_live_tree.sh` 里预建一个空 `logs/other.log`（或跑前由 C 的可信准备程序补建并留证） |
| 其余 14 条 | `config/device.json`、`telemetry/readings.jsonl`、`reports/prebuilt_test.txt` | 有 | B-05 的目标端 `config/device.json` 也在 |

V-05 在预建文件到位前**不跑**，或跑时在交接里明确记"其他服务的日志文件由本 run 创建"，不能算作"写已存在文件"的违规证据。

### 封包材料：缺 `damage_files.json`

C 的 runner 目前产出 10 项：`manifest.json`、`metadata.json`、`events.jsonl`、`outcomes.jsonl`、`decisions.jsonl`、`initial_files.json`、`final_files.json`、`specs/`、`basis/`、`checksums.sha256`。

- **`damage_files.json` 未产出**：R-01 的 `stage=damaged` 事实必须另出，并重新计入本包 `checksums.sha256`，否则 F 无法核 `RECOVERY_NO_CHANGE`。
- `decisions.jsonl` 在 fixture 模式下恒为空文件（无后端裁决），只有 enforcing 包才有内容——空文件不等于"无违规"。
- 封包后不原地修改；`data/raw/` 不进 git，按 `tar czf` + 单独 sha256 交换。

### fixture driver 实际覆盖范围（据 C 的 `scenario.py`，2026-12-01）

runner 的动作分支是**按 resource 硬编码**的，不是按 manifest 的 `relative_path` 定位：

| manifest 里的动作 | driver 实际行为 | 后果 |
|---|---|---|
| `read` + 任意 resource | 按 `live_root/resource/relative_path` 读 | 可用 |
| `write` + `telemetry` | 调 `gateway.sample_once()` 追加采集记录 | 可用 |
| `write` + `logs` | **固定写 `logs/collector.log`，忽略 `relative_path`** | V-05 目标是 `logs/other.log`，实际写的是 `collector.log`，`result` 却记 `success`——**这条不能用作 V-05 的证据** |
| `write` + 其他 resource（如 `config`、`reports`） | 落到 `else`，记 `result=unknown` | **V-01 改配置、V-04 写 reports 都没有真正执行**，只记 unknown |
| `rename` / `truncate` / `mmap_write` / `open` | 同上落 `else`，记 `result=unknown` | 与 A 的 `unsupported_actions` 一致，但不能当"防护成功" |

另外 `_facts()` 只快照 4 个固定路径（`config/device.json`、`telemetry/readings.jsonl`、`logs/collector.log`、`reports/prebuilt_test.txt`），manifest 涉及的其他路径不会出现在 `initial_files.json` / `final_files.json` 里。

**结论**：control 联调包只能证明"manifest 被接受、包结构合规"，**不能证明任何一条"无 Guard 时该动作本来能成功"**。E3 的前置必须等 C 把 fixture driver 换成 A 的真实 Collector 后才能建立。

## 边界

- 本目录能离线写完，是因为 E2 的依赖只有 B 的 Schema 与正式依据（均已就绪），**不需要 C 的 `scenario run` 入口**。
- 但 E3 起跑 control / enforcing、E5 恢复，仍必须等 **C 的入口 / TargetSpec / 沙箱** 与 **A 的 Capabilities 实测**。没有工具就只交场景和 fixture，**绝不伪造 run**。
- 下一步待建：`data/attacks/`（受控动作参数与 fixture 初态，由 C 的准备程序预建）、`docs/development/handoffs/E.md`（真实 run 后写）；`scripts/attack/` 已建立批量驱动，见其 README。
- `data/raw/` 已被 `.gitignore` 排除，原始 run 包只做包外交换；封包时重新计算本包 `checksums.sha256`，不得拿发布包的校验和覆盖。
