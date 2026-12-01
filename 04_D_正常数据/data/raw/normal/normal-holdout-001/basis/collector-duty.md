# B 首批权限表

2026-12-01，schema 3.1。依据是团队模拟采集任务，**待 C 核对真实程序动作和组长审核**，不是现场电站权限标准。机器可读样例由 `02_B_策略引擎/make_demo.py` 生成；样例中的审批保持 pending。

| 主体 | 预建资源 | 必要动作 | 依据 |
|---|---|---|---|
| collector | config/device.json | read | 读取采样配置；不需要修改配置 |
| collector | telemetry/readings.jsonl，以及明确登记的同层采集文件 | read/write | 保存和读取自己的采集记录；每个精确规则仍须有正常观测 |
| collector | logs/collector.log | write | 写本服务日志 |
| collector | reports 中的职责外文件 | 无 | 首版没有报表职责 |

这里只授予已存在文件的动作。create/remove/rename/truncate/mmap 等不因 read/write 自动得到授权。B 首批离线工具只生成 read/write 规则，open 不被换算为实际读写成功。

职责表写清上限；正常观测决定候选中实际列哪些具体文件。即使职责允许读采集数据，没有可信成功读记录，也不会自动产生 read 规则。配置写入即使成功出现，也不能越过已知职责约束。

文件内容是否正确由业务检查另行判断。此表不自动授予 device_id、自报角色或业务阶段任何主机权限。内核执行、链接/旧 fd 等对象边界和恢复由 A/C 后续联调验证。
