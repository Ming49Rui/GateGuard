# B 首批交接：共同格式与精确规则

日期 2026-12-01；实现 B-0.1.0；schema 3.1。范围为用户确认的第 1—3 阶段：权限表草案、共同模型/校验、精确规则生成/判断/解释/正常回放。

## 最新：恢复共享模型 B-recovery-1 已交付

本轮基于 main 0db7ba1，补齐可导入的 Incident、Snapshot、RecoveryReport、状态历史/快照前置/报告跨字段和跨记录校验。共用数据 schema 仍为 3.1，新增 contract_version=B-recovery-1。canonical Schema 已重新导出；旧数据、A/C 程序、CLI 和根依赖未改写。下方“恢复模型未交付”的内容保留为历史。

C/F 的字段、调用、指标定义和适配要求已写进 [interfaces.md 的恢复接口](../../07_开发规范与提示词/早期接口提案/interfaces.md)。纯数据入口在 contracts/recovery.py：Incident.transition 返回新模型，validate_recovery_point 检查实际恢复点的声明前置，validate_recovery_context 检查事故/快照/报告关系，validate_recovery_package 校验恢复包与全部引用。状态图与 C 的现有 TRANSITIONS 一致；C RecoveryJob 的 request_id/幂等/blocked 仍由任务层保留。没有自动开启任何恢复执行。

成功门槛：文件/元数据、旧进程退出与引用释放、新代绑定和实际安装回执、恢复后新实例的新采样都需核验通过。快照须只读并经人工核验；fixture 不能批准成真实恢复点。RTO 用同一单调时钟从接受恢复请求到新健康采样计算，RPO/正常记录与字节损失独立保留未知值；未测不能填 0。证据 hash 校验不代替实际测量或现场验证。

样例在 schemas/fixtures/recovery-v1/，包含 fixture 的三个模型、模拟证据与完整 checksums；snapshot 为 validated/pending，runtime_verified=false；模拟数值不能计入真实实验。恢复点不存在的失败报告允许无 Snapshot，避免倒逼伪造 subvol_id。

真实 Linux 联调和本次具体策略/快照审批，仍需 A/C 的当前对象和运行证据；B 没有从样例推定现场已批准。后续 C 接实际执行和报告，F 对真实包测算损失并显式调用恢复校验入口；旧 Dataset.validate 尚未自动接入此新入口。

验证结果：新增恢复检查 17 项；B 全量 96 项，95 通过/1 软链接权限跳过，0 失败/错误（58.873 秒）；F 的 19 项全部通过（16.549 秒）。恢复样例全包 checksum/引用与跨模型校验通过，导出 Schema 与 canonical 定义一致，源码语法、文档链接/围栏及差异空白检查通过。本轮未提交或推送，未执行真实恢复。

## 最新：修复合并冲突并交付 Policy.compile

本轮基于 main 5336313，清理 contracts/__init__.py、models.py、schema.py 中已进入提交的冲突标记和相同重复内容，未改变模型字段。安装样例和 collector-v2 业务依据校验已恢复通过。下方“compile 未实现”的内容均为历史记录。

`Policy.compile(profile, capabilities, bindings) -> PolicyBundle` 已可调用。它只接受审核后的精确规则、显式非 fixture 的 Profile、real 能力/绑定和全部 required checks/read/write supported；核对 boot/service/subject 和审核时的目录 id/version/hash。保持完整 scope，展开 read/write，保留 rule_id 和资源根相对路径；拒绝目录、未登记文件、重复授权、hash 碰撞、路径/传输限制和展开后的容量超限。不修改输入、不审批、不执行安装。

C 的接入方式：调用 compile，使用返回值 `.to_dict()`；用 contracts.io.write_json 将传入的三份记录原样写为 profile.json/capabilities.json/bindings.json，写出 bundle.json，并随包带 Bindings 引用的 catalogs/evidence。三个 Ref 的 sha256 按 B 的 json_bytes 序列化计算，不能编译后重新修改输入或换一种文件排版。调用细节见 [接口说明](../../07_开发规范与提示词/早期接口提案/interfaces.md)。

已增加从 B 编译结果到 A Guard.prepare_install 的数据准备集成测试，使用合成的审核/能力快照，不调用 Linux；确认四个 scope/四条载荷、实际配置路径以及 prepared.installed=false。正式 Linux 的当前登记、证据、对象身份和安装回执仍由 A/C 核验。本轮未改 A/C 程序、统一 CLI 或根依赖，也没有创建新的文档/分发包。

仍未交付 Incident/Snapshot/RecoveryReport 的完整模型、目录归纳或恢复执行。C 的 enforcing/GuardAdapter 和统一场景入口还需接入此编译器；不能把编译通过写成整个项目已完成。

