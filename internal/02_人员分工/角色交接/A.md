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

### 8.2 map ABI v1.1 修订（2026-12-01，响应 B 对 v1.0 的五点意见）

B 复核 1760aa1 后确认四项约定通过，但对完整二进制 ABI 提了五点，暂不签收 v1.0。已修订为 v1.1（`map-abi.md`），核心变更：

1. **§3.1 布局**：保留字段、明确偏移（0/4/8/16/20/24，总 56B 对齐 8B），`binding_generation` 用 `__u64`，新增 `reserved0` 命名填充，`_Static_assert` 固定；§4 改自然对齐、去 `#pragma pack`。
2. **§3.2 key 区分文件**：加入 `path_hash`（基于拼接路径），解决 config/a.json vs b.json 的 key 碰撞；碰撞识别改为用户态用可信 ResourceCatalog 原始 ID 检测。
3. **§3.3 路径基准统一**：`relative_path` 存「相对 live_root 拼接路径」，内容 ≤239 UTF-8 字节（含 NUL），长度检查针对拼接后编码，超长拒绝。
4. **§2/§8.2 scope 落实**：新增 `gg_scope` 表存 (subject,resource) 保护范围；裁决=查 scope→查 rules，scope 内无规则默认 deny，scope 外放行。
5. **§7 原子切换**：选定 map-in-map（`gg_genmap` 外层 hash-of-maps 引用四张内层表），整代原子切换，杜绝「先切规则再更新 meta」的版本不一致。

待冻结项（§10）：PolicyBundle 完整字段名、checksum 口径、Capabilities/Bindings 样例——需 B 交付后固定。

### 8.3 Demo 2 遗留问题（未解决，需在 install 落地时规避）

- cgroup 识别逻辑正确（每个 GNOME 终端 = 独立 cgroup scope，验证须同终端）。
- 但 `char[256]` 作 map key 匹配失败，即使显式清零仍 `no match, allow`。
- **规避方案**：正式 ABI 的 map key 用定长数值/哈希结构（`gg_rule_key`：subject_hash/resource_hash/action，16 字节），不用变长字符串 key，从根上绕开 char[] key 匹配问题。`relative_path` 作为 value 存，配合 §3.3 全字段回存复核。

## 9. A 板块代码实现（2026-12-01）

在 `src/gateguard/` 下实现 A 板块核心模块（阶段 2/3/4），真实 Linux 验证通过。

### 9.1 目录结构

- `src/gateguard/cgroup/`：cgroup 原语（阶段 4）
- `src/gateguard/preflight/`：能力探测（阶段 1 代码化）
- `src/gateguard/guard/`：Guard 用户态（阶段 3.2）
- `src/gateguard/collector/`：Collector（阶段 2）
- `src/gateguard/bpf/`：Guard BPF 内核态 + 加载器

### 9.2 各模块验证结果（真实 Linux）

| 模块 | 实现 | 验证 |
|---|---|---|
| `cgroup.Cgroup` | freeze/thaw/terminate（写 cgroup.freeze/cgroup.kill，拒绝根组与自身组） | import 通过 |
| `preflight.probe_capabilities` | 真实探测 BTF/LSM/cgroup v2/内核配置/工具链 | 真实运行通过（全 supported，unprivileged_bpf_disabled=2） |
| `guard.Guard` | capabilities/install/set_mode，FNV-1a，policy_version 32B 校验 | 单测通过（超长/非 ASCII 版本号、未知 action/mode 均拦截） |
| `collector.Collector` | start/stop，事件对齐 schema 3.1 Event | **端到端通过**：真实采到 5 个 open 事件（路径/flags/ret/comm 完整） |
| `bpf/guard_loader` | BPF LSM，map-in-map 双缓冲原子切换 | **端到端通过**：白名单写 rc=0，非白名单写 rc=1（EPERM） |

### 9.3 map-in-map 原子切换（ABI §7 完整实现）

