# B 首批可调用接口

2026-12-01，B-0.1.0，schema 3.1。模块导入不依赖 root、BPF、cgroup 或第三方库。统一 `gateguard.cli` 继续由 C 实现；这里提供 Python API 和 B 专用演示脚本。

| 接口 | 当前行为 |
|---|---|
| `Dataset.validate(dataset_dir)` | 完整数据包结构与一致性检查，返回 DatasetValidationReport |
| `Policy.learn(dataset_dir, config, output_dir)` | 仅 method=exact，生成全新输出目录；输入只读，返回 LearnResult |
| `Policy.judge(event, profile)` | 对已确认逻辑对象的 NormalizedEvent 做离线判断；返回 Decision，enforced 永远 false |
| `Policy.explain(profile, rule_id)` | 返回 RuleExplanation：中文说明、原始来源和限制 |
| `Policy.validate_replay(profile, dataset_dir, split)` | 只回放正常 train/validation，返回 ValidationReport |
| `Policy.compile(profile, capabilities, bindings)` | 明确返回 CAPABILITY_UNSUPPORTED，等待 A/B 的真实 ABI/绑定联调 |

2026-12-01 补充：`Capabilities`、`Bindings`、`PolicyBundle` 的 `B-install-1` 字段、模型、checksum 和 fixture 已交付，见 [B → A/C 编译安装接口](B_编译安装接口_v1.md)。`gateguard.contracts.install` 提供规范化 checksum 和引用数据的一致性检查；不加载 BPF，不替代 compile/install。A v1.1 的“一次 outer 引用四张不同内层表”仍需修正，完整内核 ABI 未验收。

judge 保留 08 的调用形式，首批增加接受已定义的 NormalizedEvent 派生记录。原始 Event 没有可信逻辑相对路径时返回 unsupported/NORMALIZATION_REQUIRED，不凭绝对路径猜测授权。其他主体/资源、未支持动作和未解析对象也返回 unsupported；在声明范围内无匹配规则才返回 deny。三者不能混算阻断率。

LearnResult 包含 profile_path、report_path、provenance_path、input_hashes、status。RuleExplanation/ValidationReport/各模型提供 `to_dict()`。回放 coverage 以规范化记录为单位，零分母为 null；它不是独立操作阻断率或真实业务完成率。

错误使用 `ContractError`，含 code/message/location/context，`to_dict()` 导出约定的 code/message/retryable/context。常见 code 为 DATA_INVALID、SCHEMA_UNSUPPORTED、PRECONDITION_FAILED、POLICY_CONFLICT、CAPABILITY_UNSUPPORTED。B 演示脚本错误返回退出码 2；C 门面后续按 08 映射完整退出码。

样例构建/演示/导出工具在 `02_B_策略引擎/`，只创建明确指定的新输出目录，不使用 force 删除旧目录。操作方式见 [B 入口](../02_B_策略引擎/README.md)。
