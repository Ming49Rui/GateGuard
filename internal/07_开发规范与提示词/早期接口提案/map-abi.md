# GateGuard BPF 策略 map ABI（A 发布，v1.1 修订稿）

- 发布角色：A（系统构建）
- 文档版本 3.2，数据 schema 3.1
- 状态：**v1.1 修订稿（针对 B 对 v1.0 的五点意见修订，待 B 复核后冻结）**。本文定义 B 编译出的规则如何编码进内核 BPF map，供 A 的 BPF LSM 程序在 `file_open`/`file_permission` 钩子里做访问裁决，用于接通 `Policy.compile` 与 `Guard.install`。修订记录见 §11。
- 相对 v1.0 的变更：map key 纳入路径标识（§3.2/§3.3）；新增 `gg_scope` 表落实保护 scope（§2/§6/§8）；原子切换选定 map-in-map 机制（§7）；明确字段偏移与自然对齐（§4）。

## 1. 目标与范围

本 ABI 定义：B 编译出的规则如何被编码进内核 BPF map，供 A 的 BPF LSM 程序在 `file_open`/`file_permission` 钩子里做访问裁决。首版只覆盖：

- 后端：BPF LSM（`lsm/file_open` + 后续 `lsm/file_permission`）
- 主体：单一登记目标（cgroup_id 识别）
- 动作：`read` / `write`（对应 B 当前 `SUPPORTED_ACTIONS`）
- 对象：`ResourceCatalog` 的逻辑资源，路径 = `live_root / root_relative_path / relative_path`
- effect：固定 `allow`；scope 内无匹配 = 默认 deny；scope 外 = 放行（不保护）

不覆盖：create/remove/rename/truncate/mmap/exec/connect（首版动作集之外），多服务、目录递归规则（`match=directory` 首版暂不实现，编译期报 `CAPABILITY_UNSUPPORTED`）。

## 2. map 清单

| map 名 | 类型 | 用途 | key | value |
|---|---|---|---|---|
| `gg_target` | `BPF_MAP_TYPE_HASH` | 登记目标 cgroup_id | `u32`（固定 0） | `u64`（目标 cgroup_id） |
| `gg_meta` | `BPF_MAP_TYPE_HASH` | 单份代元数据（binding generation + policy_version） | `u32`（固定 0） | `struct gg_meta` |
| `gg_scope` | `BPF_MAP_TYPE_HASH` | 保护 scope：受保护的 (subject, resource) 集合 | `struct gg_scope_key` | `u32`（恒 1，仅作存在标记） |
| `gg_rules` | `BPF_MAP_TYPE_HASH` | 精确规则表（allow 白名单） | `struct gg_rule_key` | `struct gg_rule_val` |
| `gg_genmap` | `BPF_MAP_TYPE_HASH_OF_MAPS` | 代切换外层表：一个 gen 引用上面四张内层表 | `u32`（固定 0） | 内层 map fd 数组 |

> `gg_target` 独立成表，与规则表解耦：目标识别（cgroup）与规则匹配（对象+动作）分属两个层次，对应契约里「cgroup 用于目标识别」「规则按资源/动作」的分离。
>
> `gg_scope` 解决 B 第 4 点：**scope 不能从 allow 列表反推**。没有 allow 规则的 (subject, resource) 只要在 scope 内就受保护（默认 deny），scope 外的系统文件不受影响（放行）。裁决先查 scope，再查规则。
>
> `gg_genmap` 是 map-in-map 的外层表，用于整代原子切换（§7）。

## 3. 结构定义（C 语言，内核态与用户态共享）

所有结构体在 x86_64 下按**自然对齐**（无 `#pragma pack`），两侧用同一份头文件编译，并用 `_Static_assert`/`offsetof` 固定偏移与尺寸。写入前整结构 `memset(0)`。

### 3.1 `struct gg_meta`

```c
struct gg_meta {
    __u32 map_abi_version;   // 本 ABI 版本，首版 = 1
    __u32 reserved0;         // 自然对齐填充，恒 0（不重排，固定偏移）
    __u64 binding_generation; // 来自 Bindings.generation（C 统一分配），安装时核验
    __u32 rule_count;        // 当前代已装入 gg_rules 的规则数
    __u32 scope_count;       // 当前代已装入 gg_scope 的条目数
    char  policy_version[32]; // PolicyBundle.policy_version 字符串（≤31 字节补 0）
};
// x86_64 自然对齐偏移：map_abi_version=0, reserved0=4, binding_generation=8,
//                          rule_count=16, scope_count=20, policy_version=24
// 总长 56 字节，对齐 8 字节。
_Static_assert(sizeof(struct gg_meta) == 56, "gg_meta size");
```

