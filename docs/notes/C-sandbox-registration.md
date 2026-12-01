# C 沙箱登记说明

日期 2026-12-01。`scripts/setup_sandbox.sh` 是正式入口；`baseline.json` 是运行期产物，不提交仓库。

## 当前沙箱

```text
/home/ubuntu/gg-sandbox/gg-btrfs.img   6G
/home/ubuntu/gg-sandbox/mnt
live           之前手动创建，subvol id 256（历史值）
snap-baseline  之前手动创建，subvol id 257（历史值）
live-restored  之前手动创建，subvol id 258（历史值）
```

注意：VM 重启后 mount 不自动恢复；当前 `mnt` 可能未挂载。上面的 subvol id 是历史记录，**不是重新核验过的当前登记值**。E 不能把它们当最终值使用。

## sandbox_id 约定

`setup_sandbox.sh` 生成：

```text
sandbox_id = c-sandbox-<sha256(image|size|mtime) 前 12 位>
```

并写入 `baseline.json`。D/E 的 `ScenarioManifest.sandbox_id`、C 的恢复/报告必须引用同一个值；不能再用 `fixture-sandbox-d` 之类各自起的名字。

## 重新生成登记值

```bash
bash scripts/setup_sandbox.sh \
  --source '04_D_正常数据/data/inputs/pwr-n1-train-001/live'
```

脚本会：

- 校验/创建 6G 镜像；
- 挂载到 `~/gg-sandbox/mnt`；
- 创建 `live`；
- 调用 `setup_live_tree.sh` 准备四根；
- 创建只读 `snap-baseline`；
- 写 `~/gg-sandbox/baseline.json`：

```json
{
  "schema_version": "3.1",
  "kind": "c_btrfs_baseline",
  "sandbox_id": "c-sandbox-...",
  "image": ".../gg-btrfs.img",
  "mount": ".../mnt",
  "live": ".../mnt/live",
  "snapshot": ".../mnt/snap-baseline",
  "live_subvol_id": 256,
  "file_manifest_sha256": "...",
  "created_at": "...Z",
  "note": "C sandbox baseline; not a GateGuard Incident/Snapshot contract model."
}
```

`baseline.json` 不提交到 Git；E/F 需要时从 VM 复制或引用它的 hash。

## 当前限制

- 完整执行需要 sudo 密码；我这边只做了脚本语法检查；
- 旧 `snap-baseline` 可能早于 D 的 v2 输入，不能直接当新 baseline；
- 要保证 baseline 与 live 对应，应在新目录/新 image 上跑一次 `setup_sandbox.sh`。
