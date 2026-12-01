# 事故与恢复编排（C）

目标：实现 `Response.isolate/recover/status` 和 `Incident` 状态机。
首版只做一次 baseline 快照 + 手动损坏触发 + 停服切卷 + 重建保护 + 健康检查。

当前状态：只完成环境/沙箱验证，状态机尚未实现；CLI 的 `incident recover/status`
会明确返回 `NOT_IMPLEMENTED`，不伪造成功。
