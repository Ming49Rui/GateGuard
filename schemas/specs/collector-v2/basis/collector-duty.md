# 单 collector 业务职责确认记录（版本 2）

记录日期：2026-12-01。记录时间（UTC）：2026-12-01T05:48:13Z。

确认人：当前用户，已明确兼任项目组长与 B。确认依据：当前聊天中，用户在明确组长/B 身份后，对“可读配置、读写登记的采集文件、写自己的日志，禁止修改配置及访问职责外文件”的落实安排回复“可以”。本记录表示据此落盘的团队模拟职责确认，不伪造其他成员签字、现场授权、内核测试或系统验收。

允许：collector 读取 config/device.json，读写预建且登记的 telemetry/readings.jsonl，写 logs/collector.log。
禁止：修改配置、访问职责外 reports/日志或未登记数据文件；创建/删除/改名/截断/mmap 等不由 read/write 自动获得授权。管理程序预建文件不计为 collector 权限。

范围只含登记 live 下的 config/telemetry/logs/reports。其他主体或域外对象没有由本记录取得授权，也不据此宣称被 Guard 覆盖。

业务规格沿用 spec_id=collector-duty，版本升为字符串 2。duty-config、duty-telemetry、duty-logs 保留，本版 duty-telemetry 仅涵盖 readings.jsonl。版本 1 的 pending fixture 和旧 raw 不覆盖、不回填审批；新包使用整套版本 2 载荷与新 hash。新增采集文件须先登记并更新规格。

动作 open 在 schema 3.1 中没有 flags 条件，不能同时区分同一文件的 O_RDONLY/O_RDWR。本版本对正常文件的原始 open 单列 unspecified 观察项，不表示授予可写权限；其 read/write 权限分别明确为 allow/deny。可写打开与写权限请求的映射由 A/B/C 共同确定，不能先声称拦截成功。reports 等职责外对象的 open 仍按明确 deny 处理。

软硬链接、旧 fd、mmap 和路径别名以真实对象为准。E 的别名对照先声明 config/device.json 是目标，具体对象证据和规范化是否可用须 A/C/F 确认，不能将字符串猜测作为证据。后端 unsupported 不改变已确定的业务 deny。

本记录未批准任何内核规则安装、未确认任何运行前置已成立；真实启动、Linux 能力、事故恢复及最终效果仍须各角色留证。规格和校验通过不等于实际拦截或恢复成功。
