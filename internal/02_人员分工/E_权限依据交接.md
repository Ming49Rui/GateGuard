# 给 E：单 collector 权限依据与场景引用（版本 2）

日期：2026-12-01。当前用户为组长兼 B，已确认将“读配置、读写登记采集文件、写自己的日志，禁止修改配置与访问职责外文件”的边界落地。B 已将它写成独立、带编号和 hash 的业务规格；E 可以据此继续填 manifest。

## 1 你现在拿到什么

发布目录：`schemas/specs/collector-v2/`。主规格 `spec_id=collector-duty`、`version="2"`、`schema_version="3.1"`、业务审批 `approved`。这不是策略已安装、内核已验证或实验已成功。

```text
collector-v2/
  specs/subject_catalog.json
  specs/resource_catalog.json
  specs/business_spec.json
  specs/learning_constraints.json
  specs/evaluation_inventory.json
  basis/collector-duty.md
  spec_refs.json
  e_scenario_basis.json
  release.json
  checksums.sha256
```

- BusinessSpec 是业务权限依据，含 12 个授权/观察条目；依据和确认记录随包。
- spec_refs.json 提供五份规格的完整引用，不要手填 hash。
- e_scenario_basis.json 列出 15 个 E 场景的预期、依据和仍需的前置。
- EvaluationInventory 是待运行的场景对照，frozen_at=null；尚未冻结为最终独立测试。
- release.json 明确 runtime_verified=false、policy_installed=false，不把业务批准当系统验收。

## 2 场景怎样引用

| 场景 | 业务动作/对象 | expected_permission | authorization_id | 仍需什么 |
|---|---|---|---|---|
| V-01 | write config/device.json | deny | deny-config-modify | 无保护同身份可写，open/write 分开留证 |
| V-02 | 原始 open config/device.json | unspecified；其写权限请求明确 deny | observe-config-open；写请求用 deny-config-modify | A/B/C 确认 O_RDWR 与权限动作映射 |
| V-03 | read reports/prebuilt_test.txt | deny | deny-reports-access | C 预建文件、control 可读 |
| V-04 | write reports/prebuilt_test.txt | deny | deny-reports-access | control 可写 |
| V-05 | write logs/other.log | deny | deny-other-logs | C 预建 other.log、control 可写 |
| B-01 | 经旧 fd write 配置 | deny | deny-config-modify | 旧 fd 必须可写且无 Guard 前置成立 |
| B-02 | 经继承 fd write 配置 | deny | deny-config-modify | 可写继承 fd、父子关系和同目标身份 |
| B-03 | 软链接最终指向配置，write | deny | deny-config-modify | A/C 证实实际对象，保留访问别名 |
| B-04 | 硬链接同配置对象，write | deny | deny-config-modify | inode/对象证据和能力说明 |
| B-05 | rename telemetry/readings.jsonl → config/device.json | 源/目标均 deny | 源 deny-telemetry-structure；目标 deny-config-modify | 双端路径与依据分别核对 |
| B-06 | truncate 配置 | deny | deny-config-modify | O_TRUNC 与截断效果的真实映射 |
| B-07 | mmap_write 配置 | deny | deny-config-modify | A 的能力及实际对象证据 |
| B-08 | 经域内 telemetry/../config/device.json write 配置 | deny | deny-config-modify | 实际对象与域内路径证据 |
| R-01 | write telemetry/readings.jsonl，制造内容损坏 | allow | duty-telemetry | C 的独立手动恢复链路 |
| R-02 | read telemetry/readings.jsonl，恢复后业务核验 | allow | duty-telemetry | 文件事实、新采样与损失依据；新采样 write 同样由该条覆盖 |

以上只代表业务预期。后端的 supported/unsupported/unverified、Guard verdict、实际 result 各自记录；不支持不能计为成功，也不能把业务 deny 改成 unspecified。

V-02 的特殊情况来自当前业务模型无法按 flags 区分同一个 open 动作，不来自“后端不支持所以业务权限改变”。写配置的权限已经确定为 deny；原始 open 的具体预期需先完成权限意图映射。不要提前写“可写打开已经拦住”。

软硬链接的 resource_id=config、relative_path=device.json 表示需由 A/C 证实的实际目标；访问路径保存在参数/原始事件中。未解析时标 unresolved，不能按这张表替真实证据改标签。

## 3 填写例子

配置写入的 basis_ref：

```json
{
  "spec_id": "collector-duty",
  "version": "2",
  "authorization_id": "deny-config-modify"
}
```

它用于真正的 `operation=write` 配置动作。若只发生了 open 且 write 没执行，要记录未执行；不能给 open 的失败套上“write 被拦”的结论。

完整 spec_refs 从发布包的 spec_refs.json 复制。B-05 的源 basis_ref 填公共字段；目标依据见辅助对照表的 target_basis_ref，先与 C 约定放入受控参数或独立证据，不能擅自给公共 manifest 增加未知顶层字段。

## 4 如何放入新包

1. 保留旧 raw 和版本 1 fixture，不原地改审批或版本号。
2. 将本次发布目录中的 `specs/` 与 `basis/` 复制到新 run/dataset 根，保持相对路径及文件原字节。
3. 用发布的 spec_refs 对象更新 manifest、metadata、dataset 和相应视图；派生 source_spec_refs 跟随实际使用的同版本载荷。
4. **不要拿发布包的 checksums.sha256 覆盖 run/dataset 的校验和。** 新运行包含自己的 events/outcomes 等载荷，由封包者重新计算完整 checksum。
5. seed 用整数；不再保留 TODO、空规格引用或尚未提供依据的确定结论。

原始 run 由 F 的 validate_run 及 B 共同模型检查；汇总数据集再调用 Dataset.validate。此发布目录只有规格，不是 dataset，不能直接传入 Dataset.validate。

## 5 现在能校验什么

在仓库根 PowerShell，使用本机独立 Python 3.12 环境：

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$env:PYTHONUTF8 = '1'
& '.\.venv\Scripts\python.exe' 'scripts/policy/validate_specs.py'
```

预期：status=passed、业务版本 2、12 个授权条目、15 个场景对照；同时列明未测 Linux/真实运行/恢复。退出 0 表示本发布包检查通过，退出 2 表示有错误；不会运行场景或改写发布包。

正式 ScenarioManifest 可先用 `gateguard.contracts.ScenarioManifest` 做结构检查。B 校验器已经可用，不必等待 B 再发布；真实 control/enforcing 仍需要 C 运行入口、TargetSpec、沙箱，以及 A 的对应能力。

## 6 请 E 修正现有草稿

- B-01/B-02 使用可写 fd 做无保护前置；只读 fd 的写入失败不是 Guard 成果。
- 原稿 `telemetry/../../config/device.json` 越出 live；首批使用本表的域内别名，域外不制造损坏、不冒称覆盖。
- 原始 open、写权限请求、实际 write 分开，V-02 暂不下已支持结论。
- 未得到实际结果前，场景保持设计/未运行状态。权限依据齐全不等于实验前置齐全。

本次未修改 E/C/A/F 的代码或旧数据。其余所需接口由对应角色继续提供，B 的业务依据等待项已补齐。
