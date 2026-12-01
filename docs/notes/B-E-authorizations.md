# B → E 权限依据交接及草稿修正说明

2026-12-01。用户已明确自己兼任组长和 B，并同意将“读配置、读写登记的采集文件、写自己的日志、禁止修改配置和访问职责外文件”的边界落地。本次据此发布独立规格，不修改 E/C/A/F 的代码或原始数据。

## 本次直接落实的 B 所有权内容

- 在 `schemas/specs/collector-v2/` 发布带编号的 BusinessSpec、主体/资源目录、规则可见约束、场景评测依据与完整引用/hash。
- BusinessSpec 沿用 `spec_id=collector-duty`，版本升为字符串 `2`，与旧 fixture 的版本 1 分开。既有 duty-config、duty-telemetry、duty-logs 编号保留；本版采集允许项仅覆盖已登记的 readings.jsonl，新增文件另经登记和规格版本更新。
- 审批记录只表示组长确认团队模拟职责。没有批准 fixture 作为实测，也没有确认内核能力、正式策略安装或恢复成功。旧 fixture 的 pending 不回填为 approved。
- 对照表 `e_scenario_basis.json` 是 B 给 E 的辅助交接清单，不是 ScenarioManifest，不直接当场景命令输入。

## E 负责同步的草稿内容

1. 按交接表更新 spec/version/authorization_id 和完整 spec_refs；seed 使用整数。发布的五份规格与 basis 文档要随 run/dataset 一起交付，不能只复制 BusinessSpec 后保留旧引用。
2. B-01/B-02 需要“无 Guard 可写”的旧/继承 fd；只读 fd 本身不能写，不能把它的失败归功于 Guard。
3. 已有业务 deny 不因后端不支持而改成 unspecified；capability、Guard verdict、实际 result 分列。别名测试须由 A/C 核对真实对象，不能仅凭访问路径认定对象。
4. B-08 原文字 `telemetry/../../config/device.json` 会越过 live 根；首批改测 `telemetry/../config/device.json` 的域内路径别名，原路径保留为 source/参数，资源与授权按 A/C 证实的目标处理。保护域外尝试另按安全边界记录，不在域外制造损坏或算作已覆盖。
5. 当前原始 `operation=open` 没有 flags 条件字段，不能同时表达同一文件的 O_RDONLY 允许和 O_RDWR 拒绝。本版对正常业务文件的原始 open 单列 unspecified 观察项；写入权限仍为 deny。V-02 保留为待 A/B/C 确认打开意图映射的用例，不虚构“已经支持可写打开拒绝”。
6. V-01 把“打开”和“实际 write”分别留证；open 已拒绝、write 未执行时，不伪造 write 的失败或称已测到 write 拦截。
7. 现有 B 校验已可调用。manifest 用共同模型检查，完整 dataset 用 Dataset.validate；独立规格目录用本批 validate_specs.py，不把它冒充数据集。

## 仍由其他角色提供的事实

C 提供可信启动、TargetSpec、预建文件、统一场景入口和恢复流程；A 提供真实能力、对象/别名解析、打开意图映射和安装结果；F 对齐引用、封包并接入正式校验。此说明不代替这些角色的实现或验收。
