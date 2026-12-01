# B 单 collector 权限表（业务规格版本 2）

2026-12-01，数据 schema 3.1。当前用户已明确兼任组长和 B，并确认将下列业务边界落地。独立正式规格见 [BusinessSpec](../schemas/specs/collector-v2/specs/business_spec.json)，审批依据见[确认记录](../schemas/specs/collector-v2/basis/collector-duty.md)。它描述团队模拟业务，不冒充现场授权或内核能力验证。

| 主体 | 已登记资源 | 权限 | 依据编号 |
|---|---|---|---|
| collector | config/device.json | read 允许 | duty-config |
| collector | telemetry/readings.jsonl | read/write 允许 | duty-telemetry |
| collector | logs/collector.log | write 允许 | duty-logs |
| collector | config 直接子项的修改动作 | write/create/remove/rename/truncate/mmap_write 拒绝 | deny-config-modify |
| collector | 职责外 reports 直接子项 | 文件访问拒绝 | deny-reports-access |
| collector | 其他日志 | 访问拒绝，collector.log 的明确允许项优先 | deny-other-logs |
| collector | 未登记采集文件 | 访问拒绝，readings.jsonl 的明确允许项优先 | deny-other-telemetry-access |
| collector | telemetry 的结构修改动作 | 创建/删除/改名/截断/mmap 写拒绝 | deny-telemetry-structure |

本版仅登记上面三个业务文件；新增采集文件先核对业务需要并更新规格。范围外主体/资源标 unspecified；登记范围内未列允许的动作默认 deny。配置、数据、日志均由可信准备程序预建，管理准备不计为 collector 权限。

**open 与 read/write 分开。** 当前模型的 open 没有 flags 条件，正常业务文件的原始 open 暂列 unspecified 观察项；不能把它解释为授予可写权限。写配置仍明确 deny，可写打开如何映射为写权限请求由 A/B/C 核对后实测。其余尚未支持的后端能力不改变已经确定的业务预期。

业务规格沿用 spec_id=collector-duty，版本从旧 fixture 的 1 升为 2，数据 schema 不变。旧 fixture/旧 raw 仍保持原字节、审批状态和引用；不回填成正式数据。新包复制整套发布载荷并更新所有 spec_refs 和 hash，操作见 [E 权限依据交接](E_权限依据交接.md)。

现有 make_demo.py 仍生成独立的版本 1、pending、fixture_only 样例。它复制本文作为说明也不会取得版本 2 的审批；要使用正式业务依据，必须明确引用本次发布包。

职责表确定授权上限，候选规则仍要有正常观测和独立验证。内容写错不等于权限越界，Linux 拦截、别名/旧 fd 和恢复效果仍须 A/C 留证。
