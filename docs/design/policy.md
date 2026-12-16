# 精确规则怎样形成

2026-12-01，B 首批离线实现；schema 3.1。

1. 校验包的完整性、引用和划分，再读取 learning-view 指定的正常训练记录。正常验证单独保留；测试答案不参与规则选择。
2. 把派生记录与原始 event_id、行号、hash、目标身份、实例、时钟和资源路径核对。不能把 unknown 改成成功，也不能靠同名进程或 device_id 授权。
3. 重新检查成功结果、已解析对象、训练准入、已知 allowed/forbidden 约束及支持动作。即使 learning_eligible=true，也不能跳过这些检查。未准入记录在报告逐条说明，原字节不变。
4. 按主体、资源、具体相对路径合并 read/write。每条规则保留来源、约束 ID 和支持记录数；未观察到的权限不因职责上限允许就自动加入。
5. 用独立正常 validation 回放。新出现的文件未被精确规则覆盖会如实报告 deny，不用验证记录补规则。
6. 输出候选，人工审核及真实 Linux 检验仍是后续必需步骤。程序不自动把状态改为 approved/installed。

例如，读过 device.json、写过 readings.jsonl、写过 collector.log，产生三条精确文件规则。某条采集文件 read 记录结果 unknown，就不会因此产生 read 权限。成功出现的配置写入也会被已知约束排除。

产物包含 profile.json、learn_config.json、learning_report.json、validation_report.json、provenance.json。来源记录输入 hash、代码文件 hash、Python/实现版本和实际解析过的文件，便于复查是否误用了保留测试数据。相同输入与代码可重现结果；该记录不是抵御特权攻击者的数字签名。

当前 method=grouped/manual 仍不支持。`Policy.compile(profile, capabilities, bindings)` 已实现 exact/read/write 的 B-install-1 编译：要求正式审核、匹配目录基线与真实能力/绑定，展开动作，保留无 allow 的保护范围，并生成确定的引用和 checksum。它不安装内核规则，不能把 fixture/candidate 当成正式策略。调用和文件序列化口径见 [接口说明](../contracts/interfaces.md)。目录归纳、规则数/额外授权对照和真实联合安装仍属后续验证。
