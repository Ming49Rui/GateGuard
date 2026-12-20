# Ubuntu 登录版部署与使用

在独立的 Ubuntu x86_64 实验机上使用可信源码。需要 Python 3.12 以上、systemd、支持 bpf_path_d_path 的内核、BPF LSM、BTF、bpffs、cgroup v2 与 cgroup.kill、libbpf.so.1、Btrfs 和可用的 bpftool。先确认虚拟机有可用私网地址。以下命令从项目源码根目录运行。

## 首次部署

**默认安装会创建两个密码公开的教学账号，并在安装结束时显示登录信息。** 以下步骤仅适用于隔离的教学实验机。如需自设密码，请先看[非演示部署说明](#账号与迁移)。如需 ETT 或 Kelmarsh，在安装前按[导入说明](../../data/public/energy-replay.md)准备数据。首次体验可先使用仓库内的居民用电样本。

```bash
bash deploy/setup-linux.sh
# 源码检出时用 Node.js 22.12+ 和 npm 构建。交付包已经附带构建结果，可跳过下一行。
(cd frontend && npm ci && npm run build)
read -rp 'Ubuntu 私网 IP ' ip
sudo bash deploy/platform/install.sh --install --ip "$ip" --start
systemctl is-active gateguard-platform-runner gateguard-platform-web
```

安装器只用于全新环境，遇到现有服务、系统账号或数据目录会退出。需要网络安装依赖，Python 平台安装阶段也可用 `--wheelhouse` 指向另备的可信 Linux 依赖目录。核验安装时输出的证书指纹后访问 `https://虚拟机私网IP:5443/`。

## 账号与迁移

- **教学演示**　安装器默认创建 [README 中的两个演示账号](../../README.md#教学演示账号)，均已启用并有 `collector` 权限。`--start` 只控制是否立即启动服务，不影响账号创建。旧命令中的 `--demo-accounts` 仍然可用。
- **换一台实验机**　在新机器上按首次部署步骤安装即可使用相同的初始账号和密码。无需复制旧数据库。原机修改过的密码、实验记录和设置留在原机。
- **已有账号**　继续使用原密码。安装器和教学账号初始化命令均不会重置已有账号。旧版若只有管理员，请在「用户管理」中创建 `rooter` 并授权 `collector`。
- **旧安装尚无任何账号**　确认已更新到支持 `init-classroom` 的版本后，可在隔离实验机执行以下命令一次。只要平台已有任意用户，命令就会退出。

```bash
sudo -u gateguard-web env PYTHONPATH=/opt/gateguard-platform/src PYTHONSAFEPATH=1 /opt/gateguard-platform/venv/bin/python -m gateguard.platform init-classroom --state /var/lib/gateguard-web
```

**非演示部署**　用下面的命令替换首次部署中的安装和启动步骤，跳过公开账号，设置独立的管理员密码。登录后再创建运维员并授权 `collector`。

```bash
sudo bash deploy/platform/install.sh --install --ip "$ip" --no-demo-accounts
sudo -u gateguard-web env PYTHONPATH=/opt/gateguard-platform/src PYTHONSAFEPATH=1 /opt/gateguard-platform/venv/bin/python -m gateguard.platform init-admin --state /var/lib/gateguard-web --username superrooter
sudo systemctl start gateguard-platform-runner gateguard-platform-web
```

## 已部署环境

```bash
sudo systemctl start gateguard-platform-runner gateguard-platform-web
systemctl is-active gateguard-platform-runner gateguard-platform-web
```

两行均为 active 后登录。两个账号分别使用普通和无痕窗口。

1. 运维员在「实验控制台」选择数据集和任务，开始试跑。需要时手动调用 DeepSeek，核对权限并提交。外部调用可能产生费用。
2. 管理员从「策略审批」选择申请，独立审核后单独发布。申请人不能自审。
3. 在「实验记录」查看处理和拦截结果。有 V2 建议的实验结束后可在「AI 效果评估」查看对比。
4. 文件恢复和进程故障属于不同专项，见[完整演示步骤](完整启动与演示流程.md)。

服务启动异常时查看 `sudo journalctl -u gateguard-platform-runner -u gateguard-platform-web -n 80`。不要将日志、密码或密钥放入交付包。
