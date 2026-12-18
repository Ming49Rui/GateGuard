# B → A/C：编译安装接口与样例

2026-12-01，接口版本 `B-install-1`，数据格式 `schema_version="3.1"`。这是 B 对 A 的 map ABI v1.1 §10 三项的交付：完整字段、checksum 口径、Capabilities/Bindings 样例。

**可以据此对齐 JSON 接口；完整内核 ABI 尚不能冻结。** 本文最初对照 A 的 `92d73e6` 制定；随后已核对本地导入的 `80e8d3c`，最新实现差异见 [B → A/C 核对记录](../../../internal/01_开发进度/install-review.md)。B 没有改动 A 的 map 文档或程序，没有将本文件当作 Linux 验收。

## 1. v1.1 复核结论与 A 的剩余工作

**80e8d3c 更新：** A 的代码已采用四组 ARRAY_OF_MAPS + gg_active，不再使用下述旧 gg_genmap 的四表数组方案。这一替代方向可以继续推进；但 map 文档尚未同步，真实安装回执、四资源 scope、路径、read 语义、uint64/容量、inode 换代与 Event 输出仍需对齐。以下针对单槽四表的意见描述的是旧 v1.1 文档，不是说当前 A 代码仍按该方案实现。B-install-1 的三项字段交付不变。

以下修改接受：path_hash 纳入规则 key；独立保护 scope；239 字节拼接路径上限；自然对齐、整结构清零和固定偏移。四项原始约定继续有效：32 字节 policy_version、read=0/write=1、含 rule_id 的 exact/allow 载荷、C 分配 generation/B 携带/A 核验。

