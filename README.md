# GateGuard · 守门

GateGuard 是给 Linux 上的电力采集程序使用的文件访问限制与故障恢复工具，按操作系统应用开发赛道的系统工具方向设计。

先用一个例子说明：采集程序需要读设备配置、写采集数据，但不需要修改设备配置。我们先整理这份职责表，再根据实际访问整理规则，由 Linux 执行限制。如果程序在有权写入的数据文件里写坏了内容，则由管理员手动触发停服恢复，并检查恢复后能否继续采集、丢了多少正常记录。

**首版以一个采集服务、一个保护挂载点、精确文件规则、基本读写限制、一个已检查的恢复快照、一次手动恢复，以及 CLI 和只读面板为交付范围。** 目录规则仍可离线研究，真实内核安装只接受精确规则。

正式数据格式为 **schema 3.1**。当前已打通 B 的规则编译、A 的真实内核裁决、C 的独立 Btrfs 实验恢复和只读页面。Ubuntu 虚拟机一次验收 **19/19 项通过**：控制组与限权组对比、安装前已打开文件的读写、普通用户正常采集、独立数据损坏恢复、绑定换代及恢复后继续拦截。电力数值使用合成输入，文件访问、内核裁决和 Btrfs 操作是真实执行。

## 在这台 Windows 机器查看

在仓库根目录的 PowerShell 运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\start.ps1
```

打开 **http://127.0.0.1:5001**。默认读取本次真实验收记录 `artifacts/linux-acceptance`；页面展示采样、允许范围、内核裁决、独立操作结果、恢复与损失。它是历史运行记录，不能据此认为虚拟机当前仍开启保护。按 Ctrl+C 停止页面。

如果只想生成跨平台离线演示：

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\start.ps1 -Mode offline
```

离线页面会明确标注 FIXTURE，不把预计拒绝计为真实阻断。新电脑需要先安装 Python 3.12+，执行 `py -3.12 -m venv .venv` 和 `.\.venv\Scripts\python.exe -m pip install -e ".[test]"`。

## Ubuntu 重新运行真实验收

环境要求：x86_64、Python 3.12+、Linux 6.12+ 的 bpf_path_d_path、cgroup v2、内核启用 BPF LSM、BTF 和可用 bpftool。依赖与编译入口为 `bash deploy/setup-linux.sh`，不自动修改内核启动参数。

```bash
export PYTHONPATH="$PWD/src"
# 普通账号的 UID/GID；sudo 后由监督进程启动并降权业务进程
worker_uid=$(id -u)
worker_gid=$(id -g)
sudo env PYTHONPATH="$PWD/src" .venv/bin/python -m gateguard lab run \
  --out "$HOME/gg-accept-$(date +%Y%m%d-%H%M%S)" \
  --uid "$worker_uid" --gid "$worker_gid" --approve-lab "$(id -un)"
```

`--approve-lab` 明确授权本次独立实验使用固定职责规则和干净基线，不代表批准学习出的生产策略。命令只在**全新目录**创建 512 MiB 实验镜像和独立 cgroup；不会覆盖已有目录。运行时保持保护，结束后停止业务、卸载保护和挂载，保留镜像、损坏副本和 `run/` 证据。

流程是：实际登记 → B 编译 → A 安装 → 控制/限权对照 → 正常采样 → 只读快照 → 独立损坏数据 → 冻结留证 → 确认旧进程退出 → 恢复 → 新绑定和新安装 → 新进程采样 → 恢复后再次验证阻断。可用 `python -m gateguard web serve --run <输出目录>/run --profile <输出目录>/run/profile.json` 查看结果。

实际保护已有实例时，使用 `policy install --profile ... --target ... --bindings ... --capabilities ... --out ... --mode enforcing`；该命令保持前台运行，**退出便卸载保护**。不要把旧安装回执当作当前保护状态。

## 已验证范围

