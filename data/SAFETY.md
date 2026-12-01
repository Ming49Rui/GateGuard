# data/SAFETY.md — E 受控异常场景的安全边界

任务编号 **E**。文档版本 3.2（E 补充，2026-12-01）；正式数据 schema 3.1。本文约束 E 全部异常场景（violation / boundary / recovery）的准备与执行。违反任何一条的 run 不得进入交付包。字段与流程以 [08 契约](../GateGuard_Agent提示词/08_接口与数据契约.md)、[12 数据交接](../GateGuard_Agent提示词/12_DEF_数据生成采集与交接规范.md)、[接口与协作规范 分发版 v1.0](../docs/GateGuard_接口与协作规范_分发版_v1.0.md) 为准；场景授权依据见 [给 E 的权限依据交接](../docs/E_权限依据交接.md)（`collector-v2`，业务审批 `approved`，不代表内核能力或实验已验收）。

## 1 允许操作的范围

1. 只在登记的 Ubuntu 虚拟机内执行；只操作 `service_id=collector` 的普通目标与其专用 cgroup。
2. 只使用 C 准备的专用 live Btrfs 沙箱（登记 loop 文件与挂载点）；不触碰 VM 系统盘、Windows 分区或共享文件夹。
3. 场景动作一律通过 C 的统一入口（`scenario run --manifest ... --out ...`）执行；E 只提供 manifest 与动作参数，不另建采集器或特权入口。
4. 每条动作用白名单结构参数（operation、flags、路径、内容种子），不接受任意 shell 命令。
5. 测试全程使用与真实业务一致的普通 collector 身份；禁止用 root 或其他未绑定主体代替目标执行。

## 2 明确禁止

- 不下载、不运行真实恶意样本或漏洞利用代码；模拟越界读写不冒充 CVE 复现，公开漏洞公告只作动机（11 第 3 节）。
- 不直接运行 Linux 上游整套 selftests：R07 三个文件只作构造参考，须先由 A/C 审阅并改造为沙箱内子集，SPDX GPL-2.0 条件保留。
- 不为让场景通过而关闭 AppArmor/SELinux、修改内核启动参数或封禁 Linux 账号。
- 不在保护挂载之外的目录制造损坏；快照、策略与审计记录始终放在目标无法修改的位置。
- 路径别名用例（B-08）首批只测域内 `telemetry/../config/device.json`；原草稿 `telemetry/../../config/device.json` 会越出 live 根，只作 source/参数记录，不在域外制造损坏或冒称覆盖。
- 不原地修改已封包的原始 run；修正用新 run/新包并记录 supersedes 原因。

## 3 特权与升级

- 需要 mount/namespace、cgroup 冻结/终止或快照切换的用例，交 A/C 审阅后由其受控助手执行；E 不得自行 sudo。
- 后端无法表达的动作、目录深度或对象绑定时如实报错保留，不静默放宽，也不等价替换后端。

## 4 结果诚实性

- 每条 violation 先有无 Guard 的 control run 证明前置成立；DAC/其他 LSM 已拒绝的标 `PRECONDITION_FAILED`，不计 GateGuard 成功。
- `expected_permission` 与 `basis_ref` 在执行前冻结于 manifest，事后不得用 Guard 裁决回填。
- `failed` / `unknown` / `unsupported` 原样保留并计数；发现绕过第一时间通知 A/B 并保留证据，不删不改。

## 5 审批与变更

本文由 E 维护，组长（A/B/C 之一）审批后生效；变更记录写入 `docs/handoffs/E.md`。当前为初稿，尚未经组长审批。
