# GateGuard BPF 策略 map ABI（A 发布，v1.0 已冻结）

- 发布角色：A（系统构建）
- 文档版本 3.2，数据 schema 3.1
- 状态：**v1.0 已冻结（A/B 四点对齐完成，2026-12-01）**。本文定义 B 编译出的规则如何编码进内核 BPF map，供 A 的 BPF LSM 程序在 `file_open`/`file_permission` 钩子里做访问裁决，用于接通 `Policy.compile` 与 `Guard.install`。冻结记录见 §10。
- 对应 08 契约第 5 节：A 的 `Guard.capabilities/install/set_mode`，以及「A/B 必须在首批策略编译安装前发布 map ABI 的键值布局、上限、字节序和原子更新协议」。

## 1. 目标与范围

本 ABI 定义：B 编译出的规则如何被编码进内核 BPF map，供 A 的 BPF LSM 程序在 `file_open`/`file_permission` 钩子里做访问裁决。首版只覆盖：

- 后端：BPF LSM（`lsm/file_open` + 后续 `lsm/file_permission`）
- 主体：单一登记目标（cgroup_id 识别）
- 动作：`read` / `write`（对应 B 当前 `SUPPORTED_ACTIONS`）
- 对象：`ResourceCatalog` 的逻辑资源，路径 = `live_root / root_relative_path / relative_path`
- effect：固定 `allow`；scope 内无匹配 = 默认 deny

不覆盖：create/remove/rename/truncate/mmap/exec/connect（首版动作集之外），多服务、目录递归规则（`match=directory` 首版暂不实现，编译期报 `CAPABILITY_UNSUPPORTED`）。

## 2. map 清单

| map 名 | 类型 | 用途 | key | value |
|---|---|---|---|---|
| `gg_target` | `BPF_MAP_TYPE_HASH` | 登记目标 cgroup_id | `u32`（固定 0） | `u64`（目标 cgroup_id） |
| `gg_meta` | `BPF_MAP_TYPE_HASH` | 存放 binding generation + policy_version | `u32`（固定 0） | `struct gg_meta` |
| `gg_rules` | `BPF_MAP_TYPE_HASH` | 精确规则表（allow 白名单） | `struct gg_rule_key` | `struct gg_rule_val` |

> `gg_target` 独立成表，与规则表解耦：目标识别（cgroup）与规则匹配（对象+动作）分属两个层次，对应契约里「cgroup 用于目标识别」「规则按资源/动作」的分离。

## 3. 结构定义（C 语言，内核态与用户态共享）

### 3.1 `struct gg_meta`

```c
struct gg_meta {
    __u32 map_abi_version;   // 本 ABI 版本，首版 = 1
    __u64 binding_generation; // 来自 Bindings.generation（C 统一分配），安装时核验
    __u32 rule_count;        // 当前已装入 gg_rules 的规则数
    __u32 reserved;          // 预留，置 0
    char  policy_version[32]; // PolicyBundle.policy_version 字符串（不足补 0）
};
```

### 3.2 `struct gg_rule_key`

```c
struct gg_rule_key {
    __u32 subject_hash;     // subject_id 的 FNV-1a 32bit 哈希
    __u32 resource_hash;    // resource_id 的 FNV-1a 32bit 哈希
    __u32 action;           // 0=read, 1=write（见 §5 动作编码）
    __u32 reserved;         // 预留，置 0（保证 key 16 字节对齐）
};
```

### 3.3 `struct gg_rule_val`

```c
struct gg_rule_val {
    __u32 subject_hash;     // 回存，用于哈希冲突校验
    __u32 resource_hash;    // 回存
    __u32 action;           // 回存
    __u8  allow;            // 固定 1（effect=allow）
    __u8  path_len;         // relative_path 字节长度（不含结尾 0，<= 240）
    char  relative_path[240]; // 相对 live_root 的 POSIX 相对路径，0 结尾
};
```

> 回存 subject/resource/action 是为了在哈希冲突时做「全字段复核」，避免仅凭 hash 误判。relative_path 用**相对 live_root 的逻辑路径**（如 `config/device.json`），不用绝对路径，也不含 inode。

> **rule_id 不进 BPF map**：`rule_id`（如 `exact:0042`）是 B 侧规则载荷的溯源字段，仅用于把真实裁决对应回规则来源、便于审计与诊断。A 在 `install` 时把它编码进 `InstallReceipt` 的逐规则结果里，但**不写入 `gg_rules` 的 key/value**——内核态裁决不依赖 rule_id，map 布局保持最小。

