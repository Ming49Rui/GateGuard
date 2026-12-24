# GateGuard 代码许可与第三方依赖

## 代码许可

团队有权授权的原创代码默认采用 [MIT](LICENSE)，包括 Web 界面、Python 后端、策略分析、测试和部署脚本。以下文件保留源码首行的许可声明。

| 文件 | 适用许可 |
| --- | --- |
| [guard.bpf.c](src/gateguard/bpf/guard.bpf.c)、[collector.bpf.c](src/gateguard/collector/collector.bpf.c) | [GPL-2.0-only](LICENSES/GPL-2.0.txt) |
| [guard_daemon.c](src/gateguard/bpf/guard_daemon.c)、[guard_loader.c](src/gateguard/bpf/guard_loader.c)、[guard_loader_bundle.c](src/gateguard/bpf/guard_loader_bundle.c)、[atomic_switch_test.c](src/gateguard/bpf/atomic_switch_test.c)、[collector_loader.c](src/gateguard/collector/collector_loader.c) | [LGPL-2.1-only](LICENSES/LGPL-2.1.txt) 或 [BSD-2-Clause](LICENSES/BSD-2-Clause.txt)，任选其一 |

源码中的 `GPL-2.0` 和 `LGPL-2.1` 是上述许可的旧标识。分发时请保留原有声明，分发编译产物时还须遵守对应许可的源码提供等要求。参见 [Linux 内核的 BPF 许可说明](https://docs.kernel.org/bpf/bpf_licensing.html)。

## 第三方依赖

下表列出直接依赖和主要系统工具。第三方组件沿用各自的许可，具体版本以安装包和锁文件为准。

| 用途 | 组件 | 许可 |
| --- | --- | --- |
| 文件访问控制与恢复 | Linux 内核提供 eBPF、BPF LSM、cgroup v2、Btrfs | GPL-2.0-only，具体文件以 Linux 源码标注为准 |
| 加载 eBPF 程序 | [libbpf](https://github.com/libbpf/libbpf/blob/master/LICENSE) | LGPL-2.1-only 或 BSD-2-Clause |
| 编译与运行 | bpftool、Clang/LLVM、GCC、pkg-config、libelf、zlib、btrfs-progs、systemd | 由实验机提供，见各软件包的许可文件 |
| Web 服务 | Flask、Jinja2 | BSD-3-Clause |
| 可选服务组件 | Flask-Sock、Gunicorn | MIT |
| 远程操作、测试与构建 | Paramiko、pytest、setuptools | Paramiko 为 LGPL-2.1，其余为 MIT |
| 界面与状态管理 | Vue、Vue Router、Pinia、Element Plus | MIT |
| 图表与图标 | Apache ECharts、zrender、Lucide Vue Next | 分别为 Apache-2.0、BSD-3-Clause、ISC。Lucide 包含采用 MIT 的 Feather 图标 |
| 前端构建 | Vite、@vitejs/plugin-vue、vue-tsc、TypeScript | TypeScript 为 Apache-2.0，其余为 MIT |

Python 依赖见 [pyproject.toml](pyproject.toml)。前端见 [package.json](frontend/package.json) 和 [package-lock.json](frontend/package-lock.json)。[前端许可与署名附录](LICENSES/frontend-notices.txt)收录锁文件中未标为纯开发用途的依赖及 Vite 核心声明，包括 ECharts 的 NOTICE 和 d3 许可。更新依赖后请同步核对附录。Ubuntu 系统包的版权信息在 `/usr/share/doc/<包名>/copyright`。

采集程序参考了 [BCC 的 opensnoop](https://github.com/iovisor/bcc/blob/master/libbpf-tools/opensnoop.bpf.c) 跟踪文件打开操作的方法。DeepSeek 是可选的在线服务，仓库不分发模型权重或服务密钥。使用时请遵守服务方条款，并阅读[模型安全说明](README.md#模型安全)。

## 数据与素材

[实验数据](docs/06_开源与数据来源/数据与依赖.md)按来源分别说明。校名与校徽、GateGuard 标志、背景图、界面截图、演示视频及外部引用材料由相应权利人保留权利。代码和文档许可不授予单独使用这些素材或商标的权利。

[文档许可](LICENSE-DOCS.md) · [团队实现与技术来源](docs/06_开源与数据来源/项目自主实现与第三方技术说明.md) · [返回首页](README.md)
