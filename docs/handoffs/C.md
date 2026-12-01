# C handoff

## 环境
- Ubuntu VM，Python 3.12.3，Git 2.43.0，btrfs-progs 6.6.3。
- Flask 3.1.3、Jinja2 3.1.6、pytest 9.2.0 已装入 `~/GateGuard/.venv`。
- SSH：`ssh gateguard-vm`；共享目录 `/media/sf_share`。

## 已完成
- 6G Btrfs loop 镜像、`live` 子卷、只读 `snap-baseline`、`live-restored` 测试子卷。
- cgroup v2 冻结/终止 `sleep` 测试：freeze 前 `populated 1/frozen 0`，freeze 后 `frozen 1`，kill 后 `populated 0`。
- 最小 collector：`src/gateguard/gateway.py`，按 D 的 `device.json` 读 `collector_id`/`devices`/`telemetry.file`/`logs.file`/`sample_interval_s`；一次采样每个 device 一条记录。
- 预建准备入口：`scripts/setup_live_tree.sh`，可从 D 的 live 原型复制 config/telemetry/logs/reports，也可创建空树；collector 不建树。
- J1 样例：
  - `examples/power_gateway/target.json`：B `TargetSpec` 校验通过；
  - `examples/power_gateway/resources.json`：已对齐 `collector-v2` 的 approved basis（`lead-confirmation-20261201`）和四根资源；
  - 负例：缺 `launch_info`、相对 `cgroup_path`、`evidence_kind=synthetic`、`root_relative_path=../config`，均由 B 模型拒绝。
- Fixture ScenarioRunner：`src/gateguard/scenario.py`。
  - 校验 `ScenarioManifest`、`TargetSpec`；
  - 复制 specs 并核对 sha256；
  - 驱动 C 模拟 Gateway 执行 read/write；
  - 写 `manifest.json`、`metadata.json`、`events.jsonl`、`outcomes.jsonl`、`decisions.jsonl`、`initial_files.json`、`final_files.json`、`checksums.sha256`；
  - 所有主机观察标 `evidence_kind=fixture`、`source=C-fixture-driver`，不宣称真实。
- CLI：
  - `preflight`、`gateway sample/health`；
  - `scenario run --manifest --out --target --mode control|fixture`；
  - `dataset validate`（B `Dataset.validate`）；
  - `policy explain/validate/learn`（B API）；
  - `web serve --run --profile --host 127.0.0.1 --port`；
  - `policy install`、`mode set`、`incident recover/status` 明确返回不支持/未实现。
- 只读面板：`src/gateguard/web/`。
  - 只监听回环，只 GET；
  - 展示 target、事件、outcomes、initial/final 文件、checksums、规则、恢复报告；
  - fixture 明显标注；没有审批/安装/模式切换/恢复写路由。
- 部署模板：`deploy/gateguard-{collector,web,guard}.service.in` 与 `deploy/render_units.sh`。
  - collector 是 fixture/dev 单元；guard 是 A 的占位；render 不安装、不 enable。
- 恢复状态机本地骨架：`src/gateguard/response/state.py`。
  - 按 08 的 detected→...→restored/failed/rescue_required 校验迁移；
  - 只是本地脚手架，不是 B 的 Incident/RecoveryReport 正式模型；
  - CLI 的 `incident recover/status` 仍是占位。

## 已验证
- `python -m pytest -q`：C 的测试全部通过（同时收集到 B 的测试）。
- D 的 `pwr-n1-train-001/live`：`scenario run` 生成 9 events / 9 outcomes；`fixture_ok`。
- 用 B 模型校验该 run 的 `manifest`、`metadata`、`initial_files`、`final_files`、`events`、`outcomes`：通过。
- `sha256sum -c checksums.sha256`：全部 OK。
- B 的 demo dataset：`dataset validate` 返回 `passed`；`policy explain` 能输出中文来源说明。
- 只读面板：`GET /` 200，`GET /healthz` 200，`POST /` 405。
- `deploy/render_units.sh` 能渲染三个 unit；guard unit 因 A 的可执行文件不存在，`systemd-analyze verify` 报缺失，符合预期。
- 恢复状态机测试：正常路径 8 步到 restored；跳步被拒绝；failed→rescue_required 可用。
- 分支已合并最新 `main`（`db97ec7`），当前为 `c/collector-fixture-panel`。
- 所有运行均为 fixture；没有真实进程、cgroup、syscall 或内核拦截。

## 未完成 / 不能声称
- `scenario run` 是 C 的 fixture driver，不是 A 的真实 Collector；真实事件、cgroup、errno、clock 仍需 A。
- `mode=enforcing` 明确返回 `CAPABILITY_UNSUPPORTED`，没有 Guard 安装/执行。
- `policy install` 仍返回 `CAPABILITY_UNSUPPORTED`；B compile 未接 ABI。
- `incident recover/status` 仍是占位；`Incident`/`RecoveryReport` 尚未有 B 正式模型。
- Btrfs 恢复只做了快照克隆验证，没有停服/切卷/重绑定/健康检查闭环。
- 只读面板、systemd unit、部署脚本未实现。
- 真实 cgroup 路径/ID、可信 launcher 未与 A 对齐。

## 下一步
1. 和 A 定真实 `cgroup_path`/`cgroup_id`/可信 launcher；把 `target.json` 的 fixture 换成真实登记。
2. 用 A 的真实 Collector 替换 fixture driver，保留同一 run 包形状。
3. 等 B 的 `Incident`/`RecoveryReport`，再做 `Response.isolate/recover/status`。
4. 补只读面板和 systemd unit；面板只读，不提供恢复/安装路由。
