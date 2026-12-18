# B 首批可调用接口

2026-12-01，B-0.1.0，schema 3.1。模块导入不依赖 root、BPF、cgroup 或第三方库。统一 `gateguard.cli` 继续由 C 实现；这里提供 Python API 和 B 专用演示脚本。

| 接口 | 当前行为 |
|---|---|
| `Dataset.validate(dataset_dir)` | 完整数据包结构与一致性检查，返回 DatasetValidationReport |
| `Policy.learn(dataset_dir, config, output_dir)` | 仅 method=exact，生成全新输出目录；输入只读，返回 LearnResult |
| `Policy.judge(event, profile)` | 对已确认逻辑对象的 NormalizedEvent 做离线判断；返回 Decision，enforced 永远 false |
| `Policy.explain(profile, rule_id)` | 返回 RuleExplanation：中文说明、原始来源和限制 |
| `Policy.validate_replay(profile, dataset_dir, split)` | 只回放正常 train/validation，返回 ValidationReport |
| `Policy.compile(profile, capabilities, bindings)` | 校验审核状态、能力和绑定，将 exact 规则编译为 B-install-1 PolicyBundle；不执行安装 |

2026-12-01 补充：`Capabilities`、`Bindings`、`PolicyBundle` 与 checksum 已实现，见 [B → A/C 编译安装接口](B_编译安装接口_v1.md)。A 当前已接入 B-install-1，并改用多组外层 map 和活跃槽位；旧版单槽四表的核对意见保留为历史。B 编译器已可调用，真实统一入口和 Linux 联合验收仍由 A/B/C 完成。

compile 返回 `PolicyBundle` 模型（可 `.to_dict()`），不读写文件、不调用 Linux。输入要求：正式审核的 Profile 和逐条规则、显式 fixture_only=false、real 能力/绑定、所有必需检查和 read/write 均 supported、同一 boot/service/主体及审核时的 catalog id/version/hash；不会自动审批或把 fixture 升为 real。目录规则仍明确不支持。即使 reports 没有 allow，scope 仍完整保留。

Bundle 的 profile_ref/capabilities_ref/bindings_ref 分别固定引用包内 profile.json/capabilities.json/bindings.json，sha256 按本次传入模型的 `contracts.io.json_bytes` 原字节计算。C 用同模块 `write_json` 写入这三份未修改记录，及 `write_json(..., bundle.to_dict())` 写 bundle.json；用别的序列化器重排输入文件或在编译后修改记录，会使引用 hash 失效。Bindings 的 catalogs/evidence 引用仍由调用方随包提供并验证。

```python
bundle = Policy.compile(profile, capabilities, bindings)
prepared = guard.prepare_install(bundle.to_dict(), bindings, capabilities)
# prepared 只是准备完成；实际安装调用 A 的 guard.install，并检查其真实回执。
```

编译只核对输入快照及能力记录，不验证现场 cgroup/inode、证据文件或当前可信登记。A 必须继续做这些核验；编译成功不表示已安装或运行已验证。

judge 保留 08 的调用形式，首批增加接受已定义的 NormalizedEvent 派生记录。原始 Event 没有可信逻辑相对路径时返回 unsupported/NORMALIZATION_REQUIRED，不凭绝对路径猜测授权。其他主体/资源、未支持动作和未解析对象也返回 unsupported；在声明范围内无匹配规则才返回 deny。三者不能混算阻断率。

LearnResult 包含 profile_path、report_path、provenance_path、input_hashes、status。RuleExplanation/ValidationReport/各模型提供 `to_dict()`。回放 coverage 以规范化记录为单位，零分母为 null；它不是独立操作阻断率或真实业务完成率。

错误使用 `ContractError`，含 code/message/location/context，`to_dict()` 导出约定的 code/message/retryable/context。常见 code 为 DATA_INVALID、SCHEMA_UNSUPPORTED、PRECONDITION_FAILED、POLICY_CONFLICT、CAPABILITY_UNSUPPORTED。B 演示脚本错误返回退出码 2；C 门面后续按 08 映射完整退出码。

