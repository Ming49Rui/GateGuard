# C TargetSpec 登记说明

日期 2026-12-01。当前 `target.json` 仍是 **fixture**；`target.real.template.json` 只是模板，不是已登记的真实目标。

## fixture 与 real 的区别

| 字段 | fixture | real |
|---|---|---|
| `launch_info.launcher` | `C-fixture-driver` | `systemd:gateguard-collector.service` 或受信 launcher |
| `launch_info.live_root` | 沙箱路径 | 本次实际挂载的 Linux 绝对路径 |
| `launch_info.evidence_kind` | `fixture` | `real` |
| `cgroup_path` | fixture 路径 | 实际创建的 cgroup |
| `cgroup_id` | null | 从真实 cgroup 读取 |
| `pid` | null | 真实进程启动后填 |

不能只把 `fixture` 改成 `real`；必须有真实进程、cgroup 和启动证据。

## 真实登记流程（C 实现，A 核对）

1. 可信 launcher/systemd 启动 collector；
2. 创建/加入目标 cgroup；
3. 从 `/proc/<pid>/cgroup` 或 cgroup fs 读取实际 cgroup 路径；
4. 由 A 的 cgroup/BPF helper 读取 `cgroup_id`（不能按 PID 猜）；
5. 填 `TargetSpec`，`launch_info.launcher` 写实际 unit/launcher；
6. 失败时保留原实例 ID 和错误，不沿用旧 PID；
7. 记录启动来源、实际 UID、cgroup path/id、启动时间。

## 当前阻塞

- A 尚未提供真实 cgroup 原语和 launcher 约定；
- 没有真实 `Guard.capabilities()`；
- 因此 `target.json` 只能保持 fixture，不能对 E 声称 real。

## 给 E/D 的用法

- 结构/装配阶段：用 `target.json`，明确标 `fixture`；
- 真实 run 阶段：复制 `target.real.template.json`，由 A/C 填实际值；
- B 的 `TargetSpec` 校验通过不等于真实证据；`evidence_kind` 必须与主机证据一致。