> B 第 1 点确认：字段布局保留，不重排。第一个 `__u32` 后 4 字节填充可接受；写入前整结构清零；用 `sizeof`/`offsetof` 静态断言固定。`reserved0` 显式命名填充，避免隐式 padding 陷阱。

### 3.2 `struct gg_rule_key`

```c
struct gg_rule_key {
    __u32 subject_hash;     // subject_id 的 FNV-1a 32bit 哈希
    __u32 resource_hash;    // resource_id 的 FNV-1a 32bit 哈希
    __u32 path_hash;        // relative_path（相对 live_root 的实际拼接路径）FNV-1a 32bit
    __u32 action;           // 0=read, 1=write（见 §5 动作编码）
};
// 16 字节，自然对齐为 4 字节。
_Static_assert(sizeof(struct gg_rule_key) == 16, "gg_rule_key size");
```

> **B 第 2 点修订**：key 加入 `path_hash`，区分同一资源下的不同文件（如 `config/a.json` vs `config/b.json`）。`path_hash` 基于 A 据可信 ResourceCatalog 拼出的**相对 live_root 的实际路径**（§8.2），保证不同文件 key 不同。
>
> 原 v1.0 的 `reserved` 字段移除：subject_hash/resource_hash/path_hash/action 四字段正好 16 字节，无需填充。

### 3.3 `struct gg_rule_val`

```c
struct gg_rule_val {
    __u32 subject_hash;     // 回存，哈希碰撞复核
    __u32 resource_hash;    // 回存
    __u32 path_hash;        // 回存
    __u32 action;           // 回存
    __u8  allow;            // 固定 1（effect=allow）
    __u8  path_len;         // relative_path 实际字节长度（不含结尾 0）
    char  relative_path[240]; // 相对 live_root 的拼接路径（UTF-8），0 结尾
};
```

> **B 第 3 点修订**：`relative_path` 存**相对 live_root 的完整拼接路径**（如 `config/device.json`），含结尾 NUL 时内容最多 **239 个 UTF-8 字节**（`path_len` 记不含 NUL 的实际字节数，≤239）。长度检查针对**拼接后的实际编码**，超长拒绝（报 `PRECONDITION_FAILED`），不截断。
>
> 回存 subject/resource/path/action 四元组用于哈希碰撞时的全字段复核；**碰撞识别不依赖 value 里重复存的同一组 hash**，而是 A 安装时用可信 ResourceCatalog 的**原始 ID**（subject_id/resource_id/拼接路径）在用户态做等价检测，发现不同原始 ID 哈希到同一 key 即报 `POLICY_CONFLICT` 拒装（§9）。

### 3.4 `struct gg_scope_key`

```c
struct gg_scope_key {
    __u32 subject_hash;     // subject_id 的 FNV-1a 32bit
    __u32 resource_hash;    // resource_id 的 FNV-1a 32bit
};
// 8 字节，自然对齐 4 字节。
_Static_assert(sizeof(struct gg_scope_key) == 8, "gg_scope_key size");
```

> scope 条目只到 (subject, resource) 粒度，不包含具体文件——这是「保护范围」，而非「允许列表」。文件级裁决由 `gg_rules` 决定，scope 内无规则则默认 deny。

## 4. 字节序与对齐

- 全字段 **小端**（x86_64 原生序，本首版仅支持 x86_64，不跨架构）。
- **明确采用自然对齐**，不使用 `#pragma pack`；各结构体偏移见 §3 注释，两侧用同一份头文件 + 静态断言固定，杜绝布局漂移。
- key 尺寸：`gg_rule_key` 恒 16 字节、`gg_scope_key` 恒 8 字节、`gg_meta`/`gg_target` 的 key 恒 4 字节（`u32` 固定 0）。`bpf_map_update_elem`/`lookup_elem` 按对应 `sizeof` 传尺寸。
- 写入前整结构 `memset(0)`，避免未初始化字节进入 map。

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
| `gg_meta` | 1 | 单份代元数据 |
| `gg_scope` | 4096 | scope 条目数上界（(subject, resource) 对） |
| `gg_rules` | 4096 | 首版精确规则数上界；编译超限报 `PRECONDITION_FAILED` |
| `gg_genmap` | 1 | 单代外层表（map-in-map 外层固定 1 个槽位） |