## 4. 字节序与对齐

- 全字段 **小端**（x86_64 原生序，本首版仅支持 x86_64，不跨架构）。
- 结构体使用 `#pragma pack` 语义：按字段自然对齐，无尾部填充陷阱；用户态与内核态用**同一份头文件**编译，杜绝两侧布局漂移。
- key 的 `reserved` 必须置 0，`bpf_map_update_elem`/`lookup_elem` 的 key 尺寸恒为 `sizeof(struct gg_rule_key)`（16 字节）。

## 5. 动作编码

| 动作 | `action` 值 |
|---|---|
| `read` | 0 |
| `write` | 1 |

- 首版 actions 集合 = `{read, write}`，与 B `SUPPORTED_ACTIONS` 一致。
- **这是 ABI 层的枚举值**。业务规格、Profile 与日志仍使用 `"read"`、`"write"` 字符串；只有进入 map key 时才映射为 `0`/`1`。
- `0` 是合法的 read，**不能当作「未设置」**；未知编码（`≥ 2`）必须拒绝，`compile`/`install` 均报错，不静默放行。
- 若后续改用权限位图，需**另行约定新 ABI 版本**，不能与这套枚举编码混用。
- 若 Profile 中出现 read/write 之外的动作，`compile` 阶段报 `CAPABILITY_UNSUPPORTED`，不进 map。
- `open` 的「打开意图」映射到 write 的规则在首版**不实现**（对应 B-E 交接第 5 条：open 无 flags 条件字段），相关行为列为 `unspecified` 观察项，不虚构「可写打开拒绝」。

## 6. 容量上限

| map | max_entries | 依据 |
|---|---|---|
| `gg_target` | 1 | 单目标 |
| `gg_meta` | 1 | 单份元数据 |
| `gg_rules` | 4096 | 首版精确规则数上界，足够单服务 exact 规则；编译超限报 `PRECONDITION_FAILED` |

## 7. 原子更新协议（关键）

对应 A 提示词「绑定过期或失败不半更新」，以及 08 第 7 节「完整安装后原子切换，校验 binding generation 与 ABI」。

采用**双代（generation）+ 全量替换 + 校验**三步：

1. **预校验**：`install(bundle)` 先检查 `bundle.map_abi_version == 1`、`bundle.binding_id + binding_generation` 与当前可信登记**完全一致**（较旧或「未来代次」均拒绝，不能只判断数字更大就接受）、`policy_version` 合法、规则数 ≤ 4096。任一不满足 → 直接报错，**不触碰任何 map**。
2. **写入 staging 代**：把新规则写入一个**影子 map 实例**（A 侧维护 `gg_rules_next` 或复用一个独立 map 对象），全部 `update_elem` 成功后才算 staging 完成；任何一条失败 → 丢弃 staging，报告失败，`gg_rules` 保持不变。
3. **原子切换**：通过 `bpf_map__inner`/替换 map 指针或 `BPF_MAP_FREEZE`+重建 link 的方式，让内核态钩子**一次性**看到新 map 内容；切换完成后更新 `gg_meta`（binding_generation、policy_version、rule_count）。切换失败 → 回滚到旧 map，保持旧代生效。

> 首版实现细节（用 inner map 还是 map-in-map 还是替换 link）由 A 在 `Guard.install` 落地时选定并记录在 `docs/handoffs/A.md`，本 ABI 只承诺语义：**要么旧代完整生效，要么新代完整生效，不存在中间态**。

## 8. 与 B 的编译/安装接口对接

- B `compile(profile, capabilities, bindings) -> PolicyBundle`：产出 `PolicyBundle`（含 `bundle_id`、`policy_version`、`capability_id`、`binding_id`、`map_abi_version=1`、编译后的规则载荷、diagnostics、checksum）。
- 规则载荷序列化为 JSON，单条结构固定为：

```json
{
  "rule_id": "exact:0042",
  "subject_id": "collector",
  "resource_id": "config",
  "action": 0,
  "relative_path": "device.json"
}
```

  其中 `action` 用 ABI 层枚举 `0=read`/`1=write`。约定：
  - v0.1 只支持 **exact、allow** 规则；一条规则含 read/write 两个动作时，**展开为两条记录**（同一 `rule_id` 可带动作后缀区分）。
  - 目录规则（`match=directory`、`recursive`、`max_depth>0`）**明确报 `CAPABILITY_UNSUPPORTED`**，不能悄悄扩大范围。
  - `rule_id` 用于把真实裁决对应回规则来源；A 不据此猜 cgroup 或文件对象。
  - 这只是**规则载荷**。完整 Bundle 仍需版本、ABI、能力/绑定引用、checksum，以及**保护 scope**——scope 不能从允许列表反推，否则没有允许项的 reports 区可能漏掉保护。