本次验收采用人工明确的实验职责规则，不是对真实电厂数据或大量独立测试集的效果评测。恢复比较文件内容及 mode/uid/gid，实测恢复后有新样本；字节损失、ACL、xattr 没有测量，报告保持未知。内核支持已登记文件的基本 read/write；不承诺限制 root、所有 mmap/rename/unlink 绕过和长路径。当前实验根路径须短于 200 字节，规则绝对路径不超过 239 字节。

`lab run` 是完整的隔离实验入口。原 `scenario run` 保留离线数据驱动，原 `incident recover` 保留计划/幂等查询；它们不对任意现有服务自动执行恢复。生产常驻部署、多服务及通用恢复控制台属于后续扩展。面板仅本机只读，提供 `/healthz` 和 `/api/run`。

本机测试：`$env:PYTHONPATH='src'; .\.venv\Scripts\python.exe -m pytest`。真实验收包是运行证据，不直接冒充满足训练/测试划分规范的 Dataset；D/E/F 的离线数据处理入口保持原有流程。

分发包入口：`python deploy/package_release.py --out artifacts/GateGuard-delivery.zip`，输出当前源码、已有真实验收证据和逐文件 SHA256 清单；排除虚拟环境、临时目录、磁盘镜像和凭据文件。接收者需要自行安装依赖。

## 从这里阅读

- [项目介绍书](GateGuard项目介绍书.md)：用具体例子解释问题、做法、价值与验收。
- [首版范围与后续扩展](docs/首版范围与后续扩展.md)：当前必做项、四个阶段和将来可加的模块。
- [00 协作入口](GateGuard_Agent提示词/00_协作入口与统一约定.md)：角色、文件所有权和交接顺序。
- [08 接口与数据契约](GateGuard_Agent提示词/08_接口与数据契约.md)：schema 3.1、模型、API 和数据包。
- [11 业务与权限依据](GateGuard_Agent提示词/11_业务依据_权限矩阵与研究边界.md)、[12 数据交接](GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md)：权限从哪里来、D/E/F 怎样交数据。
- [B 实施计划](02_B_策略引擎/B实施计划.md)、[组长运行指南](GateGuard_Agent提示词/10_组长_策略学习与验证指南.md)：先整理规则，再解释、编译和实际验证。
- [环境说明](GateGuard_Agent提示词/09_Windows_Ubuntu实验与启动检查.md)、[开源参考](GateGuard_Agent提示词/07_开源参考与复用清单.md)、[F 工具衔接说明](docs/数据契约衔接说明.md)。

## 谁做什么

| 编号 | 入口 | 首版职责 |
|---|---|---|
| A | [01_A_系统构建](01_A_系统构建/README.md) | 真实访问采集、内核限制、目标进程控制 |
| B | [02_B_策略引擎](02_B_策略引擎/README.md) | 岗位权限表、共同数据格式、精确/简单目录规则、解释与编译 |
| C | [03_C_工程集成](03_C_工程集成/README.md) | 单个采集程序、统一命令、一次恢复、只读面板与集成 |
| D | [04_D_正常数据](04_D_正常数据/README.md) | 小批有来源的输入、正常启动/采集/重启场景 |
| E | [05_E_异常数据](05_E_异常数据/README.md) | 配置修改等职责外尝试、绕过边界检查、独立数据损坏实验 |
| F | [06_F_数据整理](06_F_数据整理/README.md) | 数据质检、保留原始记录、分组划分与结果核验 |

A/B/C 为三名参赛成员；D/E/F 是辅助任务编号。B 负责工具和方法，组长负责审核职责、规则和最终结论；组长为 A/B/C 之一。

Windows 做离线整理和规则生成，Ubuntu 做真实访问、内核限制与恢复。先完成小批数据的整条流程，再扩大数据量。不要从电压值判断文件越权，不把被拒绝后未变化的文件当作恢复成功，也不把更少规则直接当作更安全。

系统调用、内核访问检查、进程控制和文件系统恢复是项目主线。已有 Linux 机制是基础；项目特色要用规则来源、执行一致性和恢复证据说明。比赛提交、许可和实际贡献披露按当届要求核对，详见 00。