本轮实测：B 全量 unittest 79 项，78 通过/1 软链接权限跳过，0 失败/错误（42.864 秒）；F 的 19 项全部通过（13.737 秒）。安装样例、正式业务规格发布包校验通过；60 个已跟踪 Python 文件 AST 语法检查及冲突标记、差异空白检查通过。真实 Linux 安装未在本轮重跑。本轮修改仍在本地，未提交/推送。

## 2026-12-01 后续：业务依据版本 2

用户已明确兼任组长/B 并确认权限边界。本次在 `schemas/specs/collector-v2/` 发布 approved 的 BusinessSpec 版本 2、完整配套规格/hash和 15 个 E 场景引用；见 [E 交接文件](../E_权限依据交接.md)。下方首批 fixture 的 pending 和未测记录保持为历史事实，不回填审批。C 的真实动作、A 的能力及正式策略安装/恢复仍待验证。

版本 2 保留 duty-config/duty-telemetry/duty-logs，并给禁止项新增编号；本版采集允许项只涵盖 readings.jsonl。原始 open 与写权限请求分别处理，别名须真实对象证据。

## 2026-12-01 后续：A 的 v1.1 复核与 B-install-1 三项交付

**导入 80e8d3c 后的最新结论：** A 已改四组 ARRAY_OF_MAPS + gg_active；不再把旧单槽四表数组问题当作当前代码实现。实际接口尚未对齐，完整差异与复现见 [核对记录](../../01_开发进度/install-review.md)。本地 B 三项仍是未提交变更，A 只拉 main 看不到，须实际同步材料；下方 92d73e6 记录为首轮检查历史。

完整交付见 [B → A/C 编译安装接口](../../07_开发规范与提示词/早期接口提案/B_编译安装接口_v1.md)：PolicyBundle 的 19 个顶层字段、checksum 的 gateguard-json-v1 口径、Capabilities（13 字段）/Bindings（15 字段）的完整样例。代码定义新增三个可导入模型、uint64 上界、checksum 和数据图一致性检查，导出 Schema 已同步。

样例在 schemas/fixtures/install-v1/：4 条允许载荷、4 个 scope，reports 无允许规则仍受保护。所有运行标识是 fixture，能力全部 unverified，profile 为手写 candidate/pending。规范化 Bundle 为 1729 字节，SHA-256=b954730e8772b6df8baf98d88ade8126d90d0876b4cdb324c247d53843e008f2。目录禁用 Git 换行转换，避免已封存样例的 hash 漂移。

复核 A 的 92d73e6，在线 main 同文件内容相同。接受路径 key/scope/长度/自然对齐修订；**完整内核 ABI 不签收**：标准 HASH_OF_MAPS 单个 value 是一个兼容内层 map 引用，不能按 v1.1 §7 装四张异构表的 FD 数组。A 需选定可实现的同代布局，并明确内核资源根分类与 hash 命中后的完整路径复核。未编辑 A 的文件、共享头文件或 Linux 程序。

真实验证命令（仓库根、PYTHONPATH=src、Python 3.12）：

- `python 02_B_策略引擎/validate_install_contract.py`：passed；runtime_verified=false、policy_installed=false、install_readiness=not_checked。
- `python -m unittest discover -s tests/b -p test_install_contract.py -v`：新增 19 项全通过，包括 checksum 篡改、代次/精度、scope 漏项、UTF-8 长度、资源身份、fixture 不冒充 real、已知 hash 碰撞。
- `python -m unittest discover -s tests/b -v`：68 项，67 通过、1 软链接权限跳过，0 失败/错误，64.984 秒。
- `python -m unittest discover -s scripts/data/tests -v`：F 的 19 项全通过，21.622 秒；未修改 F 程序。
- 新文件语法、主交付文档 9 个本地链接/代码围栏、三个模型字段覆盖和已跟踪差异空白检查通过。

`Policy.compile` 仍明确报 CAPABILITY_UNSUPPORTED；本次没有实现真实安装、审批策略、运行能力探测或宣布原子切换成功。下一步为 A 修订布局、A/C 交真实能力与可信绑定，然后 B 实现 compile 并共同验收。未切分支、提交或推送。

给 A 的分发产物：artifacts/specifications/GateGuard_给A的编译安装接口包_B-install-1.zip，23 文件、47673 字节，SHA-256=a04e4d8214b27f7d815db3db7bd502a6aed58827ccb924059d022483643c0341。ZIP CRC/路径检查通过；解压到独立临时目录后，用包内代码和样例重新运行校验，结果 passed。ZIP 为忽略的生成产物，规范、代码与样例源文件随仓库管理。

## 文件和入口

