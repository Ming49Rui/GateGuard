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
- 沙箱入口：`scripts/setup_sandbox.sh`，检查/创建 6G loop、挂载、`live`、只读 `snap-baseline`，写 `baseline.json`（含 `sandbox_id`）；完整执行需要 sudo。
- 真实 TargetSpec 登记：`scripts/register_target.py`，从 `/proc/<pid>/cgroup` 和 `name_to_handle_at()` 取 cgroup id，写 `evidence_kind=real`；不创建 cgroup、不启动服务。
- J1 样例：
  - `examples/power_gateway/target.json`：B `TargetSpec` 校验通过；
  - `examples/power_gateway/resources.json`：已对齐 `collector-v2` 的 approved basis（`lead-confirmation-20261201`）和四根资源；
  - 负例：缺 `launch_info`、相对 `cgroup_path`、`evidence_kind=synthetic`、`root_relative_path=../config`，均由 B 模型拒绝。
- Fixture ScenarioRunner：`src/gateguard/scenario.py`。
  - 校验 `ScenarioManifest`、`TargetSpec`；
  - 复制 specs 并核对 sha256；
  - **复制 specs 引用的 `basis/` 本地载荷**，缺失时 `DATA_INVALID`；
  - **复制 run 自带 `inputs/` 并填 `metadata.input_refs`**；
  - **write 按 manifest 的 `resource_id` + `relative_path` 定位**，不再硬编码 `collector.log`；
  - **initial/final facts 覆盖该 manifest 的全部操作路径**，不只固定四个文件；
  - 支持 `--collector-role D|E`、`--comparison-id`；
  - 写 `manifest.json`、`metadata.json`、`events.jsonl`、`outcomes.jsonl`、`decisions.jsonl`、`initial_files.json`、`final_files.json`、`checksums.sha256`；
  - 所有主机观察标 `evidence_kind=fixture`、`source=C-fixture-driver`，不宣称真实。
- CLI：
  - `preflight`：粗探测 + 调 A 的 `Guard.capabilities()` 输出正式 Capabilities；失败时保留 `capabilities_error`，不伪造 supported；
  - `gateway sample/health`；
  - `scenario run --manifest --out --target --mode control|fixture --collector-role D|E --comparison-id ...`；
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
- 部署脚本：
  - `deploy/install.sh` 默认只渲染，`--install` 需 root；
  - `deploy/rescue.sh` 只打印恢复计划并返回 3，不执行破坏操作；
  - `deploy/demo.sh` 准备临时 live + fixture run，可选启动只读面板。
- 恢复状态机本地骨架：`src/gateguard/response/state.py`。
  - 按 08 的 detected→...→restored/failed/rescue_required 校验迁移；
  - 只是本地脚手架，不是 B 的 Incident/RecoveryReport 正式模型。
- 恢复 job 编排：`src/gateguard/response/service.py`。
  - `Response.recover` 按 `request_id` 幂等，写 `*.json` job；
  - 七步计划全部 `blocked`，错误为 `CAPABILITY_UNSUPPORTED`；
  - CLI `incident recover --state-dir ...` 默认 dry-run，`incident status` 可查；
  - `--execute` 仍返回 3，不执行破坏操作。
- 规格装配：`scripts/assemble_specs.py` + `docs/notes/C-spec-assembly.md`。
  - 从 `collector-v2/spec_refs.json` 校验 sha256，复制 specs/ 和 basis/，写 `assembly.json`。
- 真实 TargetSpec 模板：`examples/power_gateway/target.real.template.json` + `docs/notes/C-target-registration.md`。
- 沙箱登记说明：`docs/notes/C-sandbox-registration.md`；`baseline.json` 由 `setup_sandbox.sh` 生成，不提交。