## 7. 原子更新协议（关键，map-in-map 机制）

对应 A 提示词「绑定过期或失败不半更新」，以及 08 第 7 节「完整安装后原子切换，校验 binding generation 与 ABI」。

**B 第 5 点确认**：`BPF_MAP_FREEZE` 只限制后续用户态修改，本身不能切换策略；`bpf_map__inner` 也不是确定的切换接口。故选定 **map-in-map**（`BPF_MAP_TYPE_HASH_OF_MAPS`）作为切换机制：

- `gg_genmap`（外层 hash-of-maps，key 固定 0）的 value 是一个**内层 map 引用数组**，指向当前代生效的四张表：`gg_target`、`gg_meta`、`gg_scope`、`gg_rules`。
- 内核态钩子每次裁决先 `bpf_map_lookup_elem` 外层 `gg_genmap`，取出当前代的内层表指针，再在内层表上查 target/scope/rules。**四张表通过同一次外层引用绑定为同一代**，不存在「先切规则、再单独更新 meta」的版本不一致窗口。
- 切换 = `bpf_map_update_elem(gg_genmap, 0, 新代内层表数组)`，这是一个原子操作，内核态下一秒看到的就是**完整新代**或**完整旧代**。

三步流程：

1. **预校验**：`install(bundle)` 检查 `bundle.map_abi_version == 1`、`bundle.binding_id + binding_generation` 与当前可信登记**完全一致**（较旧或「未来代次」均拒绝，不能只判断数字更大就接受）、`policy_version` 合法、scope/规则数 ≤ 4096。任一不满足 → 直接报错，**不触碰任何 map**。
2. **构建新代内层表**：新建一套内层表实例（`gg_target`/`gg_meta`/`gg_scope`/`gg_rules` 各建一份新实例，或复用预分配的影子表），逐条 `update_elem` 写入；全部成功后才算 staging 完成。任何一条失败 → 丢弃整套新代内层表，报告失败，当前代不受影响。
3. **原子切换**：一次 `bpf_map_update_elem(gg_genmap, 0, 新代内层表)` 完成切换；切换后 A 记录本次已安装的 binding_generation/policy_version/rule_count/scope_count 供下次预校验比较。切换失败（理论上外层表更新失败）→ 丢弃新代，旧代继续生效。

> 语义承诺不变：**要么旧代完整生效，要么新代完整生效，不存在中间态**。目标（cgroup）、scope、规则、版本元数据四者始终同属一代。

## 8. 与 B 的编译/安装接口对接

### 8.1 编译接口

- B `compile(profile, capabilities, bindings) -> PolicyBundle`：产出 `PolicyBundle`，字段名待完整冻结（见 §10），至少含：`bundle_id`、`policy_version`、`capability_id`、`binding_id`、`map_abi_version=1`、编译后的规则载荷、`scope`、diagnostics、checksum。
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
  - 规则载荷里的 `relative_path` 保持**相对资源根**（如 `device.json`）。

### 8.2 scope 与资源识别（B 第 4 点落实）

- Bundle 携带 **scope**（`(subject_id, resource_id)` 集合，来自 Profile.scope 的 subjects×resources 笛卡尔积，或 B 显式给出）。A 安装时据此填充 `gg_scope`。
- **资源识别**：A 根据**可信 Bindings + ResourceCatalog** 完成逻辑资源到实际路径的转换，不靠载荷里的字符串猜测：
  - `resource_id` → 查 ResourceCatalog 得 `logical_root` + `root_relative_path`；
  - `relative_path`（相对资源根）→ 拼接为相对 live_root 的实际路径：`root_relative_path + "/" + relative_path`；
  - 最终 map 里的 `path_hash` 与 `relative_path` 均基于这个**拼接后的路径**。