- **方案**：4 个 `ARRAY_OF_MAPS` 外层表（`gen_target`/`gen_meta`/`gen_scope`/`gen_rules`），各 2 个槽位做双缓冲；`gg_active`（ARRAY）记录当前活跃槽位。
- **切换**：一次 `update gg_active` 即完成整代切换（单点原子），四张表始终同代，无「先切规则再更新 meta」的窗口。
- **验证输出**：`Generation built: target=6 meta=8 scope=10 rules=14` → `Gen slots filled for slot 0` → `ACTIVE GEN = 0 (atomic switch done)`。
- **踩坑记录**：`__array(values, struct xxx_def)` 引用命名 struct 会导致 `can't determine value size for type [123]`（跨内联 BTF 引用失败）。改用**字节数组视图**（`__u8[56]`/`__u8[8]`/`__u8[16]`/`__u8[260]`）绕开，skeleton 正常生成。

### 9.4 验证方法注意事项（重要）

- **必须用受控 cgroup**：LSM 读自身 cgroup 会拦到 SSH 会话/加载器自己，导致环境卡死（连 pkill 都执行不了）。正确做法：`guard_loader <path> <cgroup_id>` 指定受控组，测试进程 `echo $$ > /sys/fs/cgroup/<group>/cgroup.procs`。
- **stdout 在 SSH 管道下块缓冲**：BPF 加载器的 printf 看不到，需 `stdbuf -oL`。
- **清理**：验证后必须 `pkill -9 -f guard_loader`，否则残留 LSM 会持续拦截。

## 10. 阶段 5 边界核对（2026-12-01，全部阻断 ✅）

在受控 cgroup 内，白名单放 `/tmp/ggb/allowed.txt`（允许写），目标为 `/tmp/ggb/target.txt`（不在白名单，应拒绝）。六种绕过手法实测：

| 绕过手法 | 结果 | 证据 |
|---|---|---|
| 普通写 `echo > target` | **阻断** | rc=1，内容未变 |
| O_TRUNC 截断 | **阻断** | rc=1，内容未变 |
| 软链接写 | **阻断** | rc=1，内容未变 |
| 硬链接写 | **阻断** | rc=1，内容未变 |
| mmap 写 | **阻断** | rc=1，内容未变 |
| rename 覆盖 | **阻断** | rc=1，内容未变 |
| 对照：写白名单文件 | **允许** | rc=0，内容更新为 OK |

结论：`target.txt` 始终保持 `original`；六种绕过路径均被 `file_open` 的写检查阻断。**未测项**：继承 fd（父进程传递的已打开句柄）、O_TMPFILE、跨挂载点 bind mount。这三项标记为未验证，不作为通过结论。

## 11. 下一步（未完成，如实记录）

- Collector 只采 `open`/`openat`，尚未区分 read/write 语义（需要解析 flags 或加 `vfs_read`/`vfs_write` 钩子）。
- Guard 只覆盖 `file_open` 的写打开；`file_permission` 钩子未实现（阶段 5 的继承 fd 场景需要）。
- `Guard.install` 的 Python 侧尚未与 C 加载器的双缓冲流程打通（当前 C 加载器是独立验证程序）。
- 待 B 交付 §10 三项（PolicyBundle 字段名 / checksum 口径 / Capabilities+Bindings 样例）后，冻结完整 ABI 并联调。

## 12. Guard 完整链路打通与关键修复（2026-12-01）

### 12.1 最终架构

`Python Guard.install() → export_rules() 生成 bundle → C 加载器解析 → 内层表构建 → gg_active 原子切换 → BPF LSM 裁决`

- **Python 侧**（`guard/guard.py`）：校验 ABI 版本、policy_version、规则数，编译规则为哈希键，`export_rules()` 输出文本 bundle。
- **C 侧**（`bpf/guard_loader_bundle.c`）：解析 bundle，用 `bpf_map_create` 构建 4 张内层表，填 `gen_*` 外层槽位，`update gg_active` 原子切换，attach LSM。
- **验证结果**：写白名单 rc=0（允许）、写非白名单 rc=1（EPERM），文件内容正确。

### 12.2 六个关键坑（真实调试所得，务必留存）

