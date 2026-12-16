# Demo 1：最小 BPF LSM 拒绝

## 目的

在登记 Ubuntu VM 上验证「BPF LSM 能产生真实拒绝」，这是 A 板块阶段 1 的出口证据。

## 功能

- 挂载点：`lsm/file_open`（文件打开时触发）
- 行为：任何进程**以写模式**打开 `/tmp/protected.txt` 时，返回 `-EPERM` 拒绝
- 读操作不受影响

## 来源与许可

| 文件 | 来源 | 许可 |
|---|---|---|
| `lsm.bpf.c` | libbpf-bootstrap `examples/c/lsm.bpf.c`（commit `ac021d8...`）改造 | GPL-2.0（内核态，声明 `GPL` license） |
| `lsm.c` | libbpf-bootstrap `examples/c/lsm.c` 改造 | LGPL-2.1 OR BSD-2-Clause |
| `Makefile` | libbpf-bootstrap `examples/c/Makefile` 简化 | 随项目 |

改造点：挂载点从 `lsm/bpf` 改为 `lsm/file_open`，去掉「拒绝 bpf()」逻辑，改为「拒绝写打开受保护文件」。

## 环境前置（已确认）

- Ubuntu 24.04.5 LTS，内核 7.0.0-43-generic
- BTF 存在；`/sys/kernel/security/lsm` 含 `bpf`
- `CONFIG_BPF_LSM=y`
- clang 18.1.3、libbpf 1.3.0、bpftool 7.7.0

## 编译与运行

前提：本目录与 `libbpf-bootstrap` 同一父目录（Makefile 里 `LIBBPF_BOOTSTRAP` 变量可改）。

```bash
# 1. 编译
make

# 2. 加载（需要 root，因为 unprivileged_bpf_disabled=2）
sudo ./lsm

# 3. 另开一个终端验证拒绝
echo test > /tmp/protected.txt   # 预期：Permission denied (EPERM)
cat /tmp/protected.txt           # 预期：读不受影响（若文件存在）

# 4. 查看内核打印（可选）
sudo cat /sys/kernel/debug/tracing/trace_pipe
```

## 验证通过标准

- 无保护时 `echo test > /tmp/protected.txt` 成功
- 加载 LSM 后，同一命令返回 `不允许的操作`（EPERM）
- 读操作不被误伤

## 实际验证结果（2026-12-01，真实 Linux 实测）

| 步骤 | 命令 | 结果 |
|---|---|---|
| 加载 | `sudo ./lsm` | `Successfully started! file_open LSM hook is now enforcing.` |
| 写拒绝 | `echo test > /tmp/protected.txt` | `bash: /tmp/protected.txt: 不允许的操作`（退出码 1） |
| 读正常 | `cat /tmp/protected.txt` | 正常读出 `test2` |
| 内核证据 | `sudo cat /sys/kernel/debug/tracing/trace_pipe` | `GateGuard: block write-open on /tmp/protected.txt`（touch-6242、bash-6228 均被拦） |

关键点：
- 报错为 `EPERM`（不允许的操作），而非 `EACCES`（权限不够），证明拒绝来自 BPF LSM 而非文件 DAC 权限
- CO-RE 重定位成功：`struct file.f_mode`(offset 4)、`f_path`(offset 64) 正确 patch

## 编译中遇到并解决的问题（记录，供后续参考）

1. `vmlinux.h` submodule 目录结构不是 `x86_64/vmlinux.h` → 改用 `bpftool btf dump ... format c` 直接从当前内核生成
2. `FMODE_WRITE` 未定义 → vmlinux.h 只含类型不含宏，需自行 `#define FMODE_WRITE 0x2`
3. skeleton 函数命名 → `bpftool gen skeleton ... name lsm` 生成的是 `lsm__xxx`（非 `lsm_bpf__xxx`），用户态需用 `lsm__xxx`
4. libbpf `make install` 权限不足 → 用 `BUILD_STATIC_ONLY=1` 不安装系统头文件

## 已知限制（首版如实记录）

- 固定路径 `/tmp/protected.txt`，尚未支持 map 驱动的策略规则
- 尚未按 cgroup 识别目标进程（Demo 2 加入）
- `bpf_d_path` 返回的路径可能含挂载点前缀，精确匹配需在 Demo 2 用资源 ID 方式改进
- 编译产生若干无害 warning（const 限定符、未初始化变量），正式代码再清理
