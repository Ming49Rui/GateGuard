# A 板块任务拆解与执行清单

> 角色 A（系统构建）：真实访问采集、BPF LSM 内核限制、cgroup 进程控制、能力探测。
> 本文是给你自己的执行计划，不是交付文档。正式交接写 `docs/handoffs/A.md`。

## 0. 关键边界（动手前必须记住）

- **只碰 A 的文件**：`src/gateguard/` 下的 `collector/`、`guard/`（排除 `decision.py`）、`bpf/`、`preflight/`、`cgroup/` 及对应测试。
- **不碰**：B 的 `contracts/ policy/ store/ schemas/ guard/decision.py`；C 的 `response/ web/ cli.py __main__.py` 根包装/依赖/部署 `examples/power_gateway/`；D/E/F 的输入/场景/raw。
- **不另写恢复状态机**（那是 C 的）。你只提供 freeze/terminate/重建对象等原语。
- **三件事分开记录**：open 意图、LSM allow、syscall 实际成功，未知写 `unknown`。
- **不伪造**：不拿 PID/时间近似拼 operation_id；不靠版本号推断能力；不支持就报错，不静默降级。

---

## 阶段 1：环境与最小能力验证

> 目标：在 Ubuntu VM 上拿到「真实的最小 BPF LSM 拒绝」证据。

### 1.1 只读环境检查
- [ ] SSH 进 VM，记录发行版、`uname -r`、Python 版本、CPU/内存。
- [ ] 记录工具链版本：clang/LLVM、libbpf、bpftool、btrfs-progs。
- [ ] 检查 BTF：`/sys/kernel/btf/vmlinux` 是否存在。
- [ ] 检查 LSM 配置：`cat /sys/kernel/security/lsm`，确认 bpflsm 可用。
- [ ] 检查 cgroup v2：`mount | grep cgroup2`。
- [ ] 汇总成一张「supported / unsupported / unverified」表。

### 1.2 建 venv 和工具链
- [ ] Ubuntu 上建独立 Python 3.12 venv（不共用 Windows 的 `.venv`）。
- [ ] 安装固定版本的 clang、llvm、libbpf、bpftool、编译依赖。

### 1.3 最小 BPF LSM 拒绝 demo
- [ ] 克隆 libbpf-bootstrap（固定 commit `ac021d8...`，见 07）。
- [ ] 改 `examples/c/lsm.c` / `lsm.bpf.c`：**去掉拒绝 bpf() 的逻辑**，改成只作用于登记的实验主体。
- [ ] 编译、加载、验证能对指定进程的某个文件操作产生真实拒绝。
- [ ] 记录这条「真实拒绝证据」的命令 + 结果，作为阶段 1 出口。

---

## 阶段 2：采集（Collector）

> 目标：只采集登记目标进程的真实文件动作，返回结果，报告丢失/未知/未关联。

### 2.1 与 C 对齐目标
- [ ] 拿到 C 登记的 collector 服务实例信息：`service_id`、`instance_id`、`cgroup_path`、受信启动信息。
- [ ] 确认受控 cgroup 已建好，目标进程已在其中（目标不能自行迁组）。

### 2.2 实现 Collector
- [ ] 参考 BCC `opensnoop.bpf.c`/`opensnoop.c`：线程级 syscall 参数/返回值配对、flags、路径上报。
- [ ] 实现 `Collector.start(target, run, emit)`：只采目标 cgroup 内进程，`emit` 不阻塞内核裁决。
- [ ] 实现 `Collector.stop(handle)`：返回已写事件数、丢失计数、未完成关联、文件清单。
- [ ] 事件字段对齐 schema 3.1 的 `Event`：open/read/write 分开，返回值没观测到写 `unknown`。

### 2.3 验证
- [ ] 启动 collector 服务，确认能采到它的真实文件动作。
- [ ] 确认「打开成功 / 允许 / 真正写入成功」三者分别记录。