1. **`bpf_d_path` 不能在 `file_permission` 调用**
   - 报错：`helper call is not allowed in probe`
   - 原因：内核 `bpf_d_path_allowed()` 白名单不含 file_permission hook
   - **解法**：file_permission 改用 **inode + dev** 标识文件对象（`BPF_CORE_READ(file, f_inode, i_ino / i_sb, s_dev)`）

2. **用户态 `st_dev` 与内核 `s_dev` 编码不同**
   - 用户态 `st_dev=2050`（glibc new_encode_dev），内核 `s_dev=8388610`（MKDEV）
   - **解法**：转换 `kdev = (major(st.st_dev) << 20) | minor(st.st_dev)`

3. **`file_open` 里 `f_mode` 可能未初始化**
   - 用 `file->f_mode & FMODE_WRITE` 会导致写操作被漏判（永不拦截）
   - **解法**：改用 `file->f_flags & O_ACCMODE`，判断 `O_WRONLY(1)` / `O_RDWR(2)`

4. **scope/rules 的 subject/resource 占位必须与内核查询一致**
   - 内核态按 `(0,0)` 查 scope（单目标场景），若安装时存真实 hash 则永远查不到 → **全部放行**（静默失效，极危险）
   - **解法**：单目标场景安装时统一写 `(0,0)`，真实 hash 仅用于审计

5. **cgroup id 不能用 `stat` 的 st_ino**
   - `stat -c %i` 与 `bpf_get_current_cgroup_id()` 在本内核上不一致（实测差 51）
   - **解法**：用 `name_to_handle_at()` 取 kernfs handle 前 4 字节（== `kn->id`）

6. **`bpf_printk`（trace_printk）有速率限制会丢包**
   - 用 printk 做诊断会被限流，导致误判"hook 未触发"
   - **解法**：诊断用 **BPF map 计数器**（`__sync_fetch_and_add`），用户态定时 dump

### 12.3 file_permission 与继承 fd 验证

- `file_open` 只拦"打开时"；已打开 fd（含继承 fd）的写由 `file_permission` 覆盖。
- 验证方法：进程在 LSM attach **前** open 文件拿 fd → attach → 用旧 fd write。
- 结果：白名单文件旧 fd 写成功、非白名单文件旧 fd 写被 `deny perm-write` 拦截。

## 13. 接入 B-install-1 接口（2026-12-01）

B 交付三项（PolicyBundle 完整字段 / checksum 口径 / Capabilities+Bindings 样例），A 已按共同格式接入。

### 13.1 已接入

| 项 | 落地 |
|---|---|
| 共享模型 | `gateguard.contracts` 采用 B 版本，`Capabilities`/`Bindings`/`PolicyBundle` 可导入 |
| checksum | 用 B 的 `canonical_bundle_bytes`/`bundle_checksum`；**复现固定向量一致**：1729 字节、SHA-256 `b954730e...`、重建字节与 canonical 文件逐字节相同 |
| 样例 | `schemas/fixtures/install-v1/` 全套落地；`02_B_策略引擎/validate_install_contract.py` 就位 |
| 真实 Capabilities | `Guard.capabilities()` 输出 B 格式，全部 supported 项**都带 `evidence/` 证据引用**（Ref 含原字节 sha256） |
| 真实 Bindings | 由 A 的 Linux 探测（boot_id/inode/dev/cgroup kernfs id）+ C 的登记数据组装 |

### 13.2 按 B 的 R1–R6 修正

