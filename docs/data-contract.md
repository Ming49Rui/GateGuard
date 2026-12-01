# B 共享模型与数据校验

交付日期 2026-12-01；实现版本 B-0.1.0；数据 schema 3.1。设计总表仍见 [08](../GateGuard_Agent提示词/08_接口与数据契约.md)。本文件具体说明首批实现，不代表全部规划模型已经完成。

## 模型和 Schema

共同模块为 `src/gateguard/contracts/`，纯标准库，Python 3.12。`Event`、`NormalizedEvent`、`TargetSpec`、五份规格、`Rule`、`Profile`、`Decision`、`LearnConfig` 等有可导入的校验模型。模型支持 `from_dict()`、关键字构造、字段读取和 `to_dict()`；构造时检查类型和语义，读写副本不会改动模型内部数据。

[导出的 Schema](../schemas/contracts-3.1.schema.json) 的 `$defs` 按模型命名。JSON Schema 从代码中唯一的定义导出，不能单独手改。更新后在仓库根执行 `python 02_B_策略引擎/export_schema.py`（已设置 PYTHONPATH），测试会比较导出物与定义是否一致。[小型正反例](../schemas/fixtures/cases.json)标出模型和预期，不冒充真实采集结果。

代码校验器只解释自身定义使用的 Schema 关键字，不接受用户传入 Schema。`utc/relative/package_path/linux_absolute` 是本项目的额外格式检查，外部通用 Schema 工具还需使用 B 的语义检查；只通过第三方 JSON 类型校验不算数据包准入。未知字段、版本和枚举直接报错，不静默丢弃。未实现的模型明确返回不支持。

## 本轮落实的字段约定

- TargetSpec 的“受信启动信息”具体命名为 `launch_info`，含 `launcher`、Linux 绝对 `live_root`、`evidence_kind`（real/fixture）。C/A 后续从可信启动入口填入，不能从设备输入推导。PID 可空，cgroup_id 的证据在原始包保留。
- ResourceCatalog 的 `root_relative_path` 按 08 §9.2 相对 live 根。首版示例为 config、telemetry、logs、reports；不是 `.`。对象路径关系为 `live_root / root_relative_path / relative_path`，`relative_path=.` 表示该资源根本身。这里只比较 POSIX 字符串，不在 Windows 上证明软硬链接或 inode 身份。
- `derived_from`、`business_spec_ref` 等完整引用使用 `{id, version, path, sha256}`。只给 id/version 不能通过正式校验。引用载荷随包交付。
- Rule 将观测来源存为 `sources`：run_id、normalized_id、原始 event_refs、约束 boundary_ids。`support_count` 为观测支持数，不是独立攻击次数或安全置信度。
- Profile.scope 具体包含 subjects/resources/actions。B 首批仅声明 read/write；规则候选保持 candidate、审批 pending，`backend_requirements.fixture_only` 表明样例模式。
- LearnConfig 使用 train_split=train、validation_split=validation、service_id、allowed_resources、backend_target=offline、四个引用及可选 allow_fixture。默认禁止 fixture；显式启用后产物始终带 fixture_only，不能据此安装保护。

这些是待联调的字段细化，没有另造 schema 3.2。A/C/F 的差异集中写在 [B 对接说明](notes/B-contract-implementation.md)。

## Dataset.validate 的作用

```python
from pathlib import Path
from gateguard.contracts import Dataset

report = Dataset.validate(Path("tmp/b-demo/dataset"))
print(report.status, report.errors, report.unchecked_items)
```

它检查必需载荷、结构、版本、ID、规格引用与 hash、全包校验和覆盖、原始事件与派生来源、主体/实例/时钟一致、路径登记关系、分组和视图隔离；完整检查还核对授权预期的业务规格依据。返回 passed/failed、定位到字段或文件的 errors、已检查项和未检查项。

passed 只表示本工具所列结构/一致性检查通过。它不证明现场权限正确、系统调用真的发生、内核保护有效或恢复成功。待人工审核的职责和未测 Linux 能力仍在 unchecked_items 中。

原始包只读；丢失、失败、unknown、未解析和不支持不会被删除或改成成功。JSON 禁止重复键、BOM、NaN/Infinity 和溢出非有限数值。包内引用禁止绝对路径、`..`、反斜杠及链接/重解析点逃逸，校验和覆盖所有载荷且不包含自身。

学习读取器与完整校验器分开：前者只解析 normal train/validation 的行为，其他 split 的行为只作字节 hash 检查；各 split 的身份/来源元数据用于检查 family/comparison/input 的跨集泄漏。最终数据的结构和业务预期应先由完整校验器检查，学习生成规则不读取那些答案。

## 尚未完成的能力

2026-12-01 后续已补齐 Capabilities/Bindings/PolicyBundle 的数据字段与模型校验、Bundle checksum 及 fixture，见 [B-install-1 交付](B_编译安装接口_v1.md)。三者是带 contract_version 的独立交换记录，没有改写旧 raw 或全局数据 schema 版本。完整内核 map 布局、真实 compile/install、Incident/Snapshot/RecoveryReport 的完整校验、目录规则和 SQLite 尚未完成。恢复数据当前仅检查已有文件事实结构，不验收恢复结果。不支持的调用不会返回安装或恢复成功。