- 裁决语义（与 B `decide` 一致）：
  - 主体不在 target cgroup → 不保护，放行；
  - `(subject_hash, resource_hash)` 不在 `gg_scope` → **OUT_OF_SCOPE，放行**（不拦 scope 外系统文件）；
  - 在 scope 内 → 查 `gg_rules`：命中 → allow；未命中 → **DEFAULT_DENY**（没有 allow 规则的 reports 区也受保护）。

### 8.3 安装接口

- A `install(bundle, expected_version)`：校验 `map_abi_version`、binding `generation`、`expected_version`（可选），执行 §7 map-in-map 原子切换，返回 `InstallReceipt`（含实际 map_abi_version、generation、rule_count、scope_count、逐规则 `rule_id` 结果、checksum 校验结果）。
- 哈希函数：`subject_hash`/`resource_hash`/`path_hash` 统一用 **FNV-1a 32bit**（实现见附录），A/B 两侧共用同一实现，保证 hash 一致。

## 9. 未覆盖 / 明确不支持（如实记录）

- `match=directory`、`recursive`、`max_depth>0`：首版不实现，compile 报 `CAPABILITY_UNSUPPORTED`。
- read/write 之外动作：同上。
- 多服务、多目标：`gg_target` 单值，首版单目标。
- 软/硬链接、rename、mmap、O_TRUNC、旧/继承 fd：本 ABI 不承诺覆盖，边界在阶段 5 单独实测，发现可绕过则缩小结论或修复。
- **哈希碰撞**：A 安装时用可信 ResourceCatalog 的**原始 ID** 在用户态做等价检测——若两个不同 `(subject_id, resource_id, 拼接路径)` 哈希到同一 key，报 `POLICY_CONFLICT` 拒装，不静默放行。内核态 value 回存四元组仅作运行时复核兜底，不是碰撞识别的唯一依据。

## 10. 待冻结项（B 复核后固定）

1. `PolicyBundle` 完整字段名清单（`bundle_id`/`policy_version`/`capability_id`/`binding_id`/`map_abi_version`/`rules`/`scope`/`diagnostics`/`checksum` 的精确命名与类型）。
2. `checksum` 的计算口径（对哪些字段、用何种哈希、顺序如何归一化）。
3. `Capabilities` / `Bindings` 的字段样例（B 交付，A 据此实现预校验与资源识别）。

## 11. 修订记录

- **v1.0（2026-12-01）**：四点对齐（policy_version 32B 定长、read=0/write=1、规则载荷含 rule_id、generation 由 C 分配/B 携带/A 核验）后冻结。
- **v1.1（2026-12-01）**：按 B 对 v1.0 的五点意见修订：
  1. §3.1 保留字段布局、明确偏移与 `_Static_assert`，`binding_generation` 用 `__u64`，新增 `reserved0` 命名填充；§4 改为自然对齐、去 `#pragma pack`。
  2. §3.2 key 加入 `path_hash` 区分文件；碰撞识别改为基于可信目录原始 ID 检测。
  3. §3.3 `relative_path` 统一为「相对 live_root 拼接路径」，长度检查针对拼接后编码，超长拒绝不截断。
  4. §2 新增 `gg_scope` 表落实保护 scope；§8.2 明确资源识别与裁决语义。
  5. §7 选定 map-in-map（`gg_genmap` + 内层表）作为原子切换机制，保证目标/scope/规则/元数据同代。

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

> 两侧对同一 `subject_id`/`resource_id`/拼接路径（UTF-8 字节）哈希结果必须一致，这是 A/B 联调的第一条自检项。

## 12. 实现备注（2026-12-01，A 落地反馈）

以下为实现过程中确认的约束，供 B 编译规则时对齐：

1. **单目标场景的 subject/resource 占位**：首版单服务单资源，内核态按 `(0, 0)` 查 `gg_scope` 与 `gg_rules` 的 subject_hash/resource_hash。**安装时必须同样写 `(0, 0)`**，否则规则永远查不到（会静默全放行）。真实 hash 保存在 value 的审计字段中。多 subject/resource 需扩展 ABI 版本。
2. **`path_hash` 基于实际绝对路径**：内核态 `bpf_d_path` 得到的是绝对路径（如 `/tmp/x/config/device.json`），故 `path_hash` 必须用「live_root + root_relative_path + relative_path」的完整路径计算，不能用相对路径。
3. **`file_open` 用 `f_flags & O_ACCMODE`**：该 hook 中 `f_mode` 可能未初始化，ABI 使用者须注意。
4. **`file_permission` 无法用 `bpf_d_path`**：该 hook 用 inode+dev 标识文件（`gg_inode` 表），是 `file_open` 的补充，用于覆盖已打开/继承 fd 的写。
5. **读写分离口径**：`file_open` 按 `O_WRONLY/O_RDWR` 判写；`file_permission` 按 `MAY_WRITE|MAY_APPEND` 判写。两者都对同一份 `gg_rules` 的 action=1 记录生效。