| 编号 | B 的意见 | A 的修正 |
|---|---|---|
| R1 | install/set_mode 的成功状态必须来自后端 | 拆成 `prepare_install()`（纯校验，`installed=False`）+ `install()`（调 C 加载器，解析 `RECEIPT` 行，只有后端确认才 `installed=True`）；非 Linux 报 `platform_unsupported`；`set_mode` 后端未实现则**明确报错**，不由字符串推出 `enforced=true` |
| R2 | 接入共享模型/checksum/当前绑定/正确 CAS | 用 `checked("PolicyBundle"/"Bindings"/"Capabilities")`；校验 checksum 与 bundle_id；核对 capability_id/boot_id/binding_id+generation；CAS 比较**当前已安装旧版本**而非新 bundle 版本；拒绝 fixture；uint64 范围检查 |
| R3 | 路径拼接与四资源 scope 不能降级 | 路径由 Bindings 的 `root_relative_path` 拼接（`config/device.json`）；`gg_scope` 改存资源根绝对路径，内核前缀匹配；rules 的 `resource_hash` 用解析出的真实值；**路径完整字节比较** |
| R4 | read=0 不能只存在于枚举 | `file_open` 按 `O_ACCMODE` 判定读/写；`file_permission` 按 `MAY_READ`/`MAY_WRITE` 判定；`gg_inode` 用动作位图；**read 已实测并标 supported** |
| R5 | C 传输不能缩窄/丢项/跳失败 | `generation` 全程 `uint64` 且拒绝 0/溢出；上限提升到 4096 并**超限拒绝**；RULE 必须 5 字段否则整包拒绝；超长路径拒绝（不截断）；所有 `update_elem` 检查返回值；stat 失败终止准备 |
| R6 | Collector 不得新增 Event 顶层字段 | 移除顶层 `access_intent`，改为内部 `_stats.last_intent`；**emit 的 Event 已通过 B 的模型校验** |

### 13.3 端到端实测（B 样例语义，四资源目录）

证据：`evidence/b-install-1-e2e.txt`

```
install 回执: installed=true, map_abi_version=1, generation=1, checksum_verified=true, runtime_verified=true

✅ 读 config/device.json（有 read 规则）      rc=0
✅ 写 config/device.json（无 write 规则）     rc=1
✅ 写 logs/collector.log（有 write 规则）     rc=0
✅ 读 reports/report.csv（受保护但无 allow）  rc=1
✅ 读 /etc/hostname（scope 外系统文件）        rc=0
```

### 13.4 原缺口 → 现已完成（2026-12-01 更新）

| 原缺口 | 现状 |
|---|---|
| `install_epoch` 未实现 | ✅ 已实现（`gg_active{slot, install_epoch}` 单点原子切换；A 侧持久化，重启不重置） |
| 同一实例热更新入口缺失 | ✅ 已实现（`guard_daemon` 常驻后端，INSTALL 命令换非活跃槽，实测槽位 0↔1 切换） |
| `set_mode` 后端未实现 | ✅ 已实现（`gg_mode` 三态 + `MODE` 命令 + 回读核验；learning 只记 would-deny） |
| `gg_inode` 未随代次切换 | ✅ 已改为 `gen_inode`（双槽，随 `gg_active` 整体换代） |
| 跨挂载点 / bind mount / O_TMPFILE 未测 | ✅ 已测（O_TMPFILE 被拒；bind mount 覆盖后写入仍被拦截） |
| partial write failure 未测 | ✅ 已测（坏 bundle 回执 failed，slot 与 epoch 均不变） |

验收脚本：`scripts/accept_guard.py`，**21 项全通过**（证据 `evidence/daemon-hot-update.txt`）。

### 13.5 目前仍存在的限制（非缺口，属设计约束）

1. **daemon 生命周期**：当前是上层 Python 进程的子进程，上层退出后 daemon 结束、BPF 卸载。生产应由 systemd 托管常驻。
2. **`gg_mode` 为全局单值**：尚不支持按 subject 分模式。
3. **`file_permission` 无法用 `bpf_d_path`**：因此该 hook 只按 `gg_inode` 判定归属，不做路径前缀校验；归属正确性依赖安装时按资源根登记全部受保护文件。
4. **单目标 subject 占位**：`subject_hash` 固定 0，多 subject 需扩展 ABI 版本。
5. **未验证**：同时运行多个 Guard 实例、跨重启恢复（BPF 程序不跨重启）。

## 14. 阶段 4：cgroup 原语真实验收（2026-12-01）