样例构建/演示/导出工具在 `scripts/policy/`，只创建明确指定的新输出目录，不使用 force 删除旧目录。操作方式见 [B 入口](../../../scripts/policy/README.md)。

## 恢复接口 B-recovery-1（给 C/F）

已交付 `from gateguard.contracts import Incident, Snapshot, RecoveryReport`。数据 schema 仍为 3.1，三者都必需 `contract_version="B-recovery-1"`、`evidence_kind=real/fixture`；完整精确字段/类型在 [Schema 的三个同名定义](../../../schemas/contracts-3.1.schema.json)，构造器会拒绝未知字段和非法组合。它们是纯数据模型，不冻结进程、不操作 Btrfs、不自动批准快照或恢复。

| 模型 | 必需业务字段（公共版本/来源字段另计） |
|---|---|
| Incident | incident_id/run_id、trigger_type、可空 trigger_event_id、service_id/instance_id、state、created_at/updated_at、evidence_refs、可空 recovery_point_id/error、history |
| Snapshot | snapshot_id/run_id/service_id、kind、created_at、正 uint64 subvol_id、readonly、trust_status、approval、manifest_hash、manifest_ref、可空 business_sequence |
| RecoveryReport | report_id/run_id、incident_id/recovery_point_id、service_id/instance_id、可空 recovered_instance_id、started_at/finished_at、file_checks/metadata_checks/process_checks/protection_checks/health_checks、timing、loss_measurement、rto_ms/rpo_ms/lost_legitimate_records/lost_legitimate_bytes、outcome、runtime_verified、unchecked_items、可空 error |

### C 的调用方式

```python
from gateguard.contracts import Incident, Snapshot, RecoveryReport
from gateguard.contracts.recovery import (
    validate_recovery_point, validate_recovery_context, validate_recovery_package,
)

incident = Incident(incident_payload)
snapshot = Snapshot(snapshot_payload)
validate_recovery_point(snapshot, incident)  # 快照登记前置校验，仍须核验现场子卷
incident = incident.transition("isolating", at=actual_utc_time, note="开始隔离")
# C 调 A 执行实际动作、留证、按结果逐步迁移；各步不能直接跳到 restored。
# report_payload 由实际检查和测量填入，不能复制 fixture 结果。
report = RecoveryReport(report_payload)
validate_recovery_context(final_incident, snapshot, report)
# write_json(..., report.to_dict()) 写入原有 run 的 recovery_report.json。
```

`.transition()` 返回**新 Incident**，原对象不变；at 必须为实际 UTC 时间。状态序列与 C 现有 TRANSITIONS 相同：detected→isolating→isolated→evidence_saved→stopping→stopped→recovering→verifying→restored；中途可 failed/rescue_required，failed 只能再转 rescue_required。history 每项固定为 from/to/ts/note/error；failed/rescue_required 必须有结构化 error（code/message/retryable/context）。guard_deny 必须提供实际 trigger_event_id，manual_test 可空。

C 现有 RecoveryJob 保留为任务包装，job_id/request_id、幂等和 blocked/dry-run 属于任务层，**不是 Incident 状态或 RecoveryReport outcome**。现有 local_scaffold、字符串 error、无时间 history 不直接塞进正式模型；C 在动作发生时补全事件时间/证据，显式适配。模型交付不会自动开启 `--execute`。

### 核验组、保护重建和新采样

file_checks、metadata_checks 各为 Verification；另外三组中的 verification 也一样，固定键 status=passed/failed/not_checked、detail（非空说明）、evidence_refs（完整 Ref 数组）。passed 必须有证据引用。额外结构如下：

