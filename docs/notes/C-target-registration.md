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

`scripts/register_target.py` 只登记已存在的 collector 进程，不创建 cgroup、不启动服务：

```bash
sudo PYTHONPATH=src python3 scripts/register_target.py \
  --pid <collector_pid> \
  --instance-id collector-<run_id> \
  --live-root /home/ubuntu/gg-sandbox/mnt/live \
  --launcher systemd:gateguard-collector.service \
  --out examples/power_gateway/target.real.json
```

它会：

1. 读 `/proc/<pid>/cgroup`；
2. 核对 `--cgroup-path`；
3. 用 `name_to_handle_at()` 取 cgroup id，不用 `stat st_ino`；
4. 用 B 的 `TargetSpec` 校验；
5. 写 `target.real.json`。

如果 `name_to_handle_at` 报权限错误，用 `sudo`；不要用 PID/时间猜 cgroup id。

已在 VM 的会话 cgroup 上试跑通过（`cgroup_id` 可读，写出 `evidence_kind=real`）；这只是登记路径验证，不是 collector 专用 cgroup 的正式结果。

### 原流程

## 当前阻塞

- A 已有 cgroup/freeze 代码和 Guard 链路，但尚未给出 collector 的固定 systemd unit/launcher 约定；
- `register_target.py` 需要 collector 已经运行在目标 cgroup 中，C 不能凭空注册；
- 没有真实 `Guard.capabilities()` 的 3.1 模型；
- 因此 `target.json` 仍保持 fixture，`target.real.json` 必须在真实启动后生成，不能提交伪造值。

## 给 E/D 的用法

- 结构/装配阶段：用 `target.json`，明确标 `fixture`；
- 真实 run 阶段：复制 `target.real.template.json`，由 A/C 填实际值；
- B 的 `TargetSpec` 校验通过不等于真实证据；`evidence_kind` 必须与主机证据一致。
