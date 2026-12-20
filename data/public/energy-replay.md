# 变压器和风电时间窗

GateGuard 只在本地使用受控时间窗。两组数据都由采集程序接收回放，保留原生字段，不伪造电压或电流，也不作为授权依据。模拟电表和 UCI 数据继续走本机 Modbus TCP。ETT 与 Kelmarsh 使用应用层回放，未接入真实仪表。

## 第一步：准备 ETT

- [ETDataset 发布仓库](https://github.com/zhouhaoyi/ETDataset) 与 [ETTm1.csv](https://github.com/zhouhaoyi/ETDataset/blob/main/ETT-small/ETTm1.csv)。引用 Haoyi Zhou 等的 Informer（AAAI 2021）。本次通过 [jsDelivr 仓库镜像](https://cdn.jsdelivr.net/gh/zhouhaoyi/ETDataset@main/ETT-small/ETTm1.csv) 取得所需前缀，未核验完整原文件。未确认独立的数据再分发许可，不把数据并入公开源码包。
- 截取 2016-07-01 从 00:00 到 23:45，15 分钟间隔，96 条。保留原始时间，未推断时区。保留六个负载字段，将 OT 记作 oil_temperature，显示原始值，不推断现场告警阈值。

## 第二步：准备 Kelmarsh

- 原始归属为 Cubico Sustainable Investments 的 [Kelmarsh 风电场数据的 DataCite 元数据](https://api.datacite.org/dois/10.5281/zenodo.16807551)（DOI `10.5281/zenodo.16807551`），Charlie Plumley、Roberta Takeuchi，原发布许可 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。
- 使用 [scada-norm 公开衍生样例](https://github.com/neo-t-maredi/scada-norm/blob/main/samples/Turbine_Data_Kelmarsh_1_2020-01-01_-_2021-01-01_228.csv)，原样例头部标注 Greenbyte、Kelmarsh 1、UTC。源样例 SHA-256 为 `a1233006fb7ef500f72bb10845c1b1ee21d3e71ebabE2f0D0454945A8CA45714`。没有与完整年度档案逐行比对。
- 截取 2020-01-01 从 00:00 到 14:50 UTC，10 分钟间隔，90 条。仅保留时间、风速（m/s）、功率（kW），标记设备代号。没有事件标签，不能当作故障工单。摘要只覆盖这 15 小时。

## 复现步骤

在仓库根目录将两个原文件分别保存到 artifacts/ETTm1.csv 和 artifacts/wind.csv 后执行

```powershell
python scripts/data/prepare_energy.py ett artifacts/ETTm1.csv
python scripts/data/prepare_energy.py kelmarsh artifacts/wind.csv
```

脚本输出到被 Git 忽略的 artifacts/energy，按时间逐条校验，不做插值。Windows 本地使用该目录作为回退路径。Linux 首次安装时，install.sh 优先从源码目录下 data/energy 读取，没有时从 artifacts/energy 读取，校验通过后放入安装根目录 data/energy。也可指定运行服务的 GG_ENERGY_DIR 为只读的已导入数据目录。只采用下列 SHA-256 匹配的文件。

| 回放 | SHA-256 |
|---|---|
| ett.jsonl | d6f412bd92f408b1180cc668f9804ee6cbdfa08125ad83f1195790111a24efda |
| kelmarsh.jsonl | c9856d2340405edfb02d0f8b176ce7f7255d8e07ca129fc0e2f96020b771f5a2 |

缺失或摘要不符时，运行服务拒绝相应回放，其他数据仍可用。诊断选取首个质量异常点，无异常则复核功率或油温峰值，仅准备中心前后各两条以内、同一设备的独立文件。峰值复核不代表判定真实设备故障。
