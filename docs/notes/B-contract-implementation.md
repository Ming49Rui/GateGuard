# B 首批字段细化与对接提案

2026-12-01。按用户已确认的第 1—3 阶段实施，改动集中在 B 所有的 contracts/policy/guard/decision.py、schemas、测试与文档。根依赖、C 的 CLI 和 F 的代码本轮不改；共享包采用 src 命名空间，不添加根打包配置。

## 给 A/C

- 按 [data-contract](../data-contract.md)提供 TargetSpec.launch_info，至少有可信 launcher、登记 live_root 和证据类型。首版实际动作仍需 C 核对岗位表，组长批准；样例审批不冒充真人审定。
- 相对 live 根的 ResourceCatalog.root_relative_path 示例用 config/telemetry/logs/reports。不要从设备载荷或进程自报字段补登记信息。
- B 当前 judge 使用已有 NormalizedEvent 的逻辑对象；原始 Event 缺上下文返回 unsupported。真实对象身份、别名、文件描述符和执行语义须 A/C 留证，Windows 字符串比较不能替代它们。
- compile 尚未接 map ABI/真实绑定；调用会报不支持。之后共同确认 ABI、动作覆盖、容量和恢复后的 generation，才增加安装链路。

## 给 F

现有工具已将常量与部分处理流程推进到 3.1，不再是单纯的 3.0 代码；本轮未改或重跑 F 自有代码。其 validate/split 仍报告 B 校验未接入，不能仅因 B 模块存在就删掉标记。

F 下一步显式调用 `gateguard.contracts.Dataset.validate`，传递失败/未检查原因，再保留自己的业务质检。先用 B 的正反例和完整小包对接，不把 F 自造 fixture 当作正式准入证据。

已发现的具体差异：F 自造 TargetSpec 缺受信启动信息；部分 ResourceCatalog 使用 `root_relative_path=.`，与 08 相对 live 根的表述和本轮示例不同；部分 derived_from/business_spec_ref 只有 id/version；F 自造多服务场景也不等同于当前单 collector 的正式样例。正式数据应对齐，保留旧包并另发新版本，不能补造旧数据未采到的事实。

本批没有新依赖，不需要 C 改根 requirements。F 当前样例和 B 正式校验的差异应由双方对齐，不能为了让旧包通过而放宽真实记录要求。
