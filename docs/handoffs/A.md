# A 交接记录（阶段 1：环境与最小 BPF LSM 验证）

角色：A（系统构建）。文档版本 3.2，数据 schema 3.1。本文记录真实命令、结果、未测项与下一角色输入，供 B/C/DEF 参考。更新日期 2026-12-01。

## 1. 环境实测（真实 Linux）

VM：VirtualBox，Ubuntu 24.04.5 LTS (Noble)，内核 `7.0.0-43-generic`，x86_64。

| 检查项 | 结果 |
|---|---|
| Python | 3.12.3 |
| clang / llvm | 18.1.3（安装后） |
| libbpf | 1.3.0（`libbpf-dev`，头文件 `/usr/include/bpf/bpf.h` 就位） |
| bpftool | 7.7.0 |
| gcc | 13.3.0 |
| BTF | `/sys/kernel/btf/vmlinux` 存在（CO-RE 可用） |
| LSM | `lockdown,capability,landlock,yama,apparmor,bpf,ima,evm`（`bpf` 已启用） |
| cgroup | cgroup2（`/sys/fs/cgroup` 为 cgroup2fs） |
| 内核 BPF 配置 | `CONFIG_BPF_SYSCALL=y`、`CONFIG_BPF_JIT=y`、`CONFIG_BPF_LSM=y`、`CONFIG_DEBUG_INFO_BTF=y` |
| unprivileged_bpf_disabled | 2（需 root 加载 BPF，符合受控助手约定） |

结论：环境直接支持 BPF LSM，无需改内核/启动参数。

## 2. 最小 BPF LSM 拒绝验证（阶段 1 出口证据）

参考 libbpf-bootstrap（commit `ac021d82163db8e29374e31befd6cac013f562f9`）`examples/c/lsm.c` / `lsm.bpf.c` 改造。挂载点从 `lsm/bpf` 改为 `lsm/file_open`，拒绝「以写模式打开 `/tmp/protected.txt`」。

### 2.1 真实命令与结果

```bash
# 编译
make            # 生成 lsm 可执行文件

# 加载（需 root）
sudo ./lsm
# 输出：Successfully started! file_open LSM hook is now enforcing.

# 写操作被拒（另开终端）
echo test > /tmp/protected.txt
# 输出：bash: /tmp/protected.txt: 不允许的操作（EPERM，退出码 1）

# 读操作正常
cat /tmp/protected.txt        # 正常读出原有内容

# 内核证据
sudo cat /sys/kernel/debug/tracing/trace_pipe
# 输出：GateGuard: block write-open on /tmp/protected.txt（touch、bash 均被拦）
```

### 2.2 关键结论

- 报错为 `EPERM`（不允许的操作），非 `EACCES`（权限不够），证明拒绝来自 BPF LSM 而非文件 DAC。
- CO-RE 重定位成功：`struct file.f_mode`(offset 4)、`f_path`(offset 64) 正确 patch。
- 读操作不触发拦截。

## 3. 编译中解决的关键问题（记录备查）

1. `vmlinux.h` submodule 目录非 `x86_64/vmlinux.h` → 改用 `sudo bpftool btf dump file /sys/kernel/btf/vmlinux format c > vmlinux.h` 从当前内核生成。
2. `FMODE_WRITE` 未定义 → vmlinux.h 只含类型不含宏，自行 `#define FMODE_WRITE 0x2`。
3. skeleton 命名 → `bpftool gen skeleton ... name lsm` 生成 `lsm__xxx`（非 `lsm_bpf__xxx`）。
4. libbpf `make install` 权限不足 → `BUILD_STATIC_ONLY=1` 不安装系统头文件。

## 4. 文件清单

- `01_A_系统构建/demo1_minimal_lsm/lsm.bpf.c`（内核态，GPL-2.0）
- `01_A_系统构建/demo1_minimal_lsm/lsm.c`（用户态，LGPL-2.1 OR BSD-2-Clause）
- `01_A_系统构建/demo1_minimal_lsm/Makefile`
- `01_A_系统构建/demo1_minimal_lsm/README.md`
- `01_A_系统构建/A任务拆解.md`

## 5. 未测 / 不支持项（如实记录）

- 固定路径 `/tmp/protected.txt`，尚未支持 map 驱动的策略规则（Demo 2 加入）。
- 尚未按 cgroup 识别目标进程，当前是「任何进程写该文件都拒」（Demo 2 加入 `bpf_get_current_cgroup_id`）。
- `bpf_d_path` 路径可能含挂载点前缀，精确匹配需改进（Demo 2 用资源 ID 方式）。
- 未测边界：O_TRUNC、旧/继承 fd、软硬链接、rename、mmap（阶段 5 计划）。
- 编译有若干无害 warning（const 限定符、未初始化变量），正式代码清理。

