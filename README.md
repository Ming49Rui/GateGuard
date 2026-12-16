# GateGuard · 守门

GateGuard 是给 Linux 上的电力采集程序使用的文件访问限制与故障恢复工具，按操作系统应用开发赛道的系统工具方向设计。

先用一个例子说明：采集程序需要读设备配置、写采集数据，但不需要修改设备配置。我们先整理这份职责表，再根据实际访问整理规则，由 Linux 执行限制。如果程序在有权写入的数据文件里写坏了内容，则由管理员手动触发停服恢复，并检查恢复后能否继续采集、丢了多少正常记录。

**首版以一个采集服务、一个保护挂载点、精确文件规则、基本读写限制、一个已检查的恢复快照、一次手动恢复，以及命令行、实时控制台和只读历史报告为交付范围。** 目录规则仍可离线研究，真实内核安装只接受精确规则。

正式数据格式为 **schema 3.1**。首版单采集服务的完整流程已经真实联调：**正常读写采集 → F 标准化与质检 → B 精确规则学习 → 正常验证 → 人工审核 → 真实发布 → 独立测试与越权拦截 → 手动停服恢复 → 新进程重新采集 → 取回完整证据**。审核前保持观察模式，候选规则不会自动发布。电力数值为合成输入，文件读写、内核裁决与 Btrfs 恢复真实执行。

## 从哪里开始

| 目的 | 入口 |
|---|---|
| 了解业务和权限 | [项目设计](docs/design/项目介绍书.md) · [权限表](docs/B-permissions.md) · [正式规格](schemas/specs/collector-v2/release.json) |
| 启动演示 | [部署说明](deploy/README.md) · [演示步骤](docs/presentation/GateGuard_PPT素材包/04_完整演示流程与逐步讲稿.md) |
| 看核心代码 | [流程编排](src/gateguard/workflow.py) · [策略引擎](src/gateguard/policy/) · [内核程序](src/gateguard/bpf/) · [恢复](src/gateguard/linuxlab.py) · [控制台](src/gateguard/web/) |
| 验证规则和数据 | [策略工具](scripts/policy/) · [数据工具](scripts/data/) · [正常输入](data/inputs/) · [实验场景](data/manifests/) · [自动化测试](tests/) |
| 找设计资料 | [接口与数据契约](docs/contracts/) · [测试方案](docs/testing/) · [开发记录](docs/development/) · [开源参考](docs/design/开源参考与复用清单.md) |
| 找示例和证据 | [独立示例](examples/) · [早期实测记录](evidence/) · [汇报素材](docs/presentation/GateGuard_PPT素材包/00_先读我.md) |

原 A–F 目录已按功能合并。旧版任务说明和提示词可在 Git 提交 `6a8a1cc` 中查阅。历史交接文档中的路径和命令保留当时的写法，当前操作以本页为准。

## Windows 启动和操作

先开启已配置的 Ubuntu 虚拟机，再在仓库根目录 PowerShell 执行：

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\start.ps1 -Mode live -Duration 600
```

输入虚拟机 SSH/sudo 密码后，打开 **http://127.0.0.1:5001**。保持终端打开。默认 SSH 为 `ming@192.168.161.129`，远端目录 `/home/ming/GateGuard-delivery-01`，可用 `-SSHHost`、`-SSHUser`、`-RemoteRepo` 修改。

页面按实际阶段开放操作：

1. 自动收集独立的正常运行记录，生成训练、验证和保留测试集；经过 F 的共享标准化与 B 的严格数据校验后生成候选规则。
2. 查看具体文件的读写权限、来源条数及正常验证结果，填写审核人，点击 **审核通过**。也可以拒绝；拒绝不会发布。
3. 点击 **发布策略并验证**。B 编译后由 A 真实安装并启用限权，运行控制组/限权组测试。安装回执成功后才显示发布成功。
4. 点击 **损坏数据并恢复**。只在本次新建实验区注入独立损坏，保存证据、停止旧进程、恢复文件、重新登记并安装保护，再验证新采样。
5. 恢复后可点击 **尝试越权修改配置**、**立即采样**。点击 **结束本次实验**，停止业务和保护，下载并校验完整数据、学习、评测和恢复证据。

每次会话保存在新的 `artifacts/live-*`；会话内有 `run/`（原始内核与恢复证据）、`dataset/`（标准学习数据）、`learning/`（候选和学习报告）、`evaluation/`（独立控制/限权测试数据）。`run/workflow/` 记录候选 SHA256、审核、发布回执和全流程验收。审核与发布绑定同一份候选摘要，内容变化需重新审核。

新版控制台使用深蓝色界面与左侧导航，每个板块独立成页：**运行概览、实时演示、权限规则、访问记录、故障恢复、证据校验、历史实验报告**。审核、发布与实验操作在“实时演示”页，恢复页也提供当前会话的恢复入口。切换页面不会启动新实验。

点击 **历史实验报告**，或打开 **http://127.0.0.1:5001/experiments**，可查看本机 `artifacts` 中保存的实验和当前会话。审核人输入框支持选择姓名或输入部分姓名，还可筛选已审核、未审核、已恢复和当前会话。历史详情保持只读，左侧导航在同一份报告内切页；访问记录每页 100 条，支持资源、裁决与文件路径筛选。当前实时页面展示近期记录，结束并下载后可查看完整保存记录。列表每 5 秒刷新。仅在虚拟机上、尚未下载到本机的历史实验不包含在列表中。

真实联调已覆盖 **19/19 项核心检查**，并通过与前端相同的接口验证审核、发布、恢复、人工越权测试、模式切换、场景执行、幂等提交及结束取证。自动验收的审核记录明确标注 `integration_test`，不冒充用户人工签字。用户实际操作默认记录人工审核。

恢复步骤为方便观看加入停顿，显示耗时包含停顿，不能作为性能结论。窗口超过 5 秒没收到更新，会显示保护状态无法确认。等待审核/恢复超过 15 分钟会结束实验；恢复后采样时长由 `-Duration` 指定，最长 1 小时。中途关闭窗口，在取得远端结束证据前不会声称已完成清理。

首次在新电脑运行：安装 Python 3.12+，执行 `py -3.12 -m venv .venv` 和 `.\.venv\Scripts\python.exe -m pip install -e ".[test,remote]"`。更换虚拟机时先用 OpenSSH 核对主机公钥；当前开发机已有已验证的记录。密码只在进程内存中，不写入仓库或分发包。实验控制接口仅监听本机回环地址，检查 Host、Origin 和会话操作令牌，不接受任意 shell 命令、文件路径或在线修改权限表。

旧的自动实验仍可用 `python -m gateguard live ... --automatic-lab`；历史/离线展示分别用 `deploy/start.ps1 -Mode verified` 和 `-Mode offline`。历史模式不会启动新实验，离线页面标明 FIXTURE。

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

## Ubuntu 托管会话命令

网页和 CLI 都使用同一会话控制器，不再分别启动另一套保护。

```bash
# 单独启动完整流程；等待审核命令，直播文件在输出目录/live.json
sudo env PYTHONPATH="$PWD/src" python3 -m gateguard workflow run \
  --out "$HOME/gg-workflow-new" --uid "$(id -u)" --gid "$(id -g)" \
  --approve-lab "$(id -un)" --live-seconds 600