- A `install(bundle, expected_version)`：校验 `map_abi_version`、binding `generation`、`expected_version`（可选），根据**可信 Bindings** 将逻辑主体/资源/路径转换为实际 map 键（subject_hash/resource_hash/action + relative_path），执行 §7 原子更新，返回 `InstallReceipt`（含实际 map_abi_version、generation、rule_count、逐规则 `rule_id` 结果、checksum 校验结果）。A 不能只靠载荷里的字符串猜测 cgroup 或文件对象。
- 哈希函数：`subject_hash`/`resource_hash` 统一用 **FNV-1a 32bit**（实现见附录），A/B 两侧共用同一实现，保证 hash 一致。

## 9. 未覆盖 / 明确不支持（如实记录）

- `match=directory`、`recursive`、`max_depth>0`：首版不实现，compile 报 `CAPABILITY_UNSUPPORTED`。
- read/write 之外动作：同上。
- 多服务、多目标：`gg_target` 单值，首版单目标。
- 软/硬链接、rename、mmap、O_TRUNC、旧/继承 fd：本 ABI 不承诺覆盖，边界在阶段 5 单独实测，发现可绕过则缩小结论或修复。
- 哈希冲突：通过 §3.3 全字段回存复核兜底；若仍冲突（理论极小概率）则报 `POLICY_CONFLICT` 拒装，不静默放行。

## 10. 冻结记录（A/B 四点对齐结论，2026-12-01）

1. **`policy_version` 用 32 字节定长字符串：接受。** 当前 `profile:<20位hex>` 为 28 个 ASCII 字节（含 NUL 29 字节），够用。统一规定：最多 31 个 ASCII 字节、余下补零；超长、非 ASCII、含内嵌 NUL 时明确报错，不截断；版本号仅用于**相等性校验**，不按字符串大小判断新旧。
2. **动作编码 `read=0 / write=1`：接受。** 这是 ABI 层枚举值；业务规格/Profile/日志仍用 `"read"`/`"write"` 字符串；`0` 是合法 read，不能当「未设置」；未知编码必须拒绝；后续权限位图需另行约定，不与本编码混用。（见 §5）
3. **规则载荷：接受用于 v0.1 精确规则，增加 `rule_id`。** 单条结构见 §8；v0.1 只支持 exact、allow；目录规则明确报不支持；`rule_id` 用于溯源；完整 Bundle 仍需版本/ABI/能力/绑定引用/checksum 与保护 scope。A 据可信 Bindings 转实际 map 键，不靠字符串猜 cgroup/文件对象。
4. **binding generation 由 C 统一分配、B 携带、A 核验。** 流程固定为：

   > C 分配并持久记录 generation → A 解析/核验当前对象绑定 → B 将其原样带入 Bundle → A 安装时核验。

   约定：正整数 `uint64` 从 1 开始；新实例/目标 cgroup 或挂载/文件对象**重新绑定**时递增；仅更新规则、绑定对象未变时**不递增**；C 重启后不得把计数重置并复用旧绑定；Bundle 用 `binding_generation` 字段，值复制自 `Bindings.generation`；A 安装时核对 `binding_id + generation` 与当前可信登记**完全一致**，较旧或「未来代次」均拒绝，不能只判断「数字更大就接受」。（例：恢复后登记 generation=2，旧的 generation=1 Bundle 必须失效。）

> 完整 map 的字段宽度、对齐、容量与原子切换方式（§2–§7）已由本 ABI 定义；B 的 `Policy.compile` 需按本约定实现后方可产出可安装 Bundle。B 侧当前 `Policy.compile` 为占位符，A/B 下一步以本文为准联调。

## 附录：FNV-1a 32bit 哈希（C 与 Python 等价实现）

```c
// C / BPF 侧
static inline __u32 fnv1a32(const char *s) {
    __u32 h = 2166136261u;
    while (*s) { h ^= (unsigned char)*s++; h *= 16777619u; }
    return h;
}
```

```python
# Python 侧（B 离线校验用，须与 C 侧逐字节一致）
def fnv1a32(s: str) -> int:
    h = 2166136261
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h
```

> 两侧对同一 `subject_id`/`resource_id`（UTF-8 字节）哈希结果必须一致，这是 A/B 联调的第一条自检项。
