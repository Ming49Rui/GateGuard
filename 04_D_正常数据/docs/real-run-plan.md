# D 真实运行计划（fixture → Linux 真实正常 run）

文档版本 3.2，数据 schema 3.1，更新 2026-12-01。对应组长 2026-12-01 给 D 的指令：
把已有正常 fixture 转为真实 Linux 正常运行数据，先交小批完整包，F 检查通过后再扩大。

## 1 目标与两个阶段

| 阶段 | 目的 | 通过判据 | 依赖 |
|---|---|---|---|
| **control（先做）** | 证明真实 Linux 上业务能跑通、采集完整 | 事件是 `evidence_kind=real`、采集文件有新增记录、outcomes 全部 success、checksums 通过 | C 的 `scenario run`（已有代码）、A 的 collector（已有代码） |
| **enforcing（后做）** | 证明正常业务没被误拦 | decisions 里 normal 动作 **0 条 deny/would_deny**，且业务记录照常新增 | B 的 `Policy.compile` + A 的 `Guard.install` |

**control 阶段不能证明"没有误拦截"**——没开 Guard 就没有裁决记录。这一点已写进检查器的 warning，
交接时不要把它说成"已验证无拦截"。

## 2 给 C 的对接契约（按 `src/gateguard/scenario.py` 的实际行为）

C 的命令：

```bash
python -m gateguard.cli scenario run \
  --manifest  <bundle>/manifest.json \
  --out      <live 之外的新目录>/<run_id> \
  --target   <C 填好的 target.json> \
  --mode control --collector-role D
```

C 的 runner 会**从 manifest 同目录**解析下面这些，所以场景包必须是这个形状：

```text
04_D_正常数据/data/run-bundles/<run_id>/
  manifest.json          # spec_refs 指向 specs/；operations 是业务动作
  specs/*.json           # 五份规格载荷（D 已放好，字节与 B 的 fixture 规格一致）
  basis/collector-duty.md# 规格 basis_refs 的 source，缺了 C 直接报 basis source missing
  inputs/readings.jsonl  # 只放电力输入
  target.template.json   # 模板，C 用真实登记值替换后保存为 target.json
  README.md
```

四条必须遵守：

1. **`inputs/` 只放 `readings.jsonl`**。C 会把 `inputs/` 下**每个文件**登记成一条
   `metadata.input_refs`（id 形如 `input:inputs/device.json`）。一旦把预建配置放进去，
   F/B 的"同 input id/hash 即同源"分组会把多个 run 连成一个连通组，划分 train/validation
   时报 `GROUP_SPLIT_CONFLICT`（这是 F 已经报过的真实问题）。
2. **`target.json` 必须用真实登记值**：`instance_id`、`cgroup_path`、`cgroup_id`、
   `launch_info.launcher`、`launch_info.live_root`。模板里的 `/srv/gateguard/live` 只是占位。
3. **live 根下的四个预建文件**由 C 的准备程序生成（D 的 `data/inputs/<input_id>/live/`
   是原型）：`config/device.json`、`telemetry/readings.jsonl`（重启场景预置前 N 条）、
   `logs/collector.log`、`reports/prebuilt_test.txt`。
4. `--mode enforcing` 现在会被 C 拒绝（要 B 的 bundle + A 的安装），所以真实 batch 先跑
   `--mode control`。

## 3 场景清单（与 `data/run-bundles/` 一一对应）

| run_id | 场景 | 输入 | 业务动作 | 采集最终条数 | 预置初始条数 |
|---|---|---|---|---|---|
| `normal-start-001` | 启动 + 持续采样 + 低频重载 | `pwr-n1-train-001` | 9 | 240 | 0 |
| `normal-restart-001` | 停止后重启、续号、新实例 | `pwr-n1-train-001` | 7 | 24 | 8 |
| `normal-input-switch-001` | 换输入 | `pwr-n3-short-001` | 7 | 24 | 0 |
| `normal-holdout-001` | 独立正常检查 | `pwr-n2-holdout-001` | 6 | 96 | 0 |

先跑 **`normal-start-001` 一个**（最小完整包），通过后再跑其余三个。

## 4 D 的验收顺序

C 跑完、`out` 目录还在 Linux 上时，先做两件事：

1. 把包拷回 Windows（`data/raw/normal/<run_id>`，按 hash 交换，不要原地改）；
2. 跑 D 的检查器：

```powershell
$env:PYTHONUTF8 = '1'
python 04_D_正常数据/scripts/data/check_real_run.py `
  --run 04_D_正常数据/data/raw/normal/normal-start-001 `
  --expected-input pwr-n1-train-001 `
  --json tmp/d-real-check.json
```

它会核对 10 项，其中三项是组长点名要的：

| 检查项 | 含义 | FAIL 说明 |
|---|---|---|
| `evidence_real` | 全部事件 `evidence_kind=real` | 还是 fixture，不能当真实数据 |
| `new_samples` | `final_files` 的 telemetry `business_sequence` 比 `initial_files` 大 | 业务没产生新采样 |
| `no_false_block` | decisions 里 normal 动作没有 deny/would_deny | 疑似误拦截（未开 Guard 时该项 `not_checked`） |
| `metadata_provenance` | code_commit 或 source_archive_ref、os_info 非 fixture、target 是 real | 追溯不了版本/目标 |
| `input_refs` | 恰好 1 条、不是 device.json | 会引发 F 的连通组问题 |

## 5 组长要求的字段，落在包内哪里

| 组长要求 | 落点 |
|---|---|
| 输入来源 | `metadata.input_refs`（含 sha256）+ 拷回的 `inputs/readings.jsonl` + 输入包 `input-provenance.json` |
| 代码版本 | `metadata.code_commit`（未提交时 `source_archive_ref`） |
| 目标登记 | `metadata.target`（TargetSpec：service/instance/cgroup/launch_info） |
| 规格引用 | `manifest.json` 的 `spec_refs`（五项 `{id,version,path,sha256}`）+ 包内 `specs/` |
| 原始事件 | `events.jsonl`（A 采集，`evidence_kind=real`） |
| 实际操作结果 | `outcomes.jsonl`（C 的实际结果，不是 Guard 裁决） |
| 初始/最终文件事实 | `initial_files.json` / `final_files.json`（含 `content_sha256`、`business_sequence`） |
| checksum | `checksums.sha256`（覆盖全部载荷，不含自身） |

## 6 未完成 / 依赖

- **A**：真实 collector 产出的事件（含 BPF 序号、真实 PID/cgroup/clock/errno）——现在 C 的
  runner 写的是它自己的 Gateway 模拟动作，`evidence_kind` 取决于 A 的采集器是否接入；
- **B**：`Policy.compile` 的 bundle 与 map ABI，enforcing 阶段才需要；
- **C**：live 根预建、target 真实登记、run 目录位置（建议 `data/raw/normal/<run_id>`，
  但按组长"先放 D 文件夹"的约定，暂由 D 侧汇总）；
- **F**：拿到真实包后做正式质检与切分；本批真实 run 才是 train/validation 的来源，
  fixture 只作管道联调。
- **D 自己**：真实包回来后更新 `docs/handoffs/D.md` 的 run 清单与 hash，并把
  `data-normal.md` 里"未检查"的"真实采集"一项改掉——**只有真包才改**。
