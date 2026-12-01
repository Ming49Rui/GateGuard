# data/raw/normal — D 的 run 包（当前全部是 fixture）

**这里的四个包都是 fixture，不是真实 Linux 采集结果。** 每个包的 `metadata.notes`
都写着 `FIXTURE / synthetic only`，`evidence_kind` 全部是 `fixture`，`pid`/`tgid`/
`starttime`/`cgroup_id` 一律 null（没有真实进程可观测，不编造 PID）。

它们在版本库里的原因：让组长/B/C/F 不用先跑生成器就能直接打开、质检、对照字段；
真实 run 必须由 A 的采集器 + C 的场景入口在登记的 Ubuntu 虚拟机里重新采集，本目录
届时换成 `evidence_kind=real` 的新包（或按团队约定另存），不能把 fixture 升级为实测证据。

| run_id | 场景 | 事件 | 采集条数 | `checksums.sha256` 的 SHA-256 |
|---|---|---|---|---|
| `normal-start-001` | 启动 + 持续采样 | 18 | 240 | `ea0f7c80ba056d22edbd96b7612aa2f2d432b4fd2fddf102b73a62c525db4a7b` |
| `normal-restart-001` | 停止/重启 | 14 | 24 | `432f3e964e3fd53e068d33166a7dc372c5b30e2fdab4929f3122ce3468f4b885` |
| `normal-input-switch-001` | 换输入 | 14 | 24 | `4e146014a96775fcc2f9755d786071c64e8d1bfe8616ffee5304e3bf772fc679` |
| `normal-holdout-001` | 独立正常检查 | 12 | 96 | `23b9e34d34e436210831fea0bbe07bb83769d931721a408c2d7db89f566a96cb` |

> **hash 以 `normal/index.json` 为准**：每次 `runs` 重建都会更新它（run_id、family、
> 事件数、采集条数、quality 计数、`checksums_sha256`）。本表是 2026-12-01 的快照；
> F 写 `dataset.json` 的 `run_refs[].sha256` 时直接取 `index.json` 里的值。

### 空文件不是失败

四个包里的 `decisions.jsonl` 都是 **0 字节**，这是 08 §4 / 12 §5 的要求：**未启用 Guard
时 decisions 是空文件**，原因和模式写在 `metadata.json`（`mode=learning`，`notes` 里有
一句“decisions.jsonl 是空文件：未启用 Guard…本批没有任何后端裁决”）。

同理，`data/inputs/<input_id>/live/telemetry/readings.jsonl` 与 `live/logs/collector.log`
也是 0 字节的**预建文件**：它们代表“文件已存在、还没有记录”，这样场景只做读写、
不需要 create 能力（12 §3.2）。空 ≠ 缺测，也不等于采集失败——真正表示缺测的是
`readings.jsonl` 里 `quality=missing` 且三个电量为 null 的记录。

## 包内结构

```text
data/raw/normal/<run_id>/
  events.jsonl          # 契约形状的观测样例（evidence_kind=fixture）
  decisions.jsonl       # 空文件：未启用 Guard，原因见 metadata.notes
  outcomes.jsonl        # 每个业务操作一条结果
  manifest.json         # 场景与独立授权预期
  metadata.json         # run/实例/seed/clock/输入 hash/采集摘要
  initial_files.json    # 初始文件事实
  final_files.json      # 场景结束后的文件事实
  specs/                # 五个规格载荷副本（与 data/manifests/normal/specs 同字节）
  basis/collector-duty.md   # 依据文档副本（B 的岗位表）
  inputs/               # 输入副本（readings.jsonl / device.json），用于核验 input_refs
  source/prepare_power.py   # 生成器源码归档，pin 住产出这个包的字节
  checksums.sha256
```

`final_files.json` 里采集文件的 hash 等于**输入 JSONL 前 N 条的字节**（缺测/非法行原样
保留），可以不解包就直接交叉核对；`initial_files.json` 在重启场景等于预建的前 8 条。

## 重建与核对

```powershell
$env:PYTHONUTF8 = '1'
python 04_D_正常数据/scripts/data/prepare_power.py runs --force
python 04_D_正常数据/scripts/data/prepare_power.py verify
```

`verify` 会核对 checksums、跑 F 的 `validate.py` 与 B 的模型校验，并把采集文件 hash
与输入重新算一遍。重建后上表的 checksum 应当不变；若变了，说明生成器版本变了，
需要同步更新本文件与 `docs/data-normal.md`、`docs/handoffs/D.md` 里的 hash。
