# 部署（C）

目标：systemd unit 模板 + 准备/渲染入口。
首版三个角色：collector（普通用户）、guard（A 提供）、web（普通用户）。

## 文件

```text
deploy/gateguard-collector.service.in
deploy/gateguard-web.service.in
deploy/gateguard-guard.service.in
deploy/render_units.sh
deploy/install.sh
deploy/rescue.sh
deploy/demo.sh
```

- collector 当前是 C 的**模拟 collector**，只用于 fixture/dev；A 的真实 collector 到位后替换。
- guard 只放占位，`GUARD_EXEC` 必须由 A 提供；不要 enable 未验证的 guard。
- web 只监听 `127.0.0.1`，只读，不提供审批/安装/模式切换/恢复写路由。

## 渲染（不安装）

```bash
REPO=$HOME/GateGuard \
LIVE_ROOT=$HOME/gg-sandbox/mnt/live \
RUN_DIR=/tmp/c-run-001 \
bash deploy/render_units.sh
```

输出在 `deploy/generated/`。脚本会尝试 `systemd-analyze verify`，但不复制到 `/etc/systemd/system/`，
也不 enable。

## 安装（需 root + 审批）

```bash
sudo LIVE_ROOT=... RUN_DIR=... bash deploy/install.sh --install
```

默认只渲染；`--install` 才复制 unit，`--enable` 才 enable collector/web。
guard 不会被 enable；它是 A 的占位。

## 当前演示入口

Windows 运行 `powershell -ExecutionPolicy Bypass -File deploy/start.ps1` 打开真实采集、规则审核、发布和恢复的完整流程面板；`-Mode verified` 查看固定历史结果，`-Mode offline` 生成明确标记为 FIXTURE 的新离线演示。

Linux 离线演示：`bash deploy/demo.sh --out /tmp/gg-demo-new --serve`，输出目录必须不存在。

真实限权及恢复：先 `bash deploy/setup-linux.sh` 编译，按根目录 README 的 `python -m gateguard lab run` 命令运行。该入口在新的 Btrfs 镜像和独立 cgroup 内完成真实实验；结束后卸载保护，保留证据和损坏副本。

## 模板和旧命令的边界

这些 systemd 模板仍供后续生产常驻部署参考，不是当前已验收的一键常驻方案。不要把 collector/web 启动成功当作保护生效。需要保持保护时使用前台 `policy install` 或托管 `workflow run`，退出后卸载。

`deploy/rescue.sh` 和 `incident recover` 仍仅生成任意已有路径的恢复计划。真实恢复由托管会话控制器执行；`incident recover --execute --session ...` 已接入同一控制器，不对未知业务自动恢复。
