# C: GuardAdapter / `policy install`

## 1. 输入

必须是同一轮真实登记产生的三份 B-install-1 记录：

```text
profile.json       approved、fixture_only=false、rule 全部 approved
capabilities.json  evidence_kind=real
bindings.json      evidence_kind=real，target/cgroup/mount/inode 为本次值
```

以及一个真实 `TargetSpec`。`bindings.json` 里的 target 必须和 TargetSpec 是同一服务/实例/cgroup。

## 2. 编译

```bash
PYTHONPATH=src python -m gateguard.cli policy install \
  --profile  evidence/joint-run/profile.json \
  --target   evidence/joint-run/targetspec.json \
  --capabilities evidence/joint-run/capabilities.json \
  --bindings evidence/joint-run/bindings.json \
  --out runs/policy-install \
  --dry-run
```

`--dry-run` 只调 B 的 `Policy.compile`，写：

```text
profile.json
capabilities.json
bindings.json
bundle.json
```

不安装内核。

## 3. 安装

去掉 `--dry-run`：

```bash
sudo PYTHONPATH=src python -m gateguard.cli policy install \
  --profile  evidence/joint-run/profile.json \
  --target   evidence/joint-run/targetspec.json \
  --capabilities evidence/joint-run/capabilities.json \
  --bindings evidence/joint-run/bindings.json \
  --out runs/policy-install \
  --mode enforcing
```

实际安装成功以 A 后端 `RECEIPT` 为准；`GuardAdapter` 不会因为 `prepare_install` 成功就宣称 installed。

## 4. 限制

- `evidence/joint-run/` 是 A 的联合测试归档；`profile.approval.reviewer=joint-run`，不是组长正式业务审批。正式 E3/E4 前要确认审批。
- `bindings.json` 是 run-specific：cgroup id、pid、inode、boot_id 重跑会变，不能复制到下一轮。
- 没有 A 的 loader/daemon/root 时，`prepare_install` 可以通过，`install` 必须失败；这是正确行为。
- 本模块不接受 fixture profile/capabilities/bindings，也不生成合成 bundle。
