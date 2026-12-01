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

样例构建/演示/导出工具在 `02_B_策略引擎/`，只创建明确指定的新输出目录，不使用 force 删除旧目录。操作方式见 [B 入口](../02_B_策略引擎/README.md)。
