# B：权限表、精确规则和离线验证

集成交付更新：真实正常记录到标准数据包、精确规则学习、审核发布、内核限权、停服恢复及实时操作已通过完整联调。统一入口为 `gateguard live` / `workflow run`，详见根目录 README；自动验收审批与人工审批明确区分。

2026-12-01 首批实现 B-0.1.0，数据 schema 3.1。已实现已使用的共同模型/校验，以及精确规则生成、判断、来源解释和正常记录回放。目录归纳与 A/C 内核编译联调属于后续阶段。

## 当前正式业务依据

组长（兼 B）已确认的独立业务规格为 **collector-duty / version 2**，数据 schema 仍为 3.1。见 [E 权限依据交接](../docs/E_权限依据交接.md)与[正式 BusinessSpec](../schemas/specs/collector-v2/specs/business_spec.json)。它有 12 个授权/观察条目、15 个 E 场景对照；真实运行和能力未验证。旧 make_demo 继续生成 pending 的 fixture，不自动继承审批。

检查规格发布包：先设置下文 PYTHONPATH，再运行 `python 02_B_策略引擎/validate_specs.py`。此命令不执行场景。

## 现在能看到什么

演示使用一个 collector：读配置、写采集数据和自己的日志生成三条精确规则；写配置得到离线 deny。unknown 记录不产生权限。规则保持 candidate/pending，所有样例为 fixture，enforced=false，没有连接设备或执行 Linux 限权/恢复。

## 在本机运行

本轮已在仓库根创建独立 `.venv`，使用 Python 3.12.14，纯标准库，不需要 pip 安装依赖。不要复制 `.venv` 给 Linux 或其他成员；其他机器用其 Python 3.12 另建环境。

在仓库根的 PowerShell 中执行：

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$env:PYTHONUTF8 = '1'
& '.\.venv\Scripts\python.exe' '02_B_策略引擎/run_demo.py' --out tmp/b-demo
```

输出目录必须不存在。已有同名目录时换 `--out tmp/b-demo-2`；程序不会覆盖旧结果。

预期输出包括 3 条规则，read config / write telemetry / write logs 为 allow，write config 为 deny，全部 enforced=False。不要把这些数字当成内核拦截率。

| 输出 | 用途 |
|---|---|
| dataset-validation.json | 结构检查与未检查项 |
| dataset/ | 可独立交接的完整样例包和规格 |
| policy/profile.json | 待审核精确规则 |
| policy/learning_report.json | 准入、排除原因和验证覆盖 |
| policy/provenance.json | 代码/输入 hash、配置及实际解析文件 |
| explanations.json | 中文来源说明 |
| decisions.json、replay.json | 离线判断与正常回放 |

## 测试与 Schema 导出

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests/b -v
& '.\.venv\Scripts\python.exe' '02_B_策略引擎/export_schema.py'
```

测试覆盖输入不可改写、配置写入拒绝、职责约束、unknown 不授权、派生与原始事实一致、分组/视图隔离、路径/引用/hash、审核状态等。软链接用例在无法创建链接的主机上会明确跳过，需到 Linux 补测。Schema 导出后需运行测试，不能只改导出的 JSON。

## 接口和交接

- 恢复模型 `Incident/Snapshot/RecoveryReport` 和 B-recovery-1 校验已交付，C/F 的字段、调用方式、指标口径与 fixture 入口见 [Python API 的恢复接口](../docs/interfaces.md#恢复接口-b-recovery-1给-cf)。只校验记录，不执行恢复；真实状态、证据和损失由 A/C/F 填写与核验。
- [B → A/C 编译安装接口](../docs/B_编译安装接口_v1.md)：完整字段、checksum、Capabilities/Bindings 样例。Policy.compile 已实现 exact/read/write 编译，C 的接入与序列化方式见 [Python API](../docs/interfaces.md)；真实安装仍待统一入口联调，原 fixture 不可安装。`python 02_B_策略引擎/validate_install_contract.py` 可只读校验整个样例包。
- [岗位权限表](../docs/B-permissions.md)：依据和待审核项。
- [数据模型与校验](../docs/data-contract.md)、[Python API](../docs/interfaces.md)、[规则方法](../docs/policy.md)。
- [B 交接记录](../docs/handoffs/B.md)、[A/C/F 对接提案](../docs/notes/B-contract-implementation.md)、[现有 F 衔接状态](../docs/数据契约衔接说明.md)。
- [B 总计划](B实施计划.md)、[完整提示词](../GateGuard_Agent提示词/02_B_策略_M2策略引擎_SQLite_指标.md)、[08 总契约](../GateGuard_Agent提示词/08_接口与数据契约.md)、[首版范围](../docs/首版范围与后续扩展.md)。

实现集中在 `src/gateguard/contracts/`、`policy/`、`guard/decision.py`、`schemas/` 和 `tests/b/`。本批不修改 A/C/F 的程序、根依赖或 C 的统一 CLI，不切分支、提交或推送。
