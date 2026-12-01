# scripts/attack/ — E 场景批量驱动

任务编号 **E**。本目录只做一件事：把 `data/manifests/` 下 15 条场景按 E3/E4 的矩阵跑成 run 包。场景设计与预期在 [docs/attack-scenarios.md](../../docs/attack-scenarios.md)，manifest 索引与矩阵在 [data/manifests/README.md](../../data/manifests/README.md)。

## 用法

```bash
# 1. 只检查路径与前置门，不写任何文件
scripts/attack/run_matrix.sh --mode control --target examples/power_gateway/target.json --dry-run

# 2. 单条试跑
scripts/attack/run_matrix.sh --mode control --target <TargetSpec> --only V-01

# 3. 全量 enforcing（前置门必须全过，否则退出码 3）
scripts/attack/run_matrix.sh --mode enforcing --target <real TargetSpec>
```

| 参数 | 说明 |
|---|---|
| `--mode` | `control`（无 Guard 对照）/ `enforcing`（装 Guard 后裁决） |
| `--target` | C/A 登记或填好的 `TargetSpec`；`enforcing` 要求 `launch_info.evidence_kind=real` |
| `--only` | 只跑指定 `operation_id`，逗号分隔，如 `V-01,B-02` |
| `--dry-run` | 只打印 stage/out 路径与前置门状态 |
| `--allow-incomplete` | 前置门未过也跑，产物**仅管道联调**，不得当 E3/E4 证据 |

## 脚本自动检查的四项前置门

1. `src/gateguard/scenario.py` 是否仍对 `--mode enforcing` 抛 `CAPABILITY_UNSUPPORTED`；
2. `enforcing` 时 `TargetSpec` 的 `evidence_kind` 是否为 `real`；
3. manifest 的 `sandbox_id` 是否仍是 `PENDING_C_REGISTERED_SANDBOX` 占位；
4. runner 的 `metadata.json` 是否仍硬写 `collector_role="D"`、`comparison_id=null`。

任一不满足时：`--dry-run` 只打印；正常执行退出码 3，不产出 run 包。

## 目录约定

- 装配目录 `~/e-stage/<run_id>`：`assemble_specs.py` 生成的 `specs/` + 本条 `manifest.json`（规格从 manifest 所在目录解析）；
- 输出目录 `~/e-runs/<run_id>`：**必须尚不存在**（runner 对已存在目录返回 `PRECONDITION_FAILED`）；
- `run_id` = `e-<operation_id>-<mode>-01`；`data/manifests/README.md` 的矩阵里有全部 30 条对照；
- 恢复场景（R-01/R-02）不走 `enforcing` 配对，脚本会跳过。

## 当前状态（2026-12-01）

- `--dry-run` 已在本机验证：15 条路径全部可解析，四项前置门当前 3 项未过（enforcing 未接、sandbox 未登记、runner 未支持 E 角色与配对）。
- **真实执行尚未跑过**：等 C 接上 `enforcing` 与登记沙箱、A 给出真实 TargetSpec 后，在 Ubuntu 上跑。脚本在 Windows 上无法完成装配——`assemble_specs.py` 按原始字节核 sha256，CRLF 检出会直接报 `sha256 mismatch`。
- 封包：run 完成后落到 `data/raw/<label>/<run_id>/`（`.gitignore` 已排除），`tar czf` + 单独 sha256 交换，不原地改包。
