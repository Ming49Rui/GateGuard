# 法国居民用电日报回放

数据来自 Georges Hebrail 和 Alice Berard (2006) 的 [Individual Household Electric Power Consumption](https://doi.org/10.24432/C58K54)，UCI Machine Learning Repository，许可为 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。本项目选取、汇总并重排字段。原作者未参与本项目。

## 复现方法

在仓库根目录使用 Python 运行以下命令。原始压缩包仅用于转换，无需上传到虚拟机。

```powershell
curl.exe -fL "https://archive.ics.uci.edu/static/public/235/individual+household+electric+power+consumption.zip" -o artifacts/uci235.zip
python scripts/data/prepare_uci.py artifacts/uci235.zip
```

脚本核对压缩包 SHA-256，选用 2006 年 12 月 17 日的 1440 分钟记录。按法国当地冬令时 UTC+1 解释原始无时区时间。每 15 分钟对 Voltage、Global_intensity、Global_active_power 分别求平均，保留 3、3、4 位小数。每条记录使用时段起始时间。输出为 uci235-20061217.jsonl，文件摘要 699aff745f943de82f0b0746bd3bcd02dcd87018dc8b86bcf394f8eedeb8f27c。

## 演示和判断边界

在实验页选择「启动实测数据回放」。采集服务从本机 Modbus TCP 模拟设备读取电压、电流、功率和质量标记。时段从已核验的回放时间表取得。第 13 次读取模拟断线一次，客户端重试同一时段。当前使用自定义 FC04 历史寄存器布局，未接入现场仪表。

分析服务把有效时段平均功率乘以 0.25 小时后累加。逐分钟原值积分约 56.507667 kWh，汇总后积分 56.5076 kWh，差异来自小数舍入。峰值是 15 分钟平均功率的最大值。连续两个及以上相邻时段达到 3 kW 计为一段高负荷，缺测或时间间隔中断时重新计数。3 kW 仅为本次演示参数，不能当作设备额定值、电网报警标准或访问权限依据。

报告服务只读取分析摘要并输出日报，尝试读取原始采样会被内核拒绝。电表时刻使用历史时间，Linux 审计时间使用实验运行时间。公开数据只说明这一天单户的负荷变化，不代表变电站或生产电网。权限由实验职责表和人工审核决定，原双表合成数据仍可独立演示缺测和无效值。
