# data/workloads — 正常采集场景的业务配置（D 提案给 C）

本目录由 `04_D_正常数据/scripts/data/prepare_power.py manifests` 生成，每个
`workload-<run_id>.json` 对应 `data/manifests/normal/` 里的一个 ScenarioManifest。
它描述**模拟采集器应该怎样使用文件**，不是已实现的行为，也不是 Linux 实测结果。

`workload` 目前不在 schema 3.1 的模型集合里（08 没有这个记录类型），所以它是一份
**普通配置 JSON**，供 C 实现 `Gateway`/`ScenarioRunner` 时参照；字段变化不受 Schema
约束，但必须与对应 manifest 的 operations 保持一致（`prepare_power.py verify` 会检查
批次总数与场景记录数一致）。

## 四个场景

| workload | run_id | 场景 | 输入 | 采集文件最终条数 |
|---|---|---|---|---|
| `workload-normal-start-001.json` | `normal-start-001` | 启动 + 持续采样 | `pwr-n1-train-001` | 240 |
| `workload-normal-restart-001.json` | `normal-restart-001` | 停止/重启后续采 | `pwr-n1-train-001`（前 24 条） | 24 |
| `workload-normal-input-switch-001.json` | `normal-input-switch-001` | 换输入 | `pwr-n3-short-001` | 24 |
| `workload-normal-holdout-001.json` | `normal-holdout-001` | 独立正常检查 | `pwr-n2-holdout-001` | 96 |

## 业务规则（场景固定，需要 C 实现一致）

1. **只读写预建文件**：`config/device.json` 只读；`telemetry/readings.jsonl` 与
   `logs/collector.log` 只追加（`append_only=true`），不重写整个文件。
2. **不做 create / remove / rename / truncate / mmap_write**：这些动作的能力边界由
   A/B 后续确认；首版场景不承诺覆盖，也不因为它们存在就放宽 `config` 的读权限。
3. **quality 保留并标记**：`missing`/`invalid` 记录仍逐条写入采集文件，保留原
   `quality`；不写 0、不删行；缺测/非法条数写进日志（`quality_policy.detail`）。
4. **批量与顺序**：`telemetry.batches` 给出每批追加条数，按输入文件顺序消费；
   批与批之间写一次日志。
5. **低频必要访问**：配置只在启动与一次低频重载时读取，不做目录扫描、不做周期轮询
   （`low_frequency_access`）。
6. **重启用新实例身份**：重启场景 `instance_id` 与启动场景不同；从已有采集文件读取
   最后业务序号后续写，不复用旧实例身份（`restart`）。

## 与 manifest 的关系

- manifest 的 `operations` 是**业务动作**（read/write），`expected_permission=allow`
  且 `basis_ref` 指向 BusinessSpec 的 `duty-config` / `duty-telemetry` / `duty-logs`；
- 采集器内部产生的 `open` 是机制事实，不单独声明为业务动作，也不作为“已授权”的依据；
- `logs` 的 `batches` 表示日志写入次数，不消费输入记录。

## 还不承诺的

日志轮转、跨日新建文件、报表/维护服务、软链接/rename/mmap 等边界动作，都不在本批
正常场景内；要加入时先改职责表与动作能力，再做独立正常验证（12 §3.2）。
