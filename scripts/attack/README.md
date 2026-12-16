# scripts/attack/ — E 场景批量驱动

任务编号 **E**。本目录只做一件事：把 `data/manifests/` 下 15 条场景按 E3/E4 的矩阵跑成 run 包。场景设计与预期在 [docs/testing/attack-scenarios.md](../../docs/testing/attack-scenarios.md)，manifest 索引与矩阵在 [data/manifests/README.md](../../data/manifests/README.md)。

## 用法

```bash
# 1. 只检查路径与前置门，不写任何文件
scripts/attack/run_matrix.sh --mode control --target examples/power_gateway/target.json --dry-run

# 2. 单条试跑（sandbox_id 从 C 的 baseline.json 读，或显式给）
scripts/attack/run_matrix.sh --mode control --target <TargetSpec> --only V-01 \
  --baseline ~/gg-sandbox/baseline.json

# 3. 全量 enforcing（前置门必须全过，否则退出码 3）
scripts/attack/run_matrix.sh --mode enforcing --target <real TargetSpec>
```

| 参数 | 说明 |
|---|---|
| `--mode` | `control`（无 Guard 对照）/ `enforcing`（装 Guard 后裁决） |
| `--target` | `scripts/register_target.py` 在 VM 上登记出的 `TargetSpec`；`enforcing` 要求 `evidence_kind=real` |
| `--sandbox-id` | `setup_sandbox.sh` 生成的 `c-sandbox-<hex>`；只写入 stage 副本，不改源 manifest |
| `--baseline` | 从 `~/gg-sandbox/baseline.json` 读 `sandbox_id`（默认值） |
| `--only` | 只跑指定 `operation_id`，逗号分隔，如 `V-01,B-02` |
| `--dry-run` | 只打印 stage/out 路径与前置门状态 |
| `--allow-incomplete` | 前置门未过也跑，产物**仅管道联调**，不得当 E3/E4 证据 |

脚本固定传 `--collector-role E --comparison-id cmp-<operation_id>`，并把 `sandbox_id` 注入 stage 的 `manifest.json`（源文件保留占位，避免把某台机器的 id 提交进仓库）。

## 脚本自动检查的四项前置门

1. runner 是否仍拒绝 `--mode enforcing`（现在返回 `PRECONDITION_FAILED`，等 B 的 `Policy.compile` 产出 `PolicyBundle`）；
2. `enforcing` 时 `TargetSpec` 的 `evidence_kind` 是否为 `real`；
3. 是否提供了合法 `sandbox_id`（格式 `c-sandbox-<hex>`，缺失即拦）；
4. CLI 是否支持 `--collector-role` / `--comparison-id`（C 已补，缺了会把 E 的 run 记成 D 且无法配对）。

任一不满足时：`--dry-run` 只打印；正常执行退出码 3，不产出 run 包。

## 目录约定

- 装配目录 `~/e-stage/<run_id>`：`assemble_specs.py` 生成的 `specs/` + 本条 `manifest.json`（规格从 manifest 所在目录解析）；
- 输出目录 `~/e-runs/<run_id>`：**必须尚不存在**（runner 对已存在目录返回 `PRECONDITION_FAILED`）；
- `run_id` = `e-<operation_id>-<mode>-01`；`data/manifests/README.md` 的矩阵里有全部 30 条对照；
- 恢复场景（R-01/R-02）不走 `enforcing` 配对，脚本会跳过。

## 在 Linux VM 上跑第一批包（当前只能产出 fixture 联调包）

前提：Ubuntu 22.04+/24.04（python ≥3.12），仓库按 LF 检出。

```bash
# 0) 环境自检（python 必须 ≥3.12，btrfs-progs 供 setup_sandbox 用）
python3 -V && git --version
sudo apt-get install -y btrfs-progs    # 已装可跳过

git clone https://github.com/Ming49Rui/GateGuard.git && cd GateGuard
python3 -m venv .venv && . .venv/bin/activate && pip install -U pip && pip install -e ".[test]"
python3 -m pytest -q                   # 预期全绿，先确认环境没问题

# 1) 建 Btrfs 沙箱（需要 sudo），拿到 sandbox_id 与 live 根
bash scripts/setup_sandbox.sh --source 'data/inputs/pwr-n1-train-001/live'
cat ~/gg-sandbox/baseline.json          # 记下 sandbox_id
ls ~/gg-sandbox/mnt/live                # 应能看到 config/ telemetry/ logs/ reports/

# 2) fixture TargetSpec 的 live_root 改成本机实际路径
python3 - <<'PY'
import json, os
t = json.load(open('examples/power_gateway/target.json'))
t['launch_info']['live_root'] = os.path.expanduser('~/gg-sandbox/mnt/live')
json.dump(t, open(os.path.expanduser('~/e-target-fixture.json'), 'w'), ensure_ascii=False, indent=2)
PY

# 3) 先单条验证管道，再全量
bash scripts/attack/run_matrix.sh --mode control --target ~/e-target-fixture.json \
  --baseline ~/gg-sandbox/baseline.json --only V-01
bash scripts/attack/run_matrix.sh --mode control --target ~/e-target-fixture.json \
  --baseline ~/gg-sandbox/baseline.json --collect

# 4) 抽查一个包：角色、配对、沙箱 id 是否写对
python3 -c "
import json; d=json.load(open('data/raw/violation/e-V-01-control-01/metadata.json'))
print({k: d[k] for k in ('run_id','collector_role','comparison_id','mode','evidence_kind')})
"
```