---

## 阶段 3：内核限制（Guard / BPF LSM）

> 目标：精确规则先跑通「读配置允许、写配置拒绝」，再接目录规则。

### 3.1 与 B 冻结 ABI
- [ ] 拿到 B 定义的 map ABI：键值布局、上限、字节序、原子更新协议。
- [ ] 确认动作/对象/目录语义（`08` 第 9.2 节）。

### 3.2 实现 Guard
- [ ] 参考 KubeArmor `enforcer.bpf.c`/`enforcer_path.bpf.c`：file_open/file_permission 路径执行与审计。
- [ ] 实现 `Guard.capabilities()`：真实探测，返回 Capabilities。
- [ ] 实现 `Guard.install(bundle, expected_version)`：完整安装后原子切换，校验 binding generation 与 ABI。
- [ ] 实现 `Guard.set_mode(target, mode)`：记录实际状态，失败不静默降级。

### 3.3 精确规则验证
- [ ] 精确规则：读 `config/device.json` 允许。
- [ ] 精确规则：写 `config/device.json` 拒绝（真实 syscall 返回权限错误）。
- [ ] 新 map 完整后切换；binding 过期/失败不半更新。

---

## 阶段 4：进程控制（cgroup 原语）

> 目标：实现 freeze/thaw/terminate，为 C 的恢复流程提供底层能力。

### 4.1 实现 Cgroup
- [ ] 实现 `Cgroup.freeze(target, timeout_s)`：写 cgroup.freeze，等 `frozen=1`；拒绝根组/守护所在组。
- [ ] 实现 `Cgroup.thaw(target)`：解冻。
- [ ] 实现 `Cgroup.terminate(target, timeout_s)`：受控 kill（cgroup.kill 或 SIGKILL），等 `populated=0`，超时返回失败。

### 4.2 验证
- [ ] 冻结后进程确实停止（不是只发 SIGTERM 等它正常退出）。
- [ ] 终止后确认目标及子进程退出、旧 fd/挂载引用释放。

---

## 阶段 5：边界核对（重点，容易被忽略）

> 目标：检查这些动作能否绕过已有的配置写限制，能绕过就修复或缩小声明。

- [ ] 可写 open（O_WRONLY/O_RDWR）不等于 write 成功。
- [ ] O_TRUNC 截断。
- [ ] 旧 fd / 继承 fd（父进程传下来的已打开句柄）。
- [ ] 软链接、硬链接。
- [ ] rename（源/目标双路径）。
- [ ] mmap 写。
- [ ] 每项记录：支持 / 绕过 / 未验证 / 失败原因。**未测不能写成通过。**

---

## 阶段 6：回归与交付

- [ ] 保护安装后与 C 跑正常采集 / 重启。
- [ ] 与 E 比较「无 Guard 前置」和「启用保护」的结果。
- [ ] 恢复后对象可重新登记（配合 C 的重建流程，验证你的原语）。
- [ ] 写 `docs/handoffs/A.md`：文件列表、真实命令/结果、未测/不支持项、给 B/C/DEF 的输入。

---

## 参考代码速查

| 用途 | 参考源 | 关键文件 |
|---|---|---|
| BPF 底座 | R01 libbpf-bootstrap | `examples/c/lsm.c`、`lsm.bpf.c`、`bootstrap.bpf.c` |
| 采集 | R02 BCC | `libbpf-tools/opensnoop.bpf.c`、`opensnoop.c` |
| 执行 | R03 KubeArmor | `BPF/enforcer.bpf.c`、`enforcer_path.bpf.c` |

⚠️ 许可：BPF 文件多为 GPL-2.0，逐文件保留 SPDX，记录来源映射，不换根 Apache-2.0 头。

## 给 B 的输入（尽早交）

- 动作/目录语义、map ABI 键值布局、上限、字节序、原子更新协议。
- 实测的 Capabilities、Bindings、真实拒绝结果。
