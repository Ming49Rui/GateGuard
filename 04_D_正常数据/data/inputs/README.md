# data/inputs — D 的电力业务输入（synthetic）

本目录由 `04_D_正常数据/scripts/data/prepare_power.py inputs` 生成，任务 **D** 维护。
全部记录为 **synthetic**（合成），不对应任何真实变电站、电缆或电表；`device_id` 只是
命名，**不产生任何主机权限**，电压电流异常也不当作越权证据。

正式字段与单位以 [08 接口与数据契约](../../../GateGuard_Agent提示词/08_接口与数据契约.md) §3、
[12 数据交接规范](../../../GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md) §3.1 为准。

## 三个输入包

| input_id | 记录数 | 设备 | 时段（UTC） | 间隔 | quality（valid/missing/invalid） | 用途 |
|---|---|---|---|---|---|---|
| `pwr-n1-train-001` | 240 | meter-01/02 | 2026-11-24 起 2 天 | 900 s | 240 / 0 / 0 | 正常生命周期与持续采样主输入（启动、重启共用） |
| `pwr-n2-holdout-001` | 96 | meter-01/02 | 2026-11-26 起 1 天 | 900 s | 83 / 8 / 5 | 独立正常检查：不参与规则生成 |
| `pwr-n3-short-001` | 24 | meter-01/02 | 2026-11-27 12:00 起 6 小时 | 900 s | 22 / 2 / 0 | 换输入场景：时段、量级、电流都不同 |

`readings.jsonl` 的小写 SHA-256：

| input_id | readings.jsonl | source CSV |
|---|---|---|
| `pwr-n1-train-001` | `ae35264a47178c2d712868fc716538bb543bac16de3026d830b37024de50f0dd` | `616d0c6d1b1280f496f60b104816f0fc08d1cd087e563c619dd997d224925ffe` |
| `pwr-n2-holdout-001` | `6f40ac0a9ba89f7db5eba4a9ca0b3469c48675e4465efce72e14216b27f55208` | `acf4c6042cbcd57656232bb4ce31d80cd77fd19e53bd8e24100bbd8caf118a10` |
| `pwr-n3-short-001` | `346b3fa19a2a24ddf71f69d6ddd033ce42a7039d03ae550fc19ee4e533e88dc4` | `9085d9dba9145e2ca87c7830bfa25b3aafcc918f86223f86f5458f8c232d3c34` |

## 每个输入包的结构

```text
data/inputs/<input_id>/
  source/power-source.csv      # 合成“原始”CSV，保真保留；字段名为 8 个规定字段
  readings.jsonl               # 规范导出：UTF-8、LF、每行一条记录（首轮交换格式）
  record-map.jsonl             # CSV 行号 ↔ record_id ↔ JSONL 行号 的映射
  input-provenance.json        # 来源、许可、hash、字段映射、单位、时区、缺失处理、生成器/seed
  live/config/device.json      # 预建：采集器读取的设备/采样配置
  live/telemetry/readings.jsonl# 预建：空文件（不要求 create 能力）
  live/logs/collector.log      # 预建：空文件
  live/reports/prebuilt_test.txt  # 预建：职责外测试资源，normal 场景不访问
  checksums.sha256
```

`live/` 与分发版 v1.0 §3.2 的四个根一一对应：`config / telemetry / logs / reports`。
其中 `reports` 是**职责外资源**，normal 场景全程不访问；E 的违规/边界场景可以拿它当
职责外目标，但要用 E 自己的 manifest 与独立预期，不能把本文件当权限依据。

**这四份预建文件是 D 给 C 的初态原型**，正式运行时必须由 C 的“可信准备程序”产出
（v1.0 §3.3：日志/配置/数据的准备属管理员准备动作，不能算成 collector 的正常权限需求）。
D 生成它们只是为了“场景只做读写、不需要 create 能力”这条能被提前验证。

`live/` 是给 C 的预建初始状态：config/telemetry/logs 三个文件都已存在，场景只做读写，
不需要新建文件（08 §9.2 的 create 能力留到业务真有需要时再加）。其中
`live/telemetry/readings.jsonl` 与 `live/logs/collector.log` 是 **0 字节的预建空文件**——
“文件已存在、还没有记录”，配合其他角色验证“不需要 create 权限”；空不等于缺测，
缺测是 `readings.jsonl` 里 `quality=missing` 且三个电量为 null 的记录。

## 字段与数值规则

| 字段 | 规则 |
|---|---|
| `record_id` | 形如 `<input_id>-0001`，在本输入包内唯一 |
| `source_time` | UTC ISO 8601、`Z` 结尾；按 900 s 严格递增，未做时区换算 |
| `device_id` | `meter-01` / `meter-02`，固定命名；不映射真实设备 |
| `voltage_v` / `current_a` | 伏特 / 安培；在设备基准上做有界随机游走（214–236 V、0.15–9.5 A） |
| `active_power_kw` | 千瓦；**由生成器独立采样，不由 U×I 推算，也没有假设功率因数为 1** |
| `quality` | `valid` / `missing` / `invalid` |
| `source_type` | 固定 `synthetic` |

缺测与非法输入的处理方式（场景固定，不是临时决定）：

- `missing`：三个电量字段都写 **null**（JSONL）/ 空字段（CSV），不写 `""`、不补 `0`；
- `invalid`：保留观测到的原值（如超量程的 61.5 A），只把 `quality` 标成 `invalid`，
  不改写数值掩盖问题；
- 两种情况**都保留记录**，不因规则效果或后续质检删行。

## 复现

```powershell
$env:PYTHONUTF8 = '1'
python 04_D_正常数据/scripts/data/prepare_power.py inputs            # 已存在会拒绝，避免误覆盖
python 04_D_正常数据/scripts/data/prepare_power.py inputs --force    # 明确要重建
python 04_D_正常数据/scripts/data/prepare_power.py verify            # 重建比对 + 字段/时间/唯一性自检
```

生成器不使用 `random` 模块，seed 与算法固定，因此同一份输入可逐字节重建；`verify`
会重建并比对 `readings.jsonl`、CSV、行映射与 provenance 的字节。

## 交给谁

- **C**：`live/` 下的预建配置与空文件、`readings.jsonl` 作为采集器输入；
- **F**：`readings.jsonl` 与 `input-provenance.json` 作为业务载荷与来源说明；
- **B**：设备/时段/质量分布仅作业务覆盖说明，不用于推导权限；
- **E**：`pwr-n2-holdout-001` 的缺测/非法行可作“被允许写入但内容不合业务约束”的素材
  （E 自己的损坏实验仍需独立 manifest，且不能把本目录当越权证据）。

## 边界

公开数据（UCI / pandapower）属于后续可选扩展，接入时必须在此登记真实 URL、许可、
时区、单位公式与缺失量，并生成新的 `input_id`；**不能用合成数据冒充公开数据回放**，
也不能把 public replay 说成当前真实设备。
