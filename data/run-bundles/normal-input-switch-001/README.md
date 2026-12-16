# 场景包：scenario-normal-input-switch

给 C 的 `scenario run` 用。目录：`manifest.json` + `specs/` + `basis/` + `inputs/`。

## 运行

```bash
python -m gateguard.cli scenario run \
  --manifest manifest.json \
  --out /path/to/data/raw/normal/normal-input-switch-001 \
  --target target.json \
  --mode control --collector-role D
```

## C 必须先做

1. 从 `target.template.json` 复制出 `target.json`，用**真实登记值**替换：
   `instance_id`、`cgroup_path`、`cgroup_id`、`launch_info.launcher`、`launch_info.live_root`。
   模板里的 `/srv/gateguard/live` 只是占位，不是你的真实挂载点。
2. 在 `live_root` 下预建（或由你的准备程序生成）：
   `config/device.json`（取自 `data/inputs/pwr-n3-short-001/live/config/device.json`）、
   `telemetry/readings.jsonl`（空文件；重启场景预置前 0 条）、
   `logs/collector.log`（空文件）、`reports/prebuilt_test.txt`（职责外占位）。
3. `inputs/` 里只保留 `readings.jsonl`；**不要把 device.json 放进去**——
   C 会把 `inputs/` 下每个文件登记成一条 input_ref，多一个文件就可能让 F/B 的同源分组
   把多个 run 连成一组，划分 train/validation 时冲突。

## 本场景

- 输入：`pwr-n3-short-001`
- 业务动作：7 个（期望全部 allow）
- 采集文件最终条数：24
- family：`family-normal-input-switch`；seed：3003
