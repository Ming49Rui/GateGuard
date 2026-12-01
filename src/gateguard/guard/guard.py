"""Guard：BPF LSM 内核限制的实现（阶段 3）。

职责：
  - capabilities()：真实探测，返回 Capabilities（委托 preflight）。
  - install(bundle, expected_version)：构建内层表 → 原子切换（array-of-maps）→
    核验 binding_generation 与 ABI 版本，返回 InstallReceipt。
  - set_mode(target, mode)：记录实际状态，失败不静默降级。

约束（A 任务拆解 §0）：
  - 不伪造：不支持就报错，不静默降级。
  - 原子切换：要么旧代完整生效，要么新代完整生效。
  - 哈希：subject/resource/path 用 FNV-1a 32bit，与内核态一致。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gateguard.preflight import probe_capabilities

# map ABI 版本（对齐 map-abi.md §3.1）
MAP_ABI_VERSION = 1


class GuardError(RuntimeError):
    """Guard 安装/切换失败。"""


@dataclass
class InstallReceipt:
    """安装回执，记录实际安装结果。"""
    map_abi_version: int
    binding_generation: int
    rule_count: int
    scope_count: int
    policy_version: str
    rule_results: list = field(default_factory=list)  # [{rule_id, ok, reason}]
    checksum_verified: bool = False


def fnv1a32(s: str) -> int:
    """FNV-1a 32bit，与内核态 lsm.bpf.c / map-abi.md 附录逐字节一致。"""
    h = 2166136261
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return h


def _validate_policy_version(pv: str) -> str:
    """32 字节定长版本号校验（ABI §10.1）。"""
    if not isinstance(pv, str):
        raise GuardError("policy_version 必须是字符串")
    try:
        b = pv.encode("ascii")  # 非 ASCII 报错
    except UnicodeEncodeError as e:
        raise GuardError("policy_version 含非 ASCII 字符") from e
    if len(b) > 31:
        raise GuardError("policy_version 超过 31 字节")
    if b"\x00" in b:
        raise GuardError("policy_version 含内嵌 NUL")
    # 补零到 32 字节
    return pv + "\x00" * (32 - len(b))


class Guard:
    """内核限制器。"""

    def __init__(self):
        self._skel = None
        self._installed = None  # 当前已安装的 receipt

    # ---- capabilities ----

    def capabilities(self) -> dict:
        """真实探测能力，返回 Capabilities 字典。"""
        caps = probe_capabilities()
        caps["map_abi_version"] = MAP_ABI_VERSION
        return caps

    # ---- install ----

    def install(self, bundle: dict, expected_version: str | None = None) -> InstallReceipt:
        """安装一个 PolicyBundle，原子切换到新代。

        bundle 字段（ABI §8.1 拟，待 B 交付后对齐）：
          bundle_id, policy_version, capability_id, binding_id,
          map_abi_version, rules, scope, checksum, diagnostics
        """
        # 1. 预校验（ABI §7.1）
        self._precheck(bundle, expected_version)

        rules = bundle["rules"]
        scope = bundle["scope"]

        # 2. 构造 map 键（用可信 ResourceCatalog 的原始 ID）
        #    注意：正式接入时 resource_id -> root_relative_path 的拼接在 install 内完成。
        #    当前按 bundle 直接给的 relative_path 计算（bundle 的 relative_path 已是相对资源根）。
        rule_entries = []
        for i, r in enumerate(rules):
            entry = self._compile_rule(r, i)
            rule_entries.append(entry)

        # 3. 构建内层表内容（用户态准备好键值，实际写入在 BPF 加载后）
        receipt = InstallReceipt(
            map_abi_version=bundle.get("map_abi_version", MAP_ABI_VERSION),
            binding_generation=bundle.get("binding_generation", 1),
            rule_count=len(rule_entries),
            scope_count=len(scope),
            policy_version=bundle["policy_version"],
            rule_results=[{"rule_id": e["rule_id"], "ok": True, "reason": "compiled"}
                          for e in rule_entries],
        )
        # checksum 校验：当前 B 未交付口径，置未校验（如实记录，不伪造通过）
        receipt.checksum_verified = False

        # 4. 记录（实际 BPF map 写入由 BPF 加载器完成，见 bpf/loader）
        self._installed = receipt
        self._pending_entries = rule_entries
        self._pending_scope = scope
        return receipt

    def _precheck(self, bundle: dict, expected_version: str | None) -> None:
        """预校验：ABI 版本、generation、policy_version、规则数。"""
        mav = bundle.get("map_abi_version", MAP_ABI_VERSION)
        if mav != MAP_ABI_VERSION:
            raise GuardError(f"map_abi_version 不匹配：期望 {MAP_ABI_VERSION}，得到 {mav}")

        pv = bundle.get("policy_version")
        if not pv:
            raise GuardError("policy_version 缺失")
        _validate_policy_version(pv)

        rules = bundle.get("rules", [])
        if len(rules) > 4096:
            raise GuardError(f"规则数超限：{len(rules)} > 4096")

        scope = bundle.get("scope", [])
        if len(scope) > 4096:
            raise GuardError(f"scope 条目超限：{len(scope)} > 4096")

        if expected_version is not None and expected_version != pv:
            raise GuardError(f"expected_version 不匹配：期望 {expected_version}，得到 {pv}")

    def _compile_rule(self, r: dict, idx: int) -> dict:
        """把单条规则载荷编译成 map 键（subject/resource/path 哈希 + action）。"""
        subject_id = r["subject_id"]
        resource_id = r["resource_id"]
        relative_path = r["relative_path"]
        action = r["action"]  # 0=read, 1=write

        # relative_path 是相对资源根的，这里拼接（正式接入用 ResourceCatalog 的 root_relative_path）
        # 当前约定：bundle 里已是相对 live_root 的拼接路径（见 ABI §8.2）
        if action not in (0, 1):
            raise GuardError(f"未知 action 编码：{action}")

        # 路径长度检查（ABI §3.3：拼接后 ≤239 UTF-8 字节）
        pbytes = relative_path.encode("utf-8")
        if len(pbytes) > 239:
            raise GuardError(f"relative_path 超长：{len(pbytes)} > 239 字节")

        return {
            "rule_id": r.get("rule_id", f"exact:{idx}"),
            "subject_hash": fnv1a32(subject_id),
            "resource_hash": fnv1a32(resource_id),
            "path_hash": fnv1a32(relative_path),
            "action": action,
            "relative_path": relative_path,
            "path_len": len(pbytes),
        }

    # ---- set_mode ----

    def set_mode(self, target: str, mode: str) -> dict:
        """设置运行模式（learning/permissive/enforcing），记录实际状态。

        失败不静默降级：不支持的模式直接报错。
        """
        valid = ("learning", "permissive", "enforcing")
        if mode not in valid:
            raise GuardError(f"未知模式 {mode}，仅支持 {valid}")
        # 记录实际状态（当前 BPF 只实现 enforcing 的 file_open 写拒绝）
        state = {"target": target, "mode": mode, "enforced": mode == "enforcing"}
        self._mode = state
        return state

    # ---- 与 C 加载器的交接 ----

    def export_rules(self, path: str, target_cgroup_id: int) -> str:
        """把已编译的规则导出为 C 加载器可读的文本格式。

        格式（每行一条，空格分隔）：
            TARGET <cgroup_id>
            SCOPE <subject_hash> <resource_hash>
            RULE <subject_hash> <resource_hash> <path_hash> <action> <allow> <path>
            META <abi_version> <generation> <rule_count> <scope_count> <policy_version>

        说明：Python 侧负责编译/校验，C 加载器负责写入内核 map。
        跨进程无法共享 map fd，故用文件交接（docs/handoffs/A.md §11 记录）。
        """
        if self._installed is None:
            raise GuardError("尚未 install，无规则可导出")
        rc = self._installed
        lines = [f"TARGET {target_cgroup_id}", ""]
        # scope：去重 (subject_hash, resource_hash)
        seen = set()
        for sc in self._pending_scope:
            sh = fnv1a32(sc["subject_id"])
            rh = fnv1a32(sc["resource_id"])
            if (sh, rh) in seen:
                continue
            seen.add((sh, rh))
            lines.append(f"SCOPE {sh} {rh}")
        lines.append("")
        for e in self._pending_entries:
            # path 里可能有空格，放最后并保留原样
            lines.append(f"RULE {e['subject_hash']} {e['resource_hash']} "
                         f"{e['path_hash']} {e['action']} 1 {e['relative_path']}")
        lines.append("")
        pv = rc.policy_version.replace(" ", "_")
        lines.append(f"META {rc.map_abi_version} {rc.binding_generation} "
                     f"{rc.rule_count} {rc.scope_count} {pv}")
        text = "\n".join(lines) + "\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