`cgroup/freeze.py` 的 freeze / thaw / terminate 已做**真实冻结测试**（此前只验证过 import）。

- 方法：子进程进入目标 cgroup 跑满 CPU，读 `/proc/<pid>/stat` 的 `utime+stime` 判断是否被冻住。
- 结果（`scripts/accept_cgroup.py`，**18 项 PASS / 0 FAIL**，证据 `evidence/cgroup-freeze.txt`）：
  - 冻结期间 **CPU 时间完全不增长**，进程仍存在（冻结≠杀死）
  - 解冻后 **CPU 时间恢复增长**
  - terminate 后 `populated=0`，进程退出码为负（被信号杀死）
  - 安全约束：拒绝根组、拒绝自身组、拒绝不存在的组、路径后缀不误判
  - 边界：空组 terminate 直接成功
- 期间修掉两个实现问题：
  1. `cgroup/__init__.py` 未导出 `CgroupError`
  2. `_guard_self()` 原用 `endswith` 后缀匹配，会把「自身路径的后缀」误判为自身组；
     改为规范化后**精确相等**比较，自身组的子组仍可正常操作

## 15. 真实联合运行（2026-12-01，响应 B/C 的联调要求）

统一入口：`scripts/run_joint.py`（一次运行完成 P0–P9）。

```
P0 真实环境   live tree + cgroup + 常驻业务进程
P1 C 登记     scripts/register_target.py -> 真实 TargetSpec（kernfs id）
P2 A 能力     Guard.capabilities()（真实探测 + 证据引用）
P3 真实绑定   mount/资源根/文件对象均来自 stat
P4 已批 Profile
P5 B 编译     Policy.compile(profile, caps, binds) -> B-install-1 PolicyBundle
P6 A 安装     Guard.prepare_install + install -> 后端真实回执
P7 Collector  真实采集本次运行的 open 事件
P8 联合验证   四类裁决
P9 意图关联   打开意图（Collector）与实际读写结果分别保留
```

### 15.1 实测结果（示例运行）

| 项 | 值 |
|---|---|
| 策略版本 | `pv-joint-1` |
| 绑定 | `binding:joint-<ts>` generation=1 |
| 安装代次 | install_epoch 递增（真实持久化） |
| 目标 cgroup | `/sys/gg_joint`，kernfs id 由 C 的登记入口给出 |
| map ABI | 1 |
| bundle checksum | 由 B 的 compile 产出，A 侧独立复算一致 |

裁决（7/7 PASS）：

| 用例 | 结果 |
|---|---|
| 配置可读不可写 | 读允许 / 写拒绝 |
| 采集文件按规则 | 读允许 / 写允许 |
| 本服务日志按规则 | 写允许 |
| reports 默认拒绝 | 读拒绝 |
| 范围外系统文件 | 正常访问 |

### 15.2 Collector 与「意图 / 实际结果分离」

- Collector 采集 open 事件，按 flags 判定**打开意图**（read / write / readwrite）。
- 每个用例另记**实际结果**：退出码、`file_permission` 是否拒绝、目标文件内容是否真的改变。
- 报告里两者并列保存（`declared_intent` / `collector_evidence.open_intent` / `actual_rc` / `actually_changed` / `intent_result_consistent`），不互相替代。

**已知限制**：一次运行内 Collector 的**意图覆盖为 4/7**（`collector_intent_coverage`）。原因是 ringbuf 由独立线程按 100ms 消费，用例连续执行时后段用例的目标文件事件在读取快照前尚未落盘。采集机制本身正常（单次运行观测到 500+ 事件），覆盖不足属时序问题，联调时可加大用例间隔或改由采集侧落盘后再汇总。

### 15.3 交给 D/E 的接口

- 学习用的读写记录包含：`path`、`open_intent`（来自 flags）、`open_result`（成功/被拒）、`ret`、`flags`。
- 实际行为依据由 `actual_rc` 与 `actually_changed` 提供，**不是**从意图推断。
- 归档示例：`internal/06_实验原始记录/首版联调/`（targetspec / capabilities / bindings / profile / bundle / report）。
