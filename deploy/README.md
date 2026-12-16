# 部署与运行

从仓库根目录执行命令。依赖、环境要求、审核步骤和验收范围见 [项目首页](../README.md)。

| 入口 | 用途 |
|---|---|
| `deploy/start.ps1 -Mode live` | Windows 启动交互控制台，通过 SSH 在已配置的 Ubuntu 上运行实验 |
| `deploy/start.ps1 -Mode verified` | 回看本机 `artifacts/linux-acceptance/` 的已有结果 |
| `deploy/start.ps1 -Mode offline` | 创建明确标记为 FIXTURE 的离线演示 |
| `bash deploy/setup-linux.sh` | 在 Ubuntu 准备依赖和编译环境 |
| `bash deploy/demo.sh --out /tmp/gg-demo-new --serve` | 在新目录中生成离线样例并启动面板 |
| `python deploy/package_release.py --out artifacts/GateGuard-delivery.zip` | 从 Git 工作区打包源码和已验证的本地验收材料，目标文件须不存在 |

## 实验服务模板

`render_units.sh` 和 `install.sh` 配套的 systemd 模板用于开发。模板中的 collector 是模拟程序，web 是只读面板，guard 仍需要单独指定可执行程序。请用 `workflow run` 或 Windows 的 live 入口验证交互流程。实际恢复由运行中的实验接收固定操作指令，详见 [托管会话命令](../README.md#ubuntu-托管会话命令)。

如需检查模板内容，可设置环境变量后只渲染到 `deploy/generated/`。

~~~bash
REPO=$HOME/GateGuard LIVE_ROOT=$HOME/gg-sandbox/mnt/live RUN_DIR=/tmp/c-run-001 bash deploy/render_units.sh
~~~