**§2/§7 的 `gg_genmap` 仍不可按现文实现。** 标准 `HASH_OF_MAPS` 的一个 value 是一张兼容内层 map 的引用，用户态更新时传一个 map FD，不是四张不同布局 map 的 FD 数组。同一 outer 还受内层 map 元数据兼容约束；不能通过再嵌套一层 map 绕过。依据：[Linux 内核 map-in-map 文档](https://docs.kernel.org/bpf/map_of_maps.html)。

建议 A 选定一种可实现的布局，例如：每一代用一张统一 key/value 布局的内层 hash，通过记录类型区分 target/meta/scope/resource/rule；全部构建完成后，outer[0] 一次换入该内层 map 的 FD。具体字段与验证由 A 发布修订，不在 B 侧擅自替换。

修订时同时明确三件事：

- **资源根如何供内核查询。** 仅把 (subject_hash, resource_hash) 存进 scope 还不足以将一次真实文件访问归到 resource_id；可信资源根需有内核可用的表示。不能只在用户态读过 Bindings 就认为内核已经知道四个目录。
- **路径 hash 命中后仍比较完整路径。** 对实际访问的拼接路径与 value 中保存的长度和 UTF-8 字节做精确比较；不同则在已确认的 scope 内拒绝。安装时检测已知规则碰撞，不能排除未来未授权文件与某条规则碰撞。回存相同 hash 不是路径复核。
- **安装代次与 binding generation 分开。** 只改规则时 binding generation 不递增，但仍要切换到一套新的完整规则；如实现需要 install_epoch，应由 A 管理，不能因此改写 C 的 generation。

布局复算结果：gg_meta 大小 56、对齐 8、偏移 0/4/8/16/20/24；gg_rule_key 大小 16、对齐 4；gg_scope_key 大小 8、对齐 4；当前 gg_rule_val 大小 260、对齐 4，字段偏移 0/4/8/12/16/17/18，末尾 2 字节填充。A 的共享头文件需对 sizeof、alignof、offsetof 全部断言。

`map_abi_version=1` 沿用 A 当前交换值；v1.1 是文档修订号。本次不是宣布任何不兼容的已部署布局可继续复用版本 1。若 A 最终采用新的数值版本，B 同步模型和样例后才联调。

## 2. 文件、实现和状态

| 文件 | 用途 |
|---|---|
| [canonical Schema](../../../schemas/contracts-3.1.schema.json) | `$defs.Capabilities/Bindings/PolicyBundle`，从 B 的唯一代码定义导出 |
| [schema.py](../../../src/gateguard/contracts/schema.py) / [models.py](../../../src/gateguard/contracts/models.py) | 类型、必需字段、额外字段拒绝、uint64 上界和跨字段校验 |
| [install.py](../../../src/gateguard/contracts/install.py) | checksum 参考实现、字段一致性、已知 hash 碰撞检查；无 Linux 操作 |
| [样例包](../../../schemas/fixtures/install-v1/README.txt) | 三个记录及 profile/catalog 引用、规范化字节、固定 checksum 向量 |
| [validate_install_contract.py](../../../scripts/policy/validate_install_contract.py) | 只读检查样例包结构、hash、引用和一致性，不执行安装 |

三个共享模型现在可以导入：

```python
from gateguard.contracts import Capabilities, Bindings, PolicyBundle
from gateguard.contracts.install import canonical_bundle_bytes, bundle_checksum
```

`Policy.compile` 现已实现 B-install-1 exact 编译，返回 PolicyBundle；要求正式审核、匹配的目录基线以及 real/supported 的能力与绑定。当前手写 fixture 保持不可安装，不改写为真实编译成果。C 的序列化/调用方式见 [当前接口说明](interfaces.md)；真实 Linux 联合安装尚需验证。

所有下表字段均为**必需**，没有未列出的扩展字段；允许 null 的位置会注明。三个记录均含 schema_version="3.1"、contract_version="B-install-1"。JSON 的 uint64 使用整数，范围 1..18446744073709551615，不能经过 double/JavaScript Number 取整；跨语言解析器必须保留整数精度。样例 generation=1，实际从 C 的持久登记复制。

## 3. PolicyBundle 完整字段

| 字段 | 类型与含义 |
|---|---|
| schema_version | 字符串，固定 "3.1" |
| contract_version | 字符串，固定 "B-install-1" |
| evidence_kind | real/fixture；fixture 不能用于真实 compile/install |
| bundle_id | `bundle:sha256:<checksum.value>`；安装时核对，不能随意填写 |
| profile_ref | 完整 Ref；id=profile.profile_id，version=profile.version |
| policy_version | profile.version；1..31 个可打印 ASCII 字节，无 NUL；装入 char[32] 后补零 |
| service_id | 本次 profile/目标服务的同一 ID |
| instance_id | 当前可信 Bindings.target.instance_id |
| capability_id | 与 capabilities_ref.id、Capabilities.capability_id 一致 |
| capabilities_ref | 完整 Ref，version="B-install-1"，指本次能力载荷原字节 |
| binding_id | 与 bindings_ref.id、Bindings.binding_id 一致 |
| binding_generation | uint64，原样复制 Bindings.generation |
| bindings_ref | 完整 Ref，version 为 generation 的无前导零十进制字符串 |
| backend | 字符串，固定 "bpf_lsm"，这是 JSON 接口枚举的精确拼写 |
| map_abi_version | JSON 整数，当前为 1 |
| scope | 非空数组，每项恰为 `{subject_id, resource_id}`；两者为非空字符串；成对唯一 |
| rules | 数组，每项恰为 §3.1 五个字段；可为空，空规则仍保留完整 scope |
| diagnostics | 数组，每项为 `{code, severity, message, rule_id}`；code/message 非空字符串；severity=info/warning/error，rule_id 为字符串或 null |
| checksum | `{algorithm:"sha256", canonicalization:"gateguard-json-v1", value:"64位小写hex"}` |

完整 Ref 沿用 3.1：`{id, version, path, sha256}`，四项都是非空字符串；path 为包内安全相对路径，sha256 是**被引用文件原字节**的 SHA-256，不是本节 Bundle 语义 checksum。拒绝绝对路径、`..`、链接/重解析点逃逸；包随附被引用载荷。

### 3.1 rules 的固定结构

```json
{"rule_id":"exact:0042","subject_id":"collector","resource_id":"config","action":0,"relative_path":"device.json"}
```

- action 必须是整数 0/read 或 1/write；false/true 不接受。
- relative_path 相对**资源根**，不是相对 live_root；必须是具体文件，不能是 "."、绝对路径、带 `..` 的路径或目录规则。A 从可信目录拼成 `config/device.json` 后检查 239 UTF-8 字节上限，不截断、不改变 Unicode 内容。
- 保留原 rule_id。一条 Profile 规则有两个动作时，展开两行，同一 rule_id 可分别对应 action=0/1，溯源键为 `(rule_id, action)`；不临时追加后缀改变来源 ID。
- `(subject_id, resource_id, relative_path, action)` 不能重复，即使 rule_id 不同也拒绝；不靠最后一条覆盖。
- 载荷不含 hash、cgroup、inode 或绝对路径。A 从可信 Bindings 编码这些字段，B 不从普通字符串猜对象。

### 3.2 scope 和范围

scope 为当前 Profile.scope.subjects × resources，不得从 rules 反推。首版 pair-only scope 要求 Profile.scope.actions 恰为 read/write；其他动作集需要另行表达，不能静默扩张。

样例有 config/telemetry/logs/reports 四个 scope，只有四条允许记录：读 device.json、读/写 readings.jsonl、写 collector.log。reports 没有允许记录，仍在保护范围内。这里只演示载荷；手写候选不等于学习结果或审批。

内核在已确认目标、资源和 read/write 动作范围内才应用 DEFAULT_DENY；范围外实际访问可继续，但审计应标 OUT_OF_SCOPE，而不是把 B 的离线 unsupported 改写成一条策略 allow。未支持动作继续按能力边界报告。

## 4. checksum 的唯一计算口径

这是 `gateguard-json-v1`，不声称采用 RFC 8785/JCS；参考实现就是 install.py 的 canonical_bundle_bytes。

1. 先检查完整 PolicyBundle 的类型、必需字段和未知字段。只接受本模型定义的数据；不接受 NaN、Infinity、浮点 action/generation、重复 JSON 键、非 UTF-8 或未配对代理字符。
2. 深复制完整对象，**只移除顶层 bundle_id 和 checksum**。其余全部参与，包括 schema/contract/ABI 版本、profile/capabilities/bindings 的完整引用、generation、scope、rules、diagnostics 和 evidence_kind。
3. scope 按 `(subject_id, resource_id)` 排序；rules 按 `(subject_id, resource_id, relative_path, action, rule_id)` 排序。字符串使用 Python Unicode 码点顺序。拒绝重复；不能边去重边验签。其他数组顺序保留，所以 diagnostics 顺序也参与 checksum。
4. 所有对象键递归排序；使用 UTF-8、无 BOM、无空格/缩进、无结尾换行。与 Python `json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",",":"), allow_nan=False).encode("utf-8")` 字节完全一致。不做 NFC 等 Unicode 归一化，`/` 不额外转义，控制字符采用该参考实现的 JSON 转义。
5. 对这些字节计算 SHA-256，输出 64 位小写 hex，写入 checksum.value；bundle_id 必须等于 `bundle:sha256:` 拼此值。虽然这两项不参与 hash，安装时仍必须逐项核对。

外层 bundle.json 可以美化排版或使用等价 JSON 字符串转义；解析后的规范化 checksum 不变。但被 Ref 引用的其他文件校验原字节，CRLF/LF 改动也会改变各自 sha256。`checksums.sha256` 的全包原字节校验另算，覆盖所有载荷、不包含自身，不能与 Bundle checksum 混为一谈。

固定向量：

```text
canonical_file = schemas/fixtures/install-v1/bundle.canonical.json
byte_count     = 1729
SHA-256        = b954730e8772b6df8baf98d88ade8126d90d0876b4cdb324c247d53843e008f2
bundle_id      = bundle:sha256:b954730e8772b6df8baf98d88ade8126d90d0876b4cdb324c247d53843e008f2
```

完整向量见 [checksum-vector.json](../../../schemas/fixtures/install-v1/checksum-vector.json)。A 先对同一份 canonical 文件计算原字节 SHA-256，再确认从 bundle.json 重建得到相同字节；不能用另一份排版后的文件直接做语义 checksum。

checksum 只保证一致性，不提供来源认证。A 仍从可信助手的当前登记核验 Bindings/Capabilities，不能因为一个外来 JSON 自己算得出 hash 就信任其 cgroup/inode。

## 5. Capabilities 完整字段与样例

完整可解析样例：[capabilities.json](../../../schemas/fixtures/install-v1/capabilities.json)。本包全部动作/检查为 **unverified**，没有伪造 A 的 `file_permission` 或原子安装实测结果。样例时间、主机信息均为 fixture。

| 字段 | 类型与含义 |
|---|---|
| schema_version / contract_version / evidence_kind | 同 §2，三个键分别存在 |
| capability_id | 本次能力快照 ID；不能复用 ID 掩盖内容变化 |
| observed_at | UTC ISO 时间，以 Z 结尾；样例时间不是探测证据 |
| host | 下表的完整对象 |
| backend / map_abi_version | "bpf_lsm" / 整数 1 |
| actions | 恰有 read、write，两项各为 Probe |
| checks | 恰有 btf、bpf_lsm、cgroup_v2、object_resolution、atomic_install，五项各为 Probe |
| limits | 四个整数：max_rules=4096、max_scope_entries=4096、max_path_bytes=239、policy_version_bytes=32；本交换版本的上限，不是按内核版本推断出来的性能 |
| unsupported_actions | 不重复的动作字符串数组；当前列 open/create/remove/rename/truncate/mmap_write/exec/connect；read/write 的状态写到 actions |
| limitations | 不重复的非空说明字符串数组；可以为空 |

host 的必需键：boot_id、distribution、distribution_version、architecture、kernel_release（均非空字符串），lsm（不重复字符串数组），tool_versions（恰有 python/clang/libbpf/bpftool，版本字符串或 null）。安装 ABI 只接受 x86_64，不能用本机 Windows 信息代填 Linux。

Probe 的固定键：status=supported/unsupported/unverified，evidence_refs 为完整 Ref 数组，detail 为非空字符串。real 且 supported 必须有可校验的证据引用；若证据是 run 包，则 Ref.id 为 run_id、path 引证据载荷并保留其原字节 hash。unverified 不能当 supported。能加载一个 file_open demo，不能据此将 file_permission 写成 supported。

## 6. Bindings 完整字段与样例

完整可解析样例：[bindings.json](../../../schemas/fixtures/install-v1/bindings.json)。cgroup/mount/subvolume/inode/boot_id 都是虚构占位，不能照抄安装。实际由 C 的可信登记入口联合 A 的对象解析生成，并由 A 在安装时重新核验。

| 字段 | 类型与含义 |
|---|---|
| schema_version / contract_version / evidence_kind | 同 §2，三个键分别存在 |
| binding_id | 本次可信绑定 ID |
| generation | C 持久分配的正 uint64，从 1 开始；重新绑定递增，规则更新不递增；禁止重启重置或溢出回绕 |
| registered_at | UTC 时间，以 Z 结尾 |
| registrar_id | 可信登记程序标识；字符串本身不是认证凭据 |
| host_boot_id | 当前 Linux boot_id，须与 Capabilities.host.boot_id 相同 |
| target | 既有 TargetSpec，详见下文 |
| mount | 当前受保护 Btrfs live 挂载信息，详见下文 |
| subject_catalog_ref / resource_catalog_ref | 两个完整 Ref；示例指向随包交付的 collector-v2 目录版本 2 |
| subjects | 首版长度恰为 1 的数组，条目见下文 |
| resources | 非空数组，resource_id 唯一；条目见下文 |
| evidence_refs | 完整 Ref 数组；真实登记需保留对象核验来源，fixture 为空 |

target 沿用 TargetSpec：service_id、instance_id、cgroup_path（Linux 绝对路径）、cgroup_id（本接口须为正 uint64）、可选 pid（整数或 null），launch_info 含 launcher、live_root、evidence_kind。pid 可以为 null，支持“先登记/安装保护，再启动业务”。launch_info 的 live_root/evidence_kind 必须与本次绑定一致。

mount 必需键：live_root（Linux 绝对路径）、mount_id（uint64）、fs_type="btrfs"、device_major/device_minor（非负整数）、btrfs_subvol_id（uint64）。它们是当前挂载实例的登记信息，不是单凭路径字符串判定的信任。

subjects 每项恰为 `{subject_id, service_id, instance_id, cgroup_id}`；前三项非空字符串，最后一项正 uint64，与 target 同一服务、实例和组。subject_id 还须能在 subject catalog 找到。

resources 每项恰为 `{resource_id, root_relative_path, object, files}`：

- resource_id 为非空字符串，root_relative_path 为相对 live_root 的规范 POSIX 目录；与 resource catalog 同 ID 的目录一致。首版各资源根不能重叠，也不能是 "."。
- object 表示该**资源根目录**，固定键 `{mount_id, device_major, device_minor, inode}`。mount_id/inode 是正 uint64，设备号是非负整数，必须属于本次 mount。
- files 是已登记、预建具体文件的数组，每项恰为 `{relative_path, object}`。relative_path 相对该资源根，同资源内不能重复；object 同上。所有允许规则必须能找到登记文件。reports 即使没有允许规则，资源根仍须登记。

这些身份字段是“本次已核验对象”的快照，不能在 Windows 上证明 Linux 解析正确；还需 A 解决运行时解析、别名和对象变化。恢复、新实例、更换挂载/文件对象后生成新绑定，旧 bundle 的 binding_id+generation 必须失效。仅凭 generation 更大也不能接受，必须与当前可信登记完全一致。

## 7. A/C 实际安装前的检查顺序

1. 严格解析 JSON、检查三个模型和所有 Ref 的原字节 hash；拒绝重复键、未知版本/字段、未知 action、容量超限和路径超长。
2. 核对 Bundle checksum 和 bundle_id；核对 Profile 的 ID/version、逐规则动作展开及完整 scope。真实安装还需核对 profile.status/approval 和各 rule.review_status 已批准；不能把“业务岗位表已批准”当成“本次策略已批准”。
3. 拒绝 fixture 输入、fixture_only profile、diagnostics 中 error、未实测的所需动作/前置能力。所需 checks 中的 unverified/unsupported 都不能降级为保护成功。此次样例必然不能安装。
4. 在可信当前登记核对 capability_id、host_boot_id、service/instance、binding_id+generation、实际 cgroup/挂载/对象与目录，不能信任随包自述。B 校验器检查数据之间一致，A 检查数据是否对应当前 Linux 事实。
5. 在安装互斥控制下检查 expected_version（若非 null，是**当前已安装旧版本**的 CAS 条件，只做相等比较）；正式提交前保证前置未变化。None 表示调用者没有指定 CAS 条件，不表示可跳过可信登记检查。
6. 构建并验证完整新代，在同一提交点切换目标/scope/资源映射/规则/meta；失败保持旧代，记录实际回执。任何准备完成都不能提前报告 installed。

本次 `validate_install_contract.py` 是第 1/2 步的数据一致性工具，输出 passed 仅表示该检查通过，`runtime_verified=false`、`policy_installed=false`、install_readiness=not_checked。它没有实现可信当前登记检查、内核原子切换或完整安装许可判定。

## 8. 验证与分发

仓库根，先设置 PYTHONPATH=src，使用 Python 3.12：

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$env:PYTHONUTF8 = '1'
& '.\.venv\Scripts\python.exe' 'scripts/policy/validate_install_contract.py'
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests/policy -p test_install_contract.py -v
```

生成另一份新样例目录：`python scripts/policy/make_install_fixture.py --out tmp/b-install-fixture-new`；目录必须不存在。原始 collector-v2 发布包不修改，演示副本统一 LF。样例目录的 `.gitattributes` 禁用 Git 字节转换，保证 hash 不受 core.autocrlf 影响。

给 A/C 分发时同时交本文、三个模型/schema、校验工具和整个 install-v1 样例目录，不只拷 bundle.json。B 的三项输入已交付；A 仍须修正 §7 可实现性，发布共享头文件和真实正/失败安装证据，随后共同冻结完整 ABI。