## 13. v1.2 实际实现（响应 B-install-1 核对记录，2026-12-01）

本节描述**代码已落地的布局**，取代 §2/§7 中旧的 `gg_genmap` 单槽四表描述。B 已确认旧方案不可实现（`HASH_OF_MAPS` 一个 value 只能引用一张同布局内层 map，不能是四张异构 map 的 FD 数组）。

### 13.1 实际 map 布局

| map | 类型 | 说明 |
|---|---|---|
| `gen_target` | `ARRAY_OF_MAPS`（2 槽） | 每槽引用一张 target 内层 hash |
| `gen_meta` | `ARRAY_OF_MAPS`（2 槽） | 每槽引用一张 meta 内层 hash |
| `gen_scope` | `ARRAY_OF_MAPS`（2 槽） | 每槽引用一张 scope 内层 hash |
| `gen_rules` | `ARRAY_OF_MAPS`（2 槽） | 每槽引用一张 rules 内层 hash |
| `gg_active` | `ARRAY`（1 项，u32） | 当前活跃代槽位（0/1），**切换唯一入口** |
| `gen_inode` | `ARRAY_OF_MAPS`（2 槽） | 受保护文件的对象白名单（inode+dev → 动作位图），**随代次整体切换**，服务于 `file_permission` |

内层 map 模板用**字节数组视图**（`__u8[4]`/`__u8[8]`/`__u8[16]`/`__u8[56]`/`__u8[208]`/`__u8[260]`）声明，规避 bpftool 对跨内联 BTF 命名结构体引用的限制（`can't determine value size`）。

### 13.2 原子切换（实现已验证）

- 切换 = 一次 `update gg_active` 写 0 或 1。内核每次裁决先读 `gg_active` 取 slot，再用同一 slot 去四张 `gen_*` 取内层表 → **四表必然同代**。
- 实测（`evidence/atomic-install.txt`，13 项 PASS）：初次安装、连续更新到另一槽、切回、旧代完整保留、失败不切换。
- **`install_epoch` 已实现**（v1.2.1）：`gg_active` 的 value 扩展为

```c
struct gg_active_val {
    __u32 slot;             /* 0/1 */
    __u32 reserved;
    __u64 install_epoch;    /* A 管理，每次成功安装递增 */
};
```

  切换时**一次 update 同时写入 slot 与 install_epoch**，不存在「槽位已换、代次未换」的中间态。
  `install_epoch` 由 A 持久化（`.install_state.json`，原子替换），重启不重置、不回绕；与 C 的 `binding_generation` **相互独立**（只改规则时后者不递增）。
  实测见 `evidence/install-epoch-inode-gen.txt`。

### 13.3 资源根的内核表示（B 要求第一件事）

- `gg_scope` 的 value 不再是 `u32`，而是：

```c
struct gg_scope_key { __u32 idx; __u32 reserved; };     /* 序号 0..7 */
struct gg_scope_val {
    __u32 resource_hash;    /* fnv1a32(resource_id) */
    __u32 root_len;
    char  root_path[200];   /* 资源根绝对路径，如 /srv/live/config */
};
```

- 内核用 `resolve_resource()` 遍历最多 8 个资源根做**前缀匹配**（要求下一字符是 `/` 或结束，避免 `config` 误匹配 `configX`），命中后得到 `resource_hash` 再查 rules。
- 因此 **config/telemetry/logs/reports 四个资源根分别生效**，reports 无 allow 规则仍受保护，scope 外系统文件不受影响。

### 13.4 路径 hash 命中后的完整比较（B 要求第二件事）