## 6. 给下一角色的输入

- **给 B**：本环境 `Capabilities`（BTF 可用、BPF LSM 可用、cgroup2 可用）；`file_open` 钩子签名 `LSM_HOOK(int, 0, file_open, struct file *file)`；helper `bpf_d_path`、`bpf_get_current_cgroup_id` 均可用。建议 B 据此设计 map ABI（键值布局/上限/原子更新）。
- **给 C**：cgroup v2 已启用，可登记 collector 实例及受控 cgroup；`sudo ./lsm` 为当前加载入口，后续需 C 包装为受控助手/CLI。
- **给 DEF**：真实采集入口（Collector）尚未实现，当前仅 demo 级别的 file_open 拦截；fixture 不能作为真实 Linux 功能证据。

## 7. 下一步计划

- ~~Demo 2：按 cgroup 识别目标进程（`bpf_get_current_cgroup_id`）+ 用 BPF map 存受保护路径~~（cgroup 识别已通，char[] map key 匹配失败，见 §8）。
- map ABI 已冻结到 v1.0（见 `01_A_系统构建/map-abi.md`），下一步：按 ABI 写最小 `install` 验证（staging + 原子切换 + generation 核验），与 B 的 `Policy.compile` 联调。
- 阶段 2：实现 Collector（参考 BCC opensnoop），与 C 登记目标。

## 8. map ABI 冻结记录（2026-12-01）

A 发布 `map-abi.md`，B 确认四点后冻结为 **v1.0**：

1. `policy_version` = 32 字节定长 ASCII（≤31 字节补零，超长/非 ASCII/内嵌 NUL 报错，相等性校验）。
2. 动作编码 read=0 / write=1（ABI 层枚举；业务层仍用字符串；未知编码拒绝）。
3. 规则载荷 JSON 增加 `rule_id`；v0.1 只支持 exact/allow，目录规则报 `CAPABILITY_UNSUPPORTED`；完整 Bundle 仍需 scope/checksum 等。
4. binding generation 由 **C 统一分配、B 携带、A 核验**：`uint64` 从 1 起，重新绑定才递增，A 安装时核对 `binding_id+generation` 与可信登记**完全一致**。

<<<<<<< HEAD
### 8.2 map ABI v1.1 修订（2026-12-01，响应 B 对 v1.0 的五点意见）

B 复核 1760aa1 后确认四项约定通过，但对完整二进制 ABI 提了五点，暂不签收 v1.0。已修订为 v1.1（`map-abi.md`），核心变更：

1. **§3.1 布局**：保留字段、明确偏移（0/4/8/16/20/24，总 56B 对齐 8B），`binding_generation` 用 `__u64`，新增 `reserved0` 命名填充，`_Static_assert` 固定；§4 改自然对齐、去 `#pragma pack`。
2. **§3.2 key 区分文件**：加入 `path_hash`（基于拼接路径），解决 config/a.json vs b.json 的 key 碰撞；碰撞识别改为用户态用可信 ResourceCatalog 原始 ID 检测。
3. **§3.3 路径基准统一**：`relative_path` 存「相对 live_root 拼接路径」，内容 ≤239 UTF-8 字节（含 NUL），长度检查针对拼接后编码，超长拒绝。
4. **§2/§8.2 scope 落实**：新增 `gg_scope` 表存 (subject,resource) 保护范围；裁决=查 scope→查 rules，scope 内无规则默认 deny，scope 外放行。
5. **§7 原子切换**：选定 map-in-map（`gg_genmap` 外层 hash-of-maps 引用四张内层表），整代原子切换，杜绝「先切规则再更新 meta」的版本不一致。

待冻结项（§10）：PolicyBundle 完整字段名、checksum 口径、Capabilities/Bindings 样例——需 B 交付后固定。

### 8.3 Demo 2 遗留问题（未解决，需在 install 落地时规避）
=======
### 8.1 Demo 2 遗留问题（未解决，需在 install 落地时规避）
>>>>>>> 1760aa1485592468ce6aa3ed593b1a4bc356763e

- cgroup 识别逻辑正确（每个 GNOME 终端 = 独立 cgroup scope，验证须同终端）。
- 但 `char[256]` 作 map key 匹配失败，即使显式清零仍 `no match, allow`。
- **规避方案**：正式 ABI 的 map key 用定长数值/哈希结构（`gg_rule_key`：subject_hash/resource_hash/action，16 字节），不用变长字符串 key，从根上绕开 char[] key 匹配问题。`relative_path` 作为 value 存，配合 §3.3 全字段回存复核。