- src/gateguard/contracts/：模型、Schema 定义、错误、包读取和 Dataset.validate。
- src/gateguard/policy/：exact、judge、explain、validate_replay；guard/decision.py 为共享离线判断。
- schemas/：可导出的 JSON Schema 与正反 fixture。
- 02_B_策略引擎/make_demo.py、run_demo.py、export_schema.py：B 专用样例/演示/导出，未新增 C 的 gateguard.cli。
- tests/b/test_policy.py：关键权限、数据一致性、隔离和失败用例。
- docs/03_技术实现/B-permissions.md、data-contract.md、interfaces.md、policy.md：依据、字段、API 和方法；notes/B-contract-implementation.md 写 A/C/F 对接差异。

## 环境与复现

本机仓库根 .venv：Python 3.12.14，纯标准库；未改现有 Python 3.9、根依赖或 A/C/F 程序。PowerShell 先将 PYTHONPATH 设为仓库 src，PYTHONUTF8=1。

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests/b -v
& '.\.venv\Scripts\python.exe' '02_B_策略引擎/run_demo.py' --out tmp/b-demo
```

输出目录必须是新的。具体输出与查看方法见 [B README](../../../scripts/policy/README.md)。演示预期有 3 条精确规则：读配置、写采集和日志允许；写配置拒绝；全部为 fixture/offline、enforced=false、candidate/pending。

## 当前限制与下一角色输入

- 岗位表来自团队模拟任务，待 C 核对、组长审核。样例不伪造真实审批、设备或内核结果。
- A 提供实测动作/目录语义、可信对象解析、Capabilities/Bindings/map ABI；当前 compile 明确报不支持。
- C 提供单 collector 的实际动作、受信启动登记和正常健康检查。恢复和真实安装仍待 A/C 联调。
- F 显式接入 B 的 Dataset.validate，核对 launch_info、资源相对路径和完整引用；现有 F 未调用 B，见[衔接说明](../../07_开发规范与提示词/数据契约衔接说明.md)。
- D/E 后续交真实 normal/独立违规和边界数据；不得把这里的 fixture 用于真实阻断或恢复统计。
- grouped/manual、SQLite、内核执行、完整恢复模型和恢复重绑尚未实现。外部 Schema 校验不能代替 B 的额外格式/跨字段检查。
- 本机不能创建软链接，链接拒绝用例会明确 skipped，后续在 Linux 补测。包读取对已有链接/重解析点有拒绝逻辑，本批不据跳过项宣称已验证。

未切分支、提交或推送。

## 本轮实际验证结果

- `.venv` Python 3.12.14；`python -m unittest discover -s tests/b -v` 退出码 0：38 项，37 通过、1 软链接用例因本机权限跳过，0 失败/错误。
- `run_demo.py --out tmp/b-acceptance-20261201` 退出码 0：结构检查 passed，3 条规则；读配置、写采集和日志 allow，修改配置 deny，全部 enforced=false。
- 独立正常 fixture validation 的记录覆盖率 1.0；训练中的 1 条 unknown 记录被排除，未因它生成采集 read 权限。这不是系统正常业务完成率或实际阻断率。
- 演示产物在上述 tmp 路径，`policy/provenance.json` 记录本批 9 个模块的 hash 与输入 hash。保留测试行为没有进入解析文件清单。
- 13 个 Python 文件语法检查、125 处本地文档链接检查及差异空白检查通过；scripts/data 和 .gitignore 的 git diff 为空。
- 最终状态为离线 candidate，fixture_only=true，业务权限仍待人工审核；Linux/真实业务/恢复未测。

## 业务规格版本 2 的实际验证

- 已先将干净工作树从 7995d45 快进到已获取的 origin/main 1e83453（D/F 更新），再整理本批 B 交付；没有创建提交或推送。
- `python 02_B_策略引擎/validate_specs.py` 退出 0：5 份规格、12 个授权/观察条目、15 个 E 场景互证通过。业务版本 2、数据 schema 3.1、业务审批 approved；运行和能力未验证。
- `python -m unittest discover -s tests/b -p test_specs.py -v`：新增 11 项全部通过。
- `python -m unittest discover -s tests/b -v`：49 项，48 通过、1 项因主机无法创建软链接跳过，0 失败/错误，退出 0。
- 给 E 的分发包为 artifacts/specifications/GateGuard_给E的权限依据包_v2.zip，含 14 个文件。已检查 ZIP CRC、解压路径并对解压后的规格重新校验，结果 passed。ZIP 为可再生成的分发产物，规范源文件在 schemas/specs/collector-v2/。
- E 的旧/继承 fd、域内路径别名、raw open 与写权限分离要求见 E_权限依据交接.md；V-02 仍需打开意图映射，B-03/B-04 等仍需实际对象证据。业务 deny 不因后端不支持而改写。
- 本批没有手工修改 A/C/E/F 程序或旧 raw。正式业务规格不会使旧 fixture 自动获得审批；机器字段和实际运行结果仍分开验收。