- process_checks：verification、populated（0/1/null，整数）、references_released（bool/null）。passed 要求 populated=0 且引用已释放；冻结成功不等于已退出。
- protection_checks：verification、old_binding_id/new_binding_id、old_generation/new_generation（正 uint64 或 null）、policy_version、install_receipt_ref（完整 Ref 或 null）。passed 要求字段齐全、新 generation 大于旧 generation，并保留实际安装回执。安装代次 install_epoch 不能代替 binding generation。
- health_checks：verification、instance_id、new_sample_ref、new_sample_sequence、observed_at；除 verification 外未检查时可 null。passed 要求恢复后的新实例、实际新采样记录、时间和业务序号；不能只检查 PID 存活。跨记录校验要求新序号大于恢复点业务序号（恢复点序号未知时不伪造比较）。
- outcome=restored 要求五组全 passed、没有 error、新 instance_id 与旧实例不同；real 的完整恢复需 runtime_verified=true。fixture 可以演示模拟 restored，但 runtime_verified 必须 false，不能计入真实实验。
- outcome=failed/rescue_required 要求 error；incomplete 用于尚未完成的报告。未检查项必须列入 unchecked_items，不能改写为 passed。

### 快照与证据文件

Snapshot.manifest_ref 是完整 Ref，manifest_hash 必须等于其中 sha256，核验被引用 manifest 的原字节。示例放在 evidence/snapshot-manifest.json，避免占用 run 的 ScenarioManifest 文件名 manifest.json。实际快照内容/元数据清单由 C 生成并核验，业务序号未知时填 null。

模型中的 approved 快照必须 real、readonly=true、有 reviewer/reviewed_at 且审核不早于快照创建。`validate_recovery_point` 进一步要求 baseline/periodic、相同服务及恢复点 ID、创建不晚于事故；fixture、未批准、事故后生成的点不能作为真实恢复前置。该函数不证明路径或子卷当前只读，A/C 仍须查询实际对象及核对 manifest。

`validate_recovery_context(incident, snapshot, report)` 检查身份、来源、时间、终态和新采样关系；快照可来自较早的 baseline run，不强求与事故 run_id 相同。若恢复点不存在，失败/未完成报告可传 snapshot=None，不要求伪造子卷信息；restored 必须有 Snapshot。`validate_recovery_package(root)` 读取 incident.json/recovery_report.json 及存在时的 snapshot.json，检查 checksums.sha256 全覆盖、所有 Ref 原字节 hash 和模型关系。它是**独立的可选校验入口**，尚未自动接到旧 Dataset.validate；C/F 在新恢复包入库前显式调用。返回 passed 不是 Linux 现场验收，结果的 runtime_verified 永远为 false。

### RTO、RPO 与未知损失

timing 固定 clock_id、start_monotonic_ns、finish_monotonic_ns、可空 healthy_monotonic_ns。同一时钟上，从接受恢复请求到第一条核验通过的新采样记录的差值取整毫秒（向下取整），才是 rto_ms；没有健康记录时 rto_ms=null。耗时不能用不同主机的单调时钟相减。started_at/finished_at/health.observed_at 另保留 UTC 记录。

loss_measurement 固定 status=measured/not_checked、method、before_ref/after_ref、last_legitimate_at/recovery_point_last_record_at；后五项未检查时可 null。measured 需要方法和前后原始证据。两条记录时间已知且可比较时，rpo_ms 为“事故前最后正常记录时间－恢复点最后正常记录时间”的整毫秒差；未知时为 null。

lost_legitimate_records/bytes 分别记录经正常记录 ID/序号及内容证据确认的丢失量，不从电压值、文件大小差或业务序号差直接猜测。可以独立为 null；任何未知指标均须在 unchecked_items 解释。status=not_checked 时 RPO 和两种损失必须全部 null，不能填 0。记录量/字节量仍由 C/F 实际测算，B 模型不会因 Ref hash 对得上就声称损失算法已核验。

### 样例与离线检查

[recovery-v1 样例目录](../../../schemas/fixtures/recovery-v1/README.txt) 包含三个正式形状的 fixture、模拟证据和 checksums。快照为 validated/pending，不伪造审批；模拟报告显示 RTO=1500ms、RPO=2000ms、丢失 2 条，但字节损失未知（null）。这些数值不能作为真实实验成果。

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
& '.\.venv\Scripts\python.exe' -c "from gateguard.contracts.recovery import validate_recovery_package; print(validate_recovery_package('schemas/fixtures/recovery-v1'))"
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests/policy -p test_recovery.py -v
```
