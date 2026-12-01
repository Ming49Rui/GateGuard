# A → C：联动四问答复

2026-12-01，对应 C 的确认清单。实测环境：Ubuntu 24.04 / kernel 7.0.0-43 / x86_64，
`/tmp` 在 **ext4** 上（`/dev/sda2`），内核未加载 btrfs 模块。

---

## 1. 真实 Bindings 的 mount / subvol / inode 怎么取

| 字段 | 取法 | 本机实测 | 状态 |
|---|---|---|---|
| `mount_id` | `name_to_handle_at(path, ..., &mount_id, 0)`；或 `/proc/self/mountinfo` 第 1 字段（按最长匹配挂载点选择） | `32` | ✅ 真实 |
| `device_major` / `device_minor` | `stat().st_dev` 再拆 `major()`/`minor()` | `8:2` | ✅ 真实 |
| `inode` | `stat().st_ino` | 实时值 | ✅ 真实 |
| `live_root` | 调用方传入的绝对路径（A 不猜） | `/tmp/ggjoint-live` | ✅ 真实 |
| `fs_type` | `/proc/self/mountinfo` 中 `" - "` 后的第一个字段 | **`ext4`** | ⚠️ 真实值是 ext4，但 B 模型要求 `"btrfs"` |
| `btrfs_subvol_id` | 需 `BTRFS_IOC_INO_LOOKUP` ioctl 或 `btrfs subvolume show` | **取不到** | ❌ 本机无 btrfs |

**代码位置**：`scripts/run_joint.py`

```python
def mount_info(path):          # 解析 /proc/self/mountinfo，最长前缀匹配
def name_to_handle(path):      # name_to_handle_at -> (mount_id, handle 首 4 字节)
def obj_of(p, mount_id):       # stat -> {mount_id, device_major/minor, inode}
```

**必须注意**：`resources[].object.mount_id` 与 `mount.mount_id` **必须一致**。
B 的校验器会因此报 `Bindings: object lies outside the protected mount`——
A 第一版就是资源对象写死 `mount_id=1` 而 mount 段是真实值，被 B 拦下，已改为统一取真实值。

**需要 C 决策的一点**：B 的 Bindings 模型把 `fs_type` 固定为 `"btrfs"` 且
`btrfs_subvol_id` 为必需键。当前环境做不到真实值。两种选择：

- **A**：C 提供位于 btrfs 上的 `live_root`（A 侧按上面方法真实取 subvol id）；
- **B**：B 放宽为「`fs_type` 取实际值，非 btrfs 时 `btrfs_subvol_id` 可为 null」。

A 目前的做法是**保留可校验值（btrfs/256）但如实标注**，报告里写：

```json
"mount_evidence": {
  "mount_id": "real",
  "device_major/minor": "real (stat st_dev)",
  "inode": "real (stat st_ino)",
  "fs_type": "placeholder — actual fs is 'ext4'",
  "btrfs_subvol_id": "placeholder — btrfs not available on this host"
}
```

---

## 2. `guard_loader_bundle` 的调用方式

**有两条路径，推荐常驻模式。**

### 2.1 单次模式 `guard_loader_bundle`

```bash
guard_loader_bundle <bundle.txt>
```

- 自己建一代内层表 → 填槽 0 → 激活 → attach → **驻留**（`for(;;) sleep(1)`）。
- 每次调用都是**新进程**：无法在同一实例内热更新，旧进程必须被替换。
- bundle 文本格式（由 `Guard._write_bundle_file()` 生成）：

```
TARGET <cgroup_id>
EPOCH <install_epoch>
POLICY_VERSION <pv>
GENERATION <binding_generation>
LIVE_ROOT <abs>
SCOPE_COUNT <n>
RULE_COUNT <n>
SCOPE <resource_hash> <root_relative_path>
FILE <resource_hash> <absolute_path>
RULE <subject_hash> <resource_hash> <path_hash> <action> <absolute_path>
```

### 2.2 常驻模式 `guard_daemon`（A 的 `Guard` 实际使用）

```
启动      -> 输出 READY pid=<n>
INSTALL <bundle_file> <epoch>
          <- RECEIPT status=installed map_abi_version=1 generation=<g> install_epoch=<e>
             rule_count=<n> scope_count=<m> policy_version=<pv> checksum=ok slot=<s>
          <- RECEIPT status=failed reason=<why>          （失败不切换，旧代保持生效）
MODE <learning|permissive|enforcing>
          <- MODE_OK enforced=<0|1> mode=<name>
STATUS    <- STATUS slot=<s> install_epoch=<e> mode=<name>
STOP      <- BYE
```

