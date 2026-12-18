# B → A/C：80e8d3c 导入后的接口核对

2026-12-01。本地 main/origin/main 为 `80e8d3c`，B 上次准备的接口代码、样例与文档仍是未提交变更，未丢失。本文只核对当前源码和 Windows 上可执行的 Python 数据准备逻辑；没有加载 BPF、调用 cgroup 操作或复验 A 的 Linux 实验。

## 1. 结论与三项材料入口

**A 已有可继续接入的原型，但还不是按 B 正式载荷完成的编译安装链路。** 不应继续为正式接口各自增加字段，也不应把准备回执解释成已经安装。

B 的三项输入已经准备好：

| A 请求 | B 的交付 |
|---|---|
| PolicyBundle 完整字段 | [B-install-1 §3](../07_开发规范与提示词/早期接口提案/B_编译安装接口_v1.md)：19 个顶层字段，单条 rules 保留资源根相对路径 |
| checksum 口径 | 同文 §4；[install.py](../../src/gateguard/contracts/install.py) 为参考实现，规范化向量 1729 字节，SHA-256=b954730e8772b6df8baf98d88ade8126d90d0876b4cdb324c247d53843e008f2 |
| Capabilities / Bindings | 同文 §5/6；[能力样例](../../schemas/fixtures/install-v1/capabilities.json)、[绑定样例](../../schemas/fixtures/install-v1/bindings.json)，均为不可安装的 fixture |

这批材料尚未提交/推送，所以 A 只拉 main 看不到它们。可以先交完整分发包，也可以由仓库维护者提交并同步 B 变更后再让 A 拉取。不能把“本地已准备”写成“A 已收到”。

## 2. 上次原子切换意见的更新

当前 [guard.bpf.c](../../src/gateguard/bpf/guard.bpf.c) 和 [guard_loader_bundle.c](../../src/gateguard/bpf/guard_loader_bundle.c) 已改成四组 `ARRAY_OF_MAPS`（gen_target/meta/scope/rules）加 gg_active 活跃槽位，不再按“一个 HASH_OF_MAPS value 装四张异构表数组”实现。**这一替代方向可以继续推进，之前针对旧方案的不可实现判断不应继续套到当前代码上。**

但 map-abi.md §2/7 仍是旧 gg_genmap 描述，与代码不一致。当前 bundle loader 每次新建 skeleton、填槽 0、attach 后驻留；尚未形成“在同一活跃实例连续安装新策略”的管理入口。新增 gg_inode 是独立全局表，没有跟随 gg_active 换代。因此还不能仅凭初次 attach 成功确认完整的更新/失败回滚/恢复重绑语义。

下一轮由 A 同步文档与实际布局，验证同一实例 0→1→0 更新、部分写入失败保留旧代、旧读者仍执行时不提前复用槽位，以及 inode 表随同一代变化。安装代次不要与 C 的 binding generation 混用。

## 3. 需在正式联调前对齐的事项

### R1：install/set_mode 的成功状态必须来自实际后端

位置：guard/guard.py 的 install（84 行）、_installed 赋值（119 行）、set_mode（175 行）。

当前 install 只预处理 Python 字典和保存 pending 数据，没有启动 C 加载器、检查 map/link 或等待后端完成，却将 receipt 存入 _installed。set_mode 同样只保存字典，mode=enforcing 就返回 enforced=true。源码注释说的“链路打通”实际还依赖独立 export_rules 和外部手工启动 loader。

本轮复现：将 B 的 fixture bundle 交给 Guard.install，得到四条 ok=true 的 compiled 结果，_skel 仍为 None。校验过程中没有加载内核。**这是准备阶段，不是 installed/enforced。**

要求：准备状态与真实安装状态分开；公开 install 必须由实际 loader/map/link 回执确认，失败不能更新当前已安装版本。Windows 正式执行应明确 PLATFORM_UNSUPPORTED。set_mode 必须修改并核验后端实际状态，否则报不支持，不能由字符串得出 enforced=true。

### R2：接入共享模型、checksum、当前绑定和正确 CAS

位置：guard.py _precheck（124 行）/ _compile_rule（146 行），preflight/probe.py（41 行）。

本轮 Python 复现：

- 改坏 checksum、将 binding_generation 改成 0、把 action 改成 false，当前 A install 仍接受。A 尚未核验可信当前 binding_id/generation 或 Capabilities，不能仅补一个字段名就认为预校验完成。
- 已准备版本 V1 后，传新版本 V2 且 expected_version=V1，被 A 拒绝；源码比较的是 expected_version 与新 bundle.policy_version。正确 CAS 是比较“当前已安装旧版本”，并在实际提交期间保持一致。
- A 的能力输出是 btf/bpf_lsm/kernel_version 等平铺环境信息，交给 B Capabilities 构造器会报缺 schema_version。它尚不是 B-install-1 能力记录；不能将环境特性存在直接等同于 read/write 或原子安装已实测。

要求：使用共享 PolicyBundle/Capabilities 模型与 B checksum 参考实现；依据可信当前登记核对全部关联身份。保持 action 整数类型，拒绝 bool。real 支持项需有实测证据，fixture/unverified 不得作为安装许可。现有 preflight 的环境摘要可以保留为内部探测输入，由 A 组装正式 Capabilities。

### R3：路径拼接和四个资源 scope 不能降级

