# C 规格装配入口

日期 2026-12-01。目的：让 D/E/F 能明确知道 C 如何把 `collector-v2` 的规格装进一次 run。

## 来源

正式发布包在：

```text
schemas/specs/collector-v2/
  spec_refs.json
  specs/
    business_spec.json
    resource_catalog.json
    subject_catalog.json
    learning_constraints.json
    evaluation_inventory.json
  basis/
    collector-duty.md
  checksums.sha256
  release.json
```

`release.json` 的 `approval.status` 是 `approved`；这是**业务职责审批**，不是内核能力或恢复结果。

## 装配命令

```bash
python scripts/assemble_specs.py \
  --release schemas/specs/collector-v2 \
  --out /tmp/c-run-001
```

脚本会：

1. 读 `spec_refs.json`；
2. 对每个 ref 计算并核对 `sha256`；
3. 复制 `specs/` 到目标根，保持 `specs/...` 相对路径；
4. 复制 `basis/`；
5. 写 `assembly.json`（release 路径、每个 ref 的 version/sha256、时间）。

只检查不复制：

```bash
python scripts/assemble_specs.py \
  --release schemas/specs/collector-v2 \
  --out /tmp/check-only \
  --check-only
```

## 和 ScenarioManifest 的关系

`ScenarioManifest.spec_refs` 仍然指向 `specs/..`；C 的 `ScenarioRunner` 会：

- 从 manifest 所在目录解析 `spec_refs[].path`；
- 校验 sha256；
- 复制到 run 的 `specs/`。

所以有两种等价装配方式：

1. 先运行 `assemble_specs.py`，再把 manifest 的 `spec_refs` 指向装配后的 `specs/`；
2. 直接把 manifest 放在 collector-v2 的 `spec_refs.json` 旁边，让 ScenarioRunner 按 manifest 的相对路径复制。

**不要**把 `root_relative_path` 写成 `.` 或绝对路径；不要用 release 的 `checksums.sha256` 覆盖 run 自己的 checksum。

## 当前限制

- 装配只证明字节/hash 一致，不证明业务规则正确、Linux 执行成功或恢复成功。
- `collector-v2` 的 `release.json` 里 `runtime_verified=false`、`policy_installed=false`；C 不能据此声称真实 enforcing。
- D/E 的旧 v1 manifest 若要使用 v2 依据，应重新生成 `spec_refs`，不能只改版本字符串。