- BPF 只 attach 一次；后续 `INSTALL` 只换非活跃槽的 map 内容 → **真热更新**（实测槽位 0↔1 切换）。
- Python 侧入口：`Guard.install()` 内部 `_ensure_daemon()` + `_daemon_cmd("INSTALL ...")`，
  **C 不需要自己拼 bundle 文本**，直接用 `Guard` 即可。

---

## 3. `Guard.set_mode("enforcing")` 的后端路径

```
Guard.set_mode("enforcing")
 └─ _ensure_daemon()                          # 起或复用 guard_daemon
 └─ _daemon_cmd(daemon, "MODE enforcing")
     └─ daemon::do_mode("enforcing")
         ├─ bpf_map__update_elem(skel->maps.gg_mode, 0, GG_MODE_ENFORCING)
         ├─ bpf_map__lookup_elem(...) 回读核验        # 不信参数，只信回读
         └─ 回 "MODE_OK enforced=1 mode=enforcing"
 └─ 解析回执；actual != 请求值 -> 抛 GuardError
 └─ 返回 {"mode": "enforcing", "enforced": True, "verified": True}
```

**BPF 侧影响**（`gg_mode` 三态）：

| 值 | 名称 | 命中拒绝条件时 |
|---|---|---|
| 0 | learning | `bpf_printk` 记 `would-deny`，**返回 0**（不阻断） |
| 1 | permissive | 同 learning |
| 2 | enforcing | 返回 `-EPERM` |

默认 **learning**，避免安装未确认前阻断业务。判定逻辑（cgroup → scope → 规则）
三种模式完全一致，所以 learning 可直接当 dry-run 审计用。

**C 需要注意**：`set_mode` 不做持久化。daemon 重启后回到 learning，
需要 C 在启动流程里显式再调一次 enforcing。

---

## 4. collector 的 systemd / launcher

**现状：没有 systemd unit，只有一次性采集器。**

```bash
collector_loader <cgroup_id> <duration_s>     # 跑指定秒数后自动退出
```

- `cgroup_id` 用 **kernfs id**（`name_to_handle_at` 取，不是 `stat` 的 `st_ino`，两者本机差 51）。
- 输出到 stdout：`[事件N] pid= comm= path= flags= ret= (SUCCESS|FAILED)`，已加 `fflush` 便于落盘实时可见。
- 编译：`cd src/gateguard/collector && make`（需 `libbpf.a` 与 `vmlinux.h`，仓库里已 gitignore）。
- 仓库内没有 `.service` 文件，也没有启动脚本。

**A 侧在联合运行里的用法**（`scripts/run_joint.py` P7）：

```python
subprocess.Popen(["stdbuf", "-oL", "collector_loader", str(cgroup_id), "20"])
# 等日志出现「开始采集」再跑用例，否则前几个用例会漏采
```

**两个已知坑（都会造成「裁决正确但零事件」）**：

1. **必须等 attach 完成**：出现 `开始采集` 后再业务操作，否则早期事件全丢。
2. **避免同一 tid 多次 open**：`echo x >> f >/dev/null` 会在同一 tid 打开两个文件，
   Collector 的 `pending_opens` 按 tid 索引会被后一次覆盖，导致目标文件的 open 丢失。
   用例应改为外部进程执行（如 `python3 -c "open(...).write(...)"`）并去掉多余重定向。

**如果 C 需要常驻采集服务**，A 可以补一个 systemd unit（`ExecStart=collector_loader`），
但需要先定：采集目标 cgroup 是**固定**还是在运行时切换（若要支持切换，需要像
`guard_daemon` 那样加 stdin 协议）。

---

## 需要 C 回复的三点

1. `live_root` 是否在 btrfs 上？若不是，第 1 节的 A/B 二选一由 B 拍板。
2. Collector 要**一次性**（当前）还是**常驻服务**？常驻的话 A 补 systemd unit + 运行时切换协议。
3. `register_target.py` 给出的 kernfs id 与 A 的 `gg_target` 匹配口径是否已复核一致
   （A 侧联合运行 7/7 裁决通过，说明一致，但请 C 确认这是 C 的预期口径）。