## 已验证
- `python -m pytest -q`：C 的测试全部通过（同时收集到 B 的测试）。
- D 的 `pwr-n1-train-001/live`：`scenario run` 生成 9 events / 9 outcomes；`fixture_ok`。
- 用 B 模型校验该 run 的 `manifest`、`metadata`、`initial_files`、`final_files`、`events`、`outcomes`：通过。
- `sha256sum -c checksums.sha256`：全部 OK。
- B 的 demo dataset：`dataset validate` 返回 `passed`；`policy explain` 能输出中文来源说明。
- 只读面板：`GET /` 200，`GET /healthz` 200，`POST /` 405。
- `deploy/render_units.sh` 能渲染三个 unit；guard unit 因 A 的可执行文件不存在，`systemd-analyze verify` 报缺失，符合预期。
- `deploy/install.sh` render-only 正常；`deploy/rescue.sh` 只打印计划并返回 3；`deploy/demo.sh --no-serve` 生成 `fixture_ok` run。
- `scripts/assemble_specs.py` 对 `collector-v2` 的 refs 校验通过并生成 `assembly.json`。
- `scripts/register_target.py` 已在 VM 的会话 cgroup 上试跑：能读 `/proc/<pid>/cgroup`，用 `name_to_handle_at()` 得到 `cgroup_id`，并写出 `evidence_kind=real` 的 TargetSpec；这不是 collector 的专用 cgroup，只证明登记路径可用。
- `scenario run --collector-role E --comparison-id comp-1` 实测 metadata 写入 `collector_role=E`、`comparison_id=comp-1`。
- E 的 V-01（经 assemble_specs 装配）实测：run 包包含 `basis/collector-duty.md`；D 的 normal-start run 实测：`inputs/` 被复制，`metadata.input_refs` 含 device.json/readings.jsonl 的 path/sha256。
- E 的 V-05 实测：写 `logs/other.log`，`collector.log` 保持 0 字节；initial/final facts 只含 `logs/other.log`，不再固定写 `collector.log`。
- E 的 V-01 实测：control 模式真的写入 `config/device.json`，outcome=success，facts 含 `config/device.json`。
- `incident recover` 默认 dry-run 生成 `blocked` job；`incident status` 可查；`--execute` 返回 3。
- 恢复状态机测试：正常路径 8 步到 restored；跳步被拒绝；failed→rescue_required 可用。
- 分支已合并最新 `main`（`db97ec7`），当前为 `c/collector-fixture-panel`。
- 所有运行均为 fixture；没有真实进程、cgroup、syscall 或内核拦截。

## J2：预建文件与 collector 动作对照

| 动作 | 执行者 | 位置 | 是否 collector 权限 |
|---|---|---|---|
| 创建 config/device.json | 可信准备程序 | live/config | 否 |
| 创建 telemetry/readings.jsonl | 可信准备程序 | live/telemetry | 否 |
| 创建 logs/collector.log | 可信准备程序 | live/logs | 否 |
| 创建 reports/prebuilt_test.txt | 可信准备程序 | live/reports | 否 |
| 读配置 | collector | live/config/device.json | 是（read） |
| 追加采集记录 | collector | live/telemetry/readings.jsonl | 是（write，pre-created） |
| 追加本服务日志 | collector | live/logs/collector.log | 是（write，pre-created） |
| 访问 reports | collector | live/reports | 否（职责外） |
| create/remove/rename/truncate | collector | 任意 | 首版不承诺 |

`gateway sample` 是 C 的调试入口，会调用准备方法；正式 collector 只调用 `sample_once()`，
不创建 config/目录。

## 未完成 / 不能声称
- `scenario run` 是 C 的 fixture driver，不是 A 的真实 Collector；真实事件、cgroup、errno、clock 仍需 A。
- `--mode enforcing` 仍不直接执行；`policy install` 已接 B `Policy.compile` + A `Guard.prepare_install/install/set_mode`，需要同一轮 approved Profile + real Capabilities/Bindings。
- `GuardAdapter` 见 `src/gateguard/enforcing.py`，使用说明 `docs/notes/C-guard-adapter.md`；不使用 fixture profile/bundle。
- `policy install` 仍返回 `CAPABILITY_UNSUPPORTED`；B compile 未接 ABI。
- `incident recover/status` 现在只做 job 计划/查询，状态为 `blocked`；真实恢复仍等 B 的 `Incident`/`RecoveryReport` 和 A 的 freeze/terminate。
- Btrfs 恢复只做了快照克隆验证，没有停服/切卷/重绑定/健康检查闭环。
- 只读面板、systemd unit、部署脚本已有骨架；真实安装/enable、真实恢复报告尚未完成。
- 真实 cgroup 路径/ID、可信 launcher 未与 A 对齐。

## 下一步
1. 和 A 定真实 `cgroup_path`/`cgroup_id`/可信 launcher；把 `target.json` 的 fixture 换成真实登记。
2. 用 A 的真实 Collector 替换 fixture driver，保留同一 run 包形状。
3. 等 B 的 `Incident`/`RecoveryReport`，再做 `Response.isolate/recover/status`。
4. 补真实安装/enable 和恢复报告；面板只读，不提供恢复/安装路由。
