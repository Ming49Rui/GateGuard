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

- Demo 2：按 cgroup 识别目标进程（`bpf_get_current_cgroup_id`）+ 用 BPF map 存受保护路径（为接 B 的 PolicyBundle 打基础）。
- 阶段 2：实现 Collector（参考 BCC opensnoop），与 C 登记目标、与 B 冻结 ABI。