- `gg_rule_val.relative_path` 存**绝对路径**（安装时校验 ≤239 UTF-8 字节，超长拒绝安装）。
- 内核命中 allow 后：先比较 `path_len == plen`，再**从头逐字节比较**全部字节；完全一致才放行，否则视为 hash 碰撞并在 scope 内拒绝。
- 改为从头比较是为了避免 verifier 拒绝变量偏移的栈索引（实测 `invalid variable-offset read from stack`）；尾部对齐方案因变量索引不可行。

### 13.5 单目标 subject_hash 占位（重要约束）

- 首版单服务单目标：subject 由 cgroup 唯一确定。内核态查询 `gg_rules`/`gg_scope` 时 `subject_hash` 固定为 0。
- **安装时必须同样写 0**，否则规则查不到导致静默全放行。真实 `subject_id` 的 hash 保留在 Bundle 与审计记录中。
- 多 subject 需扩展 ABI 版本（新增 subject_hash 的来源，例如按 cgroup → subject 映射表）。

### 13.6 布局断言（B 复算值，已在代码中固定）

| 结构 | sizeof | 对齐 | 偏移 |
|---|---|---|---|
| `gg_meta` | 56 | 8 | 0/4/8/16/20/24（`reserved0` 显式填充） |
| `gg_rule_key` | 16 | 4 | 0/4/8/12 |
| `gg_rule_val` | 260 | 4 | 0/4/8/12/16/17/18，末尾 2 字节填充 |
| `gg_scope_key` | 8 | 4 | 0/4 |
| `gg_scope_val` | 208 | 4 | 0/4/8 |
| `gg_inode_key` | 16 | 8 | 0/8 |

### 13.7 read / write 双向

- `file_open`：`f_flags & O_ACCMODE` 判定（`O_WRONLY/O_RDWR` → write，`O_RDONLY` → read；**不用 `f_mode`**，该 hook 中未初始化）。
- `file_permission`：`MAY_WRITE|MAY_APPEND` → write，`MAY_READ` → read；用 `gg_inode` 的动作位图（bit0=read, bit1=write）判定。
- `gg_inode` 由安装时**登记所有受保护文件**（含无 allow 规则的）生成；**未登记的文件视为系统文件放行**，避免误拦 `cat`/`ls` 等。

## 14. v1.3：运行模式与常驻后端（2026-12-01）

### 14.1 新增 `gg_mode`

```c
struct { __u32 key; __u32 value; }  // ARRAY(1)
// value: 0=learning, 1=permissive, 2=enforcing
```

- `learning` / `permissive`：命中拒绝条件时只 `bpf_printk` 记 `would-deny`，返回 0（不阻断）。
- `enforcing`：返回 `-EPERM`。
- **默认 learning**，避免安装尚未确认时阻断业务；由上层显式切到 enforcing 并回读核验。
- 判定顺序：先做目标 cgroup / scope / 规则匹配，仅在"本应拒绝"处按 mode 决定返回值，
  因此 learning 模式下审计记录与 enforcing 模式的判定完全一致（可用于 dry-run）。

### 14.2 常驻后端 `guard_daemon`

- 进程常驻，BPF 程序只 attach 一次；后续安装只换 map 内容 —— **真热更新**。
- 协议（stdin 收命令，stdout 回执，均 flush）：

| 命令 | 回执 |
|---|---|
| `INSTALL <bundle_file> <epoch>` | `RECEIPT status=installed ... slot=<s>` 或 `RECEIPT status=failed reason=<r>` |
| `MODE <learning\|permissive\|enforcing>` | `MODE_OK enforced=<0\|1> mode=<name>` 或 `MODE_ERR reason=...` |
| `STATUS` | `STATUS slot=<s> install_epoch=<e> mode=<name>` |
| `STOP` | `BYE` |

- 安装流程：解析 bundle → 建新代到**非活跃槽** → 填 5 个 `gen_*` 槽位 → 一次 update
  `gg_active{slot, install_epoch}` 切换 → 关闭旧代 fd。任一步失败都**不切换**，旧代保持生效。
- 验收：`scripts/accept_guard.py`，21 项全通过（含热更新槽位切换、partial failure 不切换、
  O_TMPFILE / bind mount 边界）。

### 14.3 已知约束

- daemon 目前是上层进程的子进程，上层退出后 daemon 结束、BPF 卸载。生产应交给 systemd 托管。
- `gg_mode` 为全局单值，尚不支持按 subject 分模式。