# 在另一个终端查看阶段、候选摘要、事故 ID 和快照 ID
sudo env PYTHONPATH="$PWD/src" python3 -m gateguard workflow status --session "$HOME/gg-workflow-new"
# 其余固定动作通过 workflow command --action approve/publish/recover/stop 提交
# approve 需要 --reviewer 和 --candidate-sha256，publish 需要同一 --candidate-sha256
```

`policy approve --profile ... --dataset ... --sha256 ... --reviewer ... --out <新目录>` 也可离线审核同一格式候选。`mode set --session ... --mode enforcing` 切换当前会话；`scenario run --session ... --manifest ... --out <新目录> --mode enforcing` 提交已登记文件的基本读写场景；`incident recover --execute --session ... --incident ... --point ... --request ...` 提交当前事故/快照的恢复请求，`incident status` 查询真实报告。恢复仅在流程等待恢复时执行一次，错误事故或快照会被拒绝。

## 已验证范围

当前工作流在已批准的职责边界内，从真实正常读写记录生成精确规则并由操作者审核发布；保留的旧 lab 使用固定实验规则。两者都不是对真实电厂或大规模独立样本的效果评测。恢复比较文件内容及 mode/uid/gid，实测恢复后有新样本；字节损失、ACL、xattr 没有测量，报告保持未知。内核支持已登记文件的基本 read/write；不承诺限制 root、所有 mmap/rename/unlink 绕过和长路径。当前实验根路径须短于 200 字节，规则绝对路径不超过 239 字节。

`workflow run` 是完整流程入口；`lab run` 保留固定规则的低层回归入口。`mode set`、`scenario run` 和 `incident recover --execute` 已可通过 `--session <会话目录>` 接入同一运行会话。无会话时保留离线/计划行为，不对未知生产服务执行恢复。多服务、现场设备、root 对抗和未声明支持的文件操作仍不属于首版保证。面板提供 `/healthz`、`/api/run`，托管会话额外提供受保护的 `/api/action`。

本机测试：`$env:PYTHONPATH='src'; .\.venv\Scripts\python.exe -m pytest`。真实验收包是运行证据，不直接冒充满足训练/测试划分规范的 Dataset；离线数据和验收记录分开保存。

分发包入口：`python deploy/package_release.py --out artifacts/GateGuard-delivery.zip`，输出当前源码、已有真实验收证据和逐文件 SHA256 清单；排除虚拟环境、临时目录、磁盘镜像和凭据文件。接收者需要自行安装依赖。

## 重新构建前的离线检查

在仓库根目录的 PowerShell 中使用已安装测试依赖的虚拟环境。以下命令无需连接 Ubuntu。

~~~powershell
$env:PYTHONPATH = 'src'
$python = '.\.venv\Scripts\python.exe'
& $python -m pytest
& $python scripts/policy/validate_specs.py
& $python scripts/policy/validate_install_contract.py
& $python scripts/data/prepare_power.py verify
~~~

[离线样例](data/fixtures/)只用于检验数据结构和规则逻辑。要检查安装、拦截和恢复，请按上文的 Ubuntu 流程执行。本地 `artifacts/` 目录保存历史实验和验收包，不随 Git 分发。`tmp/` 存放临时输出。
