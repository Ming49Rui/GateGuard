# C 方案与待确认问题

## 范围
首版只做一个 collector、一个 live Btrfs 挂载、一次 baseline 快照、一次手动恢复、
CLI 和只读面板；不做 reporter/maintainer、多快照、复杂轮转。

## 计划
1. 模拟网关骨架 + health。
2. ScenarioRunner + run 包。
3. Incident 状态机 + Response.isolate/recover/status。
4. CLI 门面 + 只读面板。
5. systemd/install/rescue/demo。
6. 与 A/B 联调正常、越权、恢复三组场景。

## 待和 A/B 确认
- TargetSpec 的 cgroup_path/cgroup_id 谁填、谁创建。
- A 的 freeze/thaw/kill 接口和 guard install/status 调用方式。
- B 的 Profile/Policy JSON、Store API、Incident/RecoveryReport 字段。
- D/E/F 的 ScenarioManifest、输入 CSV/JSONL、expected_outcomes。