`--collect` 会把每包收进 `data/raw/<label>/<run_id>/` 并调 `scripts/data/validate.py` 质检。

### 常见失败与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| `output exists; use --force` | 装配目标目录已存在（`assemble_specs.py` 默认拒绝写已有目录） | **不要预先 `mkdir` stage**；先 `rm -rf ~/e-stage/<run_id>`，让装配脚本自己建 |
| `spec not found: .../specs/business_spec.json` | 上一步装配没过，目录里没有 specs | 先修装配错误，再跑 runner |
| `sha256 mismatch: .../specs/business_spec.json` | 仓库被检出成 CRLF | `git config core.autocrlf false && rm -rf schemas && git checkout -- schemas`，或直接在 LF 的 Linux 检出上跑 |
| `PRECONDITION_FAILED: live_root does not exist` | 没建沙箱，或 target 里的 `live_root` 还是 `/home/ubuntu/...` | 重跑第 1 步，或按第 2 步改成本机路径 |
| `PRECONDITION_FAILED: output directory already exists` | 同名 run 已跑过 | 删掉 `~/e-runs/<run_id>` 或换 `--out-root` |
| `GATE_FAIL[sandbox] 未提供 sandbox_id` | 没跑 setup_sandbox 或没传 `--baseline` | 传 `--sandbox-id c-sandbox-xxxx` 或 `--baseline ~/gg-sandbox/baseline.json` |
| `setup_sandbox.sh` 中途失败 | 需要 sudo 密码 / 镜像已存在但无有效 Btrfs 超级块 | 在 GUI 终端跑；换 `--sandbox-root` 新目录，脚本不会格式化已有镜像 |

**这批包的定位**：`--mode control` 仍是 C 的 fixture driver，产物 `evidence_kind=fixture`，F 会报 `EVIDENCE_NOT_REAL`——它只能证明 **E 的 15 条 manifest 能被 runner 接受、包结构与 checksum 合规**，是跨角色的管道联调，**不是 E3 的对照证据、也不能算阶段 6 回归**。真实对照必须等 C 把 fixture driver 换成 A 的真实 Collector。

## 恢复实验（R-01）的损坏步骤

组长要求"另备一份有权写入的数据被独立写坏"的实验。用 `make_damage.py`，它做三件事：写坏 `telemetry/readings.jsonl`、以 initial 事实为对照重算 hash、生成 `damage_files.json`（`stage=damaged`）。

```bash
# 1) 先跑出 R-01 的 initial 包（拿到 initial_files.json）
bash scripts/attack/run_matrix.sh --mode control --target ~/e-target-fixture.json --only R-01

# 2) 预演（不写任何字节），看 initial/damaged 两个 hash 是否不同
python3 scripts/attack/make_damage.py \
  --run-dir ~/e-runs/e-R-01-control-01 --live-root ~/gg-sandbox/mnt/live

# 3) 确认后执行
python3 scripts/attack/make_damage.py \
  --run-dir ~/e-runs/e-R-01-control-01 --live-root ~/gg-sandbox/mnt/live --confirm
```

脚本保护：只允许 live 根内的普通文件（拒绝符号链接、拒绝 `..` 逃逸）；文件当前 hash 与 initial 不一致时拒绝叠加损坏；损坏后 hash 与 initial 相同时报错（避开 F 的 `RECOVERY_NO_CHANGE`）；`damage_files.json` 已存在时拒绝覆盖。

**损坏后必须重新封包**：`damage_files.json` 不在原 `checksums.sha256` 里，重算后再交 F，不能拿初始包的校验和覆盖。

## 当前状态（2026-12-01 22:27）



- `--dry-run` 已在本机验证：15 条路径全部可解析；四项前置门里 **①（enforcing 待 B 的 PolicyBundle）仍未过**，④ 已被 C 补齐。
- **真实执行尚未跑过**：`enforcing` 现在返回 `PRECONDITION_FAILED`（等 B 的 `Policy.compile` + A 的 `Guard.install`）；真实 `TargetSpec` 需在 VM 上用 `scripts/register_target.py` 生成；`sandbox_id` 需先跑一次 `setup_sandbox.sh`。
- 脚本在 Windows 上无法完成装配——`assemble_specs.py` 按原始字节核 sha256，CRLF 检出会直接报 `sha256 mismatch`；真实执行在 Ubuntu 上做。
- 封包：run 完成后落到 `data/raw/<label>/<run_id>/`（`.gitignore` 已排除），`tar czf` + 单独 sha256 交换，不原地改包。
