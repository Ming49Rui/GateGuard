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

## 演示

```bash
bash deploy/demo.sh --no-serve
```

它会用 C 的 fixture driver 准备一个临时 live、跑一个 normal manifest、生成 run 包。
这是 fixture，不是真实采集/拦截/恢复。

## rescue 计划

```bash
bash deploy/rescue.sh --live-root /path/live --snapshot /path/snap
```

当前只打印恢复计划并返回 3（不支持执行）；真实恢复需要 A 的 freeze/terminate/wait
和 B 的 Incident/RecoveryReport。

## 当前限制

- 没有真实 cgroup/launcher；`target.json` 仍是 fixture。
- 没有真实 guard 可执行文件，guard unit 只是模板。
- 没有真实 recovery；rescue 只做计划。