位置：guard.py _compile_rule/export_rules，guard_loader_bundle.c 144—161 行，guard.bpf.c 的两个 scope 查询。

B 的载荷示例为 resource_id=config、relative_path=device.json；A 的 Python 直接对 device.json 算 hash 并导出，C 再拼 live_root/device.json，遗漏 catalog 中的 config/。当前导出的首条实际文本为 `RULE 1169120536 603940551 3308722133 0 1 device.json`。

C loader 不使用 payload 的 scope 对，而是无条件插入 (0,0)；内核也只查 (0,0)，没有根据四个可信资源根分类。**单 collector 不等于单资源。** 当前项目必须保留 config/telemetry/logs/reports：reports 无 allow 仍保护，同时 scope 外的正常系统文件继续运行。

要求：JSON rules 继续用资源根相对路径，由 A 据可信 Bindings/ResourceCatalog 拼接。B 不把资源前缀塞回 relative_path 迎合原型，也不将四个 scope 展平为无条件全目标保护。内核绝对路径 hash 可以作为 A 的内部编码，但必须统一文档、精确字节比较与长度口径，不能悄悄改变公开载荷语义。

目前 file_open 只凭 path_hash 和 allow 命中就放行，没有比较 value 保存的路径字节。安装时检测已知碰撞不能覆盖未授权文件的运行时碰撞，正式规则匹配须补全比较。

### R4：read=0 不能只存在于接口枚举

位置：guard.bpf.c file_open（196 行）和 file_permission（251 行）。

当前两个 hook 都仅处理写，读直接返回 0。因此此版本不能兑现 reports/read、其他日志/read 等拒绝预期。A 的“白名单写允许、非白名单写拒绝”报告与 read 保护是两项验证；本轮没有在 Linux 上复测它们。

要求：实现并实测当前 scope 的 read/write；或者能力记录先明确 read=unverified/unsupported，让 B 对需要 read 语义的正式 profile 报不支持。不得把 read 标为 supported 后忽略所有 read 规则，也不得未经确认改变已批准职责边界。

### R5：C 传输不能缩窄字段、静默丢项或跳过失败

位置：guard_loader_bundle.c 26/43/80/89/104/128—161/210 行。

- C 的 generation 用 unsigned 和 `%u` 解析，之后才扩成 __u64，已经失去约定的完整 uint64 范围。应全程按 uint64 解析、检查溢出、禁止默认成 1。
- MAX_RULES=256，但公开上限为 4096；超出时解析器静默忽略。应对齐上限或显式拒绝超限，不得改变规则后仍报告原数目。
- RULE 的 got>=5 允许没有路径的记录；超长路径会被截断；未知/错误行不拒绝，META 数目不与实际载入数互证。
- 内层 map 多处 update 返回值未检查；允许文件 stat 失败仅打印“跳过 inode”。这些失败都需要终止准备、关闭新对象并保留旧代，而不是继续激活。
- gg_inode 需与 scope、动作、对象绑定及代次一起设计，不能作为跨代、无资源范围的全局白名单。

本节为源码静态核对，不是本机运行了 C loader 的证明。

### R6：Collector 输出先通过既有 Event 契约

位置：collector/collector.py _on_event（约 80—121 行）。

当前新增顶层 access_intent，既有 3.1 Event 拒绝未知字段；event_id/ts 又是 None。用合成 raw 数据调用 _on_event 后，即使桥接端补上 event_id 和 UTC 时间，仍报 `DATA_INVALID: Event.access_intent: unknown field`。

要求：公开 emit 的 Event 保持 schema 3.1，operation=open、原始 flags 保留；打开意图可以用于解释或另行协商扩展，但不能未经公共契约就新增 raw 字段。若这是内部待完成记录，应明确命名为内部 raw，并由桥接器形成可校验 Event 后再交 C/F。不要把写意图当成已经发生且成功的 write 系统调用。

## 4. 这轮 B 做了什么、没有做什么

- 核对 A 的提交和文件，确认 B 材料全部仍在；未切分支、覆盖 A 文件、提交或推送。
- 运行上述 Python 准备逻辑/事件适配检查，只使用合成 fixture；没有调用 Linux cgroup/LSM 操作。
- B 的样例包只读校验 passed；新增 19 项安装接口单测在导入后再次全部通过。当前 compile 仍报 CAPABILITY_UNSUPPORTED。
- 记录这份对齐清单，更新 B 的交接文件；A 的实际内核能力、重复安装和恢复安全性仍由 Linux 实测验收。

此前 B 全量 68 项和 F 19 项的结果保留为前一轮记录，这次没有因文档变动重复运行全套。

## 5. 下一步交接顺序

1. 将 B-install-1 材料同步给 A/C；B 继续维护共同模型/字段口径，A 不继续自拟正式 bundle。
2. A 先接模型、checksum、可信绑定、路径拼接与真实回执；C 提供可信当前登记。同步 map 文档与实际四表/活跃槽位/inode 方案。
3. A 交能够通过 B 模型和引用校验的真实 Capabilities/Bindings 小样；所需动作 unverified 不强行通过。B 再实现正式 Policy.compile，交付可复现的正/反 bundle。
4. 联调至少验证：四个目录的读写边界、scope 外访问、旧绑定拒装、篡改拒装、完整 uint64、同一实例更新及失败保持旧代。通过后再冻结完整 ABI。
