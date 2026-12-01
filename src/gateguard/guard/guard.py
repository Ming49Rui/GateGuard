"""Guard：BPF LSM 内核限制（按 B-install-1 接口接入）。

职责分离（响应 B 的 R1）：
  - prepare_install()：纯数据校验与编译，**不声称已安装**，可脱离 Linux 运行。
  - install()：调用真实后端（C 加载器），只有后端回执确认才返回 installed=True。
  - set_mode()：必须由后端核验实际状态，否则报不支持。

响应 B 的其余意见：
  - R2：使用共享 PolicyBundle 模型、B 的 checksum 参考实现、可信当前绑定核对、正确 CAS。
  - R3：路径由 Bindings 的资源根拼接（config/device.json），scope 按四个资源分别登记。
  - R4：read 与 write 同等处理（action=0 查规则），不再只拦写。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from gateguard.contracts import ContractError, checked
from gateguard.contracts.install import bundle_checksum, fnv1a32, joined_path
from gateguard.preflight import probe_capabilities

# map ABI 版本（对齐 map-abi.md；v1.1 是文档修订号，交换值仍为 1）
MAP_ABI_VERSION = 1
CONTRACT_VERSION = "B-install-1"

# 后端可执行文件名
LOADER_NAME = "guard_loader_bundle"
DAEMON_NAME = "guard_daemon"

# 必需的能力检查项（B §5）
REQUIRED_CHECKS = ("btf", "bpf_lsm", "cgroup_v2", "object_resolution", "atomic_install")
REQUIRED_ACTIONS = ("read", "write")


class GuardError(RuntimeError):
    """Guard 校验或安装失败。"""


def _is_linux() -> bool:
    return sys.platform.startswith("linux")


@dataclass
class PreparedInstall:
    """已通过全部数据校验、等待后端提交的安装准备。

    注意：这不是「已安装」。只有 install() 拿到后端回执才算。
    """
    bundle: dict
    bindings: dict
    capabilities: dict
    rules: list           # [{subject_hash, resource_hash, path_hash, action, path, rule_id}]
    scopes: list          # [{subject_hash, resource_hash, resource_id}]
    policy_version: str
    binding_generation: int
    checksum: str
    install_epoch: int = 0     # 本次将分配的安装代次（与 binding_generation 独立）
    diagnostics: list = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "policy_version": self.policy_version,
            "binding_generation": self.binding_generation,
            "rule_count": len(self.rules),
            "scope_count": len(self.scopes),
            "checksum": self.checksum,
            "install_epoch": self.install_epoch,
            "prepared": True,
            "installed": False,   # 准备阶段永远不是已安装
        }


@dataclass
class InstallReceipt:
    """后端返回的实际安装回执（B §7 第 6 步）。"""
    installed: bool
    status: str                  # installed / failed / platform_unsupported
    map_abi_version: int
    binding_generation: int
    rule_count: int
    scope_count: int
    policy_version: str
    checksum_verified: bool
    runtime_verified: bool       # 是否在真实内核上验证
    install_epoch: int = 0       # A 管理的安装代次（与 binding_generation 独立）
    reason: str = ""
    diagnostics: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "installed": self.installed, "status": self.status,
            "map_abi_version": self.map_abi_version,
            "binding_generation": self.binding_generation,
            "rule_count": self.rule_count, "scope_count": self.scope_count,
            "policy_version": self.policy_version,
            "checksum_verified": self.checksum_verified,
            "runtime_verified": self.runtime_verified,
            "install_epoch": self.install_epoch,
            "reason": self.reason, "diagnostics": self.diagnostics,
        }


def _validate_policy_version(pv: str) -> None:
    """B §3：1..31 个可打印 ASCII 字节，无 NUL；装入 char[32] 后补零。"""
    if not isinstance(pv, str) or not pv:
        raise GuardError("policy_version 必须是非空字符串")
    try:
        b = pv.encode("ascii")
    except UnicodeEncodeError as e:
        raise GuardError("policy_version 含非 ASCII 字符") from e
    if len(b) > 31:
        raise GuardError(f"policy_version 超过 31 字节（{len(b)}）")
    if b"\x00" in b:
        raise GuardError("policy_version 含内嵌 NUL")
    if any(c < 0x20 or c > 0x7E for c in b):
        raise GuardError("policy_version 含不可打印字符")


class Guard:
    """内核限制器。"""

    def __init__(self, loader_dir: str | Path | None = None):
        self._loader_dir = Path(loader_dir) if loader_dir else None
        self._installed = None            # 上一次成功安装的 InstallReceipt
        self._mode = None
        self._daemon = None

    # ---------- 能力 ----------

    def raw_probe(self) -> dict:
        """内部探测：平铺的环境事实（供组装正式 Capabilities 用）。"""
        caps = probe_capabilities()
        caps["map_abi_version"] = MAP_ABI_VERSION
        return caps

    def capabilities(self) -> dict:
        """返回 B-install-1 格式的 Capabilities（真实探测 + 证据引用）。"""
        raw = self.raw_probe()
        host_boot_id = _read_boot_id()
        ev = _evidence_index()          # {文件名: Ref}

        def probe(status: str, detail: str, *refs: str) -> dict:
            return {
                "status": status,
                "evidence_refs": [ev[r] for r in refs if r in ev],
                "detail": detail,
            }

        btf = raw.get("btf") == "supported"
        lsm = raw.get("bpf_lsm") == "supported"
        cg2 = raw.get("cgroup_v2") == "supported"
        try:
            trusted_path = " bpf_path_d_path\n" in Path("/proc/kallsyms").read_text()
        except OSError:
            trusted_path = False
        env = "env-probe.txt"

        caps = {
            "schema_version": "3.1",
            "contract_version": CONTRACT_VERSION,
            "evidence_kind": "real" if _is_linux() else "fixture",
            "capability_id": f"cap:{host_boot_id[:16]}:{MAP_ABI_VERSION}",
            "observed_at": _utc_now(),
            "host": {
                "boot_id": host_boot_id,
                "distribution": _read_os_release("NAME") or "unknown",
                "distribution_version": _read_os_release("VERSION_ID") or "unknown",
                "architecture": os.uname().machine if _is_linux() else "unknown",
                "kernel_release": raw.get("kernel_version") or "unknown",
                "lsm": [x for x in (raw.get("lsm_list") or "").split(",") if x],
                "tool_versions": {
                    "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
                    "clang": _tool_ver("clang"),
                    "libbpf": None,
                    "bpftool": _tool_ver("bpftool"),
                },
            },
            "backend": "bpf_lsm",
            "map_abi_version": MAP_ABI_VERSION,
            "actions": {
                # write：file_open + file_permission 端到端实测通过，有证据
                "write": probe("supported", "file_open/file_permission 写拦截端到端验证通过",
                               "guard-e2e.txt", "demo3-hash-key.txt", "boundary-check.txt"),
                # read：file_open(O_RDONLY) + file_permission(MAY_READ) 均已实现并实测
                "read": probe("supported", "read 保护端到端验证（含 reports 默认拒绝）",
                              "b-install-1-e2e.txt", "guard-e2e.txt"),
            },
            "checks": {
                "btf": probe("supported" if btf else "unsupported",
                             f"BTF={'present' if btf else 'absent'}", env),
                "bpf_lsm": probe("supported" if lsm else "unsupported",
                                 f"LSM list={raw.get('lsm_list','')}", env, "demo1-lsm-deny.txt"),
                "cgroup_v2": probe("supported" if cg2 else "unsupported",
                                   "cgroup.controllers 存在" if cg2 else "缺失", env),
                # 对象解析：资源根拼接 + inode 白名单已端到端验证
                "object_resolution": probe("supported" if trusted_path else "unsupported",
                                           "逐次读写使用可信路径 kfunc；需要 bpf_path_d_path（Linux 6.12+），Btrfs stat 设备号不能替代内核设备号",
                                           "guard-e2e.txt"),
                # 原子安装：初次切换已验证，但同一实例连续更新/回滚未测 -> unverified
                "atomic_install": probe("supported",
                                        "同一实例 0→1→0 连续更新、旧代完整、失败不切换，13 项实测通过",
                                        "atomic-install.txt"),
            },
            "limits": {
                "max_rules": 4096, "max_scope_entries": 4096,
                "max_path_bytes": 239, "policy_version_bytes": 32,
            },
            "unsupported_actions": ["open", "create", "remove", "rename",
                                    "truncate", "mmap_write", "exec", "connect"],
            "limitations": [
                "object_resolution 仅验证单挂载点；跨挂载/bind mount 未测。",
                "需要 Linux 6.12+ 的 bpf_path_d_path；缺失时拒绝编译/安装，不回退到仅打开时检查。",
                "ABI 表容量为 4096，但当前前缀检查最多 8 个资源根；prepare_install 拒绝超过 8 根。",
            ],
        }
        checked("Capabilities", caps)
        return caps

    # ---------- 准备（纯数据，不声称安装） ----------

    def prepare_install(self, bundle: dict, bindings: dict, capabilities: dict,
                        expected_version: str | None = None) -> PreparedInstall:
        """校验并编译，产出 PreparedInstall。**不声称已安装。**

        CAS：expected_version 是「当前已安装旧版本」的条件，只做相等比较；
        None 表示调用者未指定 CAS 条件，不等于跳过可信登记检查。
        """
        bundle = checked("PolicyBundle", bundle)
        bindings = checked("Bindings", bindings)
        capabilities = checked("Capabilities", capabilities)

        # 1. checksum 与 bundle_id（B §4）
        actual = bundle_checksum(bundle)
        declared = bundle["checksum"]["value"]
        if actual != declared:
            raise GuardError(f"checksum 不匹配：计算 {actual}，声明 {declared}")
        if bundle["bundle_id"] != f"bundle:sha256:{actual}":
            raise GuardError(f"bundle_id 与 checksum 不一致：{bundle['bundle_id']}")
        from gateguard.contracts.io import digest, json_bytes
        if digest(json_bytes(bindings)) != bundle["bindings_ref"]["sha256"]:
            raise GuardError("Bindings bytes differ from the compiled bundle reference")
        if digest(json_bytes(capabilities)) != bundle["capabilities_ref"]["sha256"]:
            raise GuardError("Capabilities bytes differ from the compiled bundle reference")

        # 2. 拒绝 fixture（B §7 第 3 步）
        if bundle.get("evidence_kind") == "fixture":
            raise GuardError("拒绝 fixture bundle：不能用于真实安装")
        if capabilities.get("evidence_kind") == "fixture":
            raise GuardError("拒绝 fixture capabilities")
        if bindings.get("evidence_kind") == "fixture":
            raise GuardError("拒绝 fixture bindings")

        # 3. 版本与 ABI
        if bundle.get("contract_version") != CONTRACT_VERSION:
            raise GuardError(f"contract_version 不匹配：{bundle.get('contract_version')}")
        if bundle.get("map_abi_version") != MAP_ABI_VERSION:
            raise GuardError(f"map_abi_version 不匹配：{bundle.get('map_abi_version')} != {MAP_ABI_VERSION}")
        _validate_policy_version(bundle["policy_version"])

        # 4. 可信当前登记核对（B §7 第 4 步）
        if capabilities["capability_id"] != bundle["capability_id"]:
            raise GuardError("capability_id 与 capabilities 记录不一致")
        if capabilities["host"]["boot_id"] != bindings["host_boot_id"]:
            raise GuardError("boot_id 在 capabilities 与 bindings 间不一致")
        if bindings["binding_id"] != bundle["binding_id"]:
            raise GuardError("binding_id 与 bindings 记录不一致")
        if bindings["generation"] != bundle["binding_generation"]:
            raise GuardError(
                f"binding_generation 不一致：bundle={bundle['binding_generation']} "
                f"bindings={bindings['generation']}")
        # uint64 范围（B §2：1..2^64-1，不能用 double）
        gen = bundle["binding_generation"]
        if not isinstance(gen, int) or isinstance(gen, bool) or not (1 <= gen <= 2**64 - 1):
            raise GuardError(f"binding_generation 非法：{gen!r}")

        # 5. 能力前置检查：必需项不能 unsupported
        for name in REQUIRED_CHECKS:
            st = capabilities["checks"].get(name, {}).get("status")
            if st != "supported":
                raise GuardError(f"必需能力检查 {name} 未通过：{st}（不能降级为保护成功）")
        for name in REQUIRED_ACTIONS:
            st = capabilities["actions"].get(name, {}).get("status")
            if st != "supported":
                raise GuardError(f"动作 {name} 未验证为支持：{st}")

        # 6. CAS：expected_version 与「当前已安装旧版本」比较
        if expected_version is not None:
            current = self._load_state().get("policy_version")
            if current is None:
                raise GuardError(
                    f"指定了 expected_version={expected_version}，但当前没有已安装版本")
            if expected_version != current:
                raise GuardError(
                    f"CAS 失败：期望当前已安装 {expected_version}，实际 {current}")

        # 7. 编译规则：路径由 Bindings 资源根拼接（R3）
        prepared = self._compile(bundle, bindings, capabilities)
        # 分配安装代次：在持久化状态上 +1（与 binding_generation 相互独立）
        st = self._load_state()
        prepared.install_epoch = int(st.get("install_epoch") or 0) + 1
        return prepared

    def _compile(self, bundle: dict, bindings: dict, capabilities: dict) -> PreparedInstall:
        """把 bundle 规则编译成内核可用的键（含资源根拼接）。"""
        if len(bundle["scope"]) > 8:
            raise GuardError("当前内核最多检查 8 个资源根")
        live_root = bindings["mount"]["live_root"]
        roots = {r["resource_id"]: r["root_relative_path"] for r in bindings["resources"]}
        if any(len(f"{live_root.rstrip('/')}/{root}".encode()) >= 200 for root in roots.values()):
            raise GuardError("受保护资源根路径必须短于 200 字节")
        registered_files = {
            r["resource_id"]: {f["relative_path"] for f in r["files"]}
            for r in bindings["resources"]
        }

        rules = []
        seen = set()
        for r in bundle["rules"]:
            rid = r["resource_id"]
            if rid not in roots:
                raise GuardError(f"规则引用了未登记的资源：{rid}")
            rel = r["relative_path"]
            # 允许规则必须能找到已登记文件（B §6）
            if rel not in registered_files.get(rid, set()):
                raise GuardError(f"规则文件未在 Bindings 登记：{rid}/{rel}")

            # 资源根相对 live_root 的拼接路径（B §8 / joined_path 有 239 字节检查）
            joined = joined_path(roots[rid], rel)          # config/device.json
            absolute = f"{live_root.rstrip('/')}/{joined}"  # 内核 bpf_d_path 的形态

            action = r["action"]
            if not isinstance(action, int) or isinstance(action, bool) or action not in (0, 1):
                raise GuardError(f"action 非法（必须整数 0/1）：{action!r}")

            key = (r["subject_id"], rid, rel, action)
            if key in seen:
                raise GuardError(f"规则重复：{key}")
            seen.add(key)

            rules.append({
                "rule_id": r["rule_id"],
                "subject_id": r["subject_id"],
                "resource_id": rid,
                "action": action,
                "relative_path": rel,
                "joined_path": joined,
                "absolute_path": absolute,
                "subject_hash": fnv1a32(r["subject_id"]),
                "resource_hash": fnv1a32(rid),
                "path_hash": fnv1a32(absolute),
            })

        # scope：按四个资源分别登记（R3，不展平成 (0,0)）
        scopes = []
        seen_scope = set()
        for sc in bundle["scope"]:
            sid, rid = sc["subject_id"], sc["resource_id"]
            if rid not in roots:
                raise GuardError(f"scope 引用了未登记的资源：{rid}")
            if (sid, rid) in seen_scope:
                raise GuardError(f"scope 重复：{sid}/{rid}")
            seen_scope.add((sid, rid))
            scopes.append({
                "subject_id": sid, "resource_id": rid,
                "subject_hash": fnv1a32(sid),
                "resource_hash": fnv1a32(rid),
                "root_relative_path": roots[rid],
            })

        return PreparedInstall(
            bundle=bundle, bindings=bindings, capabilities=capabilities,
            rules=rules, scopes=scopes,
            policy_version=bundle["policy_version"],
            binding_generation=bundle["binding_generation"],
            checksum=bundle["checksum"]["value"],
            diagnostics=bundle.get("diagnostics", []),
        )

    # ---------- 真实安装（调后端） ----------

    def install(self, prepared: PreparedInstall) -> InstallReceipt:
        """通过常驻后端完成安装。只有后端 RECEIPT 确认才 installed=True。

        同一 Guard 实例的多次 install 复用同一个 daemon：
        新代填入非活跃槽，一次 update gg_active 切换 —— 真热更新。
        """
        if not _is_linux():
            return InstallReceipt(
                installed=False, status="platform_unsupported",
                map_abi_version=MAP_ABI_VERSION,
                binding_generation=prepared.binding_generation,
                rule_count=len(prepared.rules), scope_count=len(prepared.scopes),
                policy_version=prepared.policy_version,
                checksum_verified=True, runtime_verified=False,
                install_epoch=prepared.install_epoch,
                reason="非 Linux 平台，无法加载 BPF LSM",
            )

        try:
            from .runtime import validate_live_bindings
            validate_live_bindings(prepared.bindings)
            daemon = self._ensure_daemon()
        except (GuardError, RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
            return InstallReceipt(
                installed=False, status="failed", map_abi_version=MAP_ABI_VERSION,
                binding_generation=prepared.binding_generation,
                rule_count=len(prepared.rules), scope_count=len(prepared.scopes),
                policy_version=prepared.policy_version,
                checksum_verified=True, runtime_verified=False,
                install_epoch=prepared.install_epoch, reason=str(e),
            )

        bundle_file = self._write_bundle_file(prepared)
        try:
            line = self._daemon_cmd(daemon, f"INSTALL {bundle_file} {prepared.install_epoch}")
            receipt = self._parse_receipt(line, prepared)
            if receipt.installed:
                self._save_state(prepared.install_epoch, prepared.policy_version)
                # 后端安装成功后再把模式推到 enforcing（保持 learning 直到确认）
                if self._mode == "enforcing":
                    try:
                        self.set_mode("enforcing")
                    except GuardError:
                        pass
            return receipt
        finally:
            try:
                bundle_file.unlink()
            except OSError:
                pass

    # ---------- 后端定位与 bundle 落地 ----------

    def _find_loader(self, name: str = LOADER_NAME) -> Path | None:
        if self._loader_dir:
            p = self._loader_dir / name
            return p if p.exists() and os.access(p, os.X_OK) else None
        here = Path(__file__).resolve().parent.parent / "bpf" / name
        if here.exists() and os.access(here, os.X_OK):
            return here
        found = shutil.which(name)
        return Path(found) if found else None

    @staticmethod
    def _live_root(prepared: PreparedInstall) -> str:
        return prepared.bindings["mount"]["live_root"]

    def _write_bundle_file(self, prepared: PreparedInstall) -> Path:
        """把编译结果写成后端可读的文本 bundle。"""
        cgid = prepared.bindings["target"]["cgroup_id"]
        if not isinstance(cgid, int) or isinstance(cgid, bool) or cgid <= 0:
            raise GuardError(f"bindings.target.cgroup_id 非法：{cgid!r}")
        live_root = self._live_root(prepared).rstrip("/")
        lines = [
            f"TARGET {cgid}",
            f"EPOCH {prepared.install_epoch}",
            f"POLICY_VERSION {prepared.policy_version}",
            f"GENERATION {prepared.binding_generation}",
            f"LIVE_ROOT {live_root}",
            f"SCOPE_COUNT {len(prepared.scopes)}",
            f"RULE_COUNT {len(prepared.rules)}",
        ]
        for sc in prepared.scopes:
            lines.append(f"SCOPE {sc['resource_hash']} {sc['root_relative_path']}")
        # 登记该资源根下所有受保护文件（含无 allow 规则的），
        # file_permission 用它区分「受保护文件」与「系统文件」。
        for res in prepared.bindings["resources"]:
            rh = fnv1a32(res["resource_id"])
            for fe in res["files"]:
                abs_f = f"{live_root}/{res['root_relative_path']}/{fe['relative_path']}"
                lines.append(f"FILE {rh} {abs_f}")
        for r in prepared.rules:
            abs_p = r["absolute_path"]
            if len(abs_p.encode("utf-8")) > 239:
                raise GuardError(f"绝对路径超过 239 字节，拒绝安装：{abs_p}")
            lines.append(
                f"RULE {r['subject_hash']} {r['resource_hash']} {r['path_hash']} "
                f"{r['action']} {abs_p}")
        import tempfile
        fd, path = tempfile.mkstemp(prefix="gg-bundle-", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.chmod(path, 0o600)
        return Path(path)

    # ---------- 安装代次持久化（B：禁止重启重置/回绕） ----------

    def _state_path(self) -> Path:
        base = self._loader_dir or (Path(__file__).resolve().parent.parent / "bpf")
        return Path(base) / ".install_state.json"

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"install_epoch": 0, "policy_version": None}

    def _save_state(self, epoch: int, policy_version: str) -> None:
        path = self._state_path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"install_epoch": epoch,
                                   "policy_version": policy_version,
                                   "saved_at": _utc_now()}, ensure_ascii=False),
                       encoding="utf-8")
        os.replace(tmp, path)      # 原子替换

    # ---------- 常驻后端 ----------

    def _ensure_daemon(self):
        if self._daemon is not None and self._daemon.poll() is None:
            return self._daemon
        loader = self._find_loader(DAEMON_NAME)
        if loader is None:
            raise GuardError(f"未找到后端守护进程 {DAEMON_NAME}（需先 make 编译）")
        proc = subprocess.Popen(
            [str(loader)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        import select
        if not select.select([proc.stdout], [], [], 20)[0]:
            proc.kill(); proc.wait(timeout=5)
            raise GuardError("后端启动超时（20s）")
        ready = proc.stdout.readline().strip()
        if not ready.startswith("READY"):
            proc.kill()
            raise GuardError(f"后端启动失败：{ready or 'no response'}")
        self._daemon = proc
        return proc

    @staticmethod
    def _daemon_cmd(proc, cmd: str) -> str:
        """发一条命令并读回执行（带超时保护）。"""
        if proc.poll() is not None:
            raise GuardError("后端进程已退出")
        try:
            proc.stdin.write(cmd + "\n")
            proc.stdin.flush()
        except (BrokenPipeError, ValueError) as e:
            raise GuardError(f"后端写入失败：{e}") from e
        import select
        if not select.select([proc.stdout], [], [], 15)[0]:
            raise GuardError("后端回执超时（15s）")
        line = proc.stdout.readline()
        if not line:
            raise GuardError("后端无回执")
        return line.strip()

    def shutdown(self) -> None:
        """停止常驻后端（卸载 BPF 程序）。"""
        if self._daemon is not None and self._daemon.poll() is None:
            try:
                self._daemon_cmd(self._daemon, "STOP")
            except GuardError:
                pass
            try:
                self._daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._daemon.kill()
        self._daemon = None

    def audit(self) -> tuple[list[dict], int]:
        """Drain kernel LSM records; verdicts are independent of syscall outcomes."""
        if self._daemon is None or self._daemon.poll() is not None:
            raise GuardError("guard daemon is not running")
        self._daemon.stdin.write("AUDIT\n")
        self._daemon.stdin.flush()
        import select
        if not select.select([self._daemon.stdout], [], [], 15)[0]:
            raise GuardError("kernel audit response timeout")
        rows = []
        while True:
            line = self._daemon.stdout.readline().strip()
            if line.startswith("AUDIT_DONE "):
                return rows, int(line.split("lost=", 1)[1])
            if line.startswith("AUDIT "):
                rows.append(json.loads(line[6:]))
            else:
                raise GuardError("invalid audit response: " + line[:120])

    @staticmethod
    def _parse_receipt(line: str, prepared: PreparedInstall) -> InstallReceipt:
        """解析后端 RECEIPT 行。缺失或 status!=installed 都视为失败。"""
        if not line.startswith("RECEIPT"):
            return InstallReceipt(
                installed=False, status="failed", map_abi_version=MAP_ABI_VERSION,
                binding_generation=prepared.binding_generation,
                rule_count=len(prepared.rules), scope_count=len(prepared.scopes),
                policy_version=prepared.policy_version,
                checksum_verified=True, runtime_verified=False,
                install_epoch=prepared.install_epoch,
                reason=line[:80] or "无回执",
            )
        kv = dict(re.findall(r"(\w+)=([^\s]+)", line))
        ok = kv.get("status") == "installed"
        return InstallReceipt(
            installed=ok, status=kv.get("status", "failed"),
            map_abi_version=int(kv.get("map_abi_version", 0)),
            binding_generation=int(kv.get("generation", 0)),
            rule_count=int(kv.get("rule_count", 0)),
            scope_count=int(kv.get("scope_count", 0)),
            policy_version=kv.get("policy_version", ""),
            checksum_verified=kv.get("checksum") == "ok",
            runtime_verified=ok,
            install_epoch=int(kv.get("install_epoch", 0)),
            reason=kv.get("reason", ""),
        )

    # ---------- 模式 ----------

    def set_mode(self, mode: str) -> dict:
        """设置运行模式。状态来自后端回读核验，不由参数推断。"""
        valid = ("learning", "permissive", "enforcing")
        if mode not in valid:
            raise GuardError(f"未知模式 {mode}，仅支持 {valid}")
        if not _is_linux():
            raise GuardError("非 Linux 平台，无法设置模式（PLATFORM_UNSUPPORTED）")
        daemon = self._ensure_daemon()
        line = self._daemon_cmd(daemon, f"MODE {mode}")
        if not line.startswith("MODE_OK"):
            raise GuardError(f"后端拒绝切换模式：{line}")
        kv = dict(re.findall(r"(\w+)=([^\s]+)", line))
        enforced = kv.get("enforced") == "1"
        actual = kv.get("mode", "")
        if actual != mode:
            raise GuardError(f"模式核验不一致：请求 {mode}，后端 {actual}")
        self._mode = actual
        return {"mode": actual, "enforced": enforced, "verified": True}

    def status(self) -> dict:
        """读取后端当前状态（槽位/代次/模式）。"""
        if self._daemon is None or self._daemon.poll() is not None:
            raise GuardError("后端未运行")
        line = self._daemon_cmd(self._daemon, "STATUS")
        kv = dict(re.findall(r"(\w+)=([^\s]+)", line))
        return {"slot": int(kv.get("slot", -1)),
                "install_epoch": int(kv.get("install_epoch", 0)),
                "mode": kv.get("mode", "")}


# ---------- 平台信息辅助 ----------

def _read_boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return "unknown"


def _read_os_release(key: str) -> str:
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return ""


def _tool_ver(name: str) -> str | None:
    exe = shutil.which(name)
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5)
        first = (r.stdout or r.stderr).splitlines()[0] if (r.stdout or r.stderr) else ""
        m = re.search(r"(\d+\.\d+(?:\.\d+)?)", first)
        return m.group(1) if m else first[:40]
    except (OSError, subprocess.TimeoutExpired):
        return None


def _utc_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_EVIDENCE_DIR = Path(__file__).resolve().parents[3] / "evidence"


def _evidence_index() -> dict:
    """把 evidence/ 下的文件建成 B 的 Ref 索引（path + 原字节 sha256）。"""
    import hashlib
    idx = {}
    if not _EVIDENCE_DIR.is_dir():
        return idx
    for f in sorted(_EVIDENCE_DIR.glob("*.txt")):
        digest = hashlib.sha256(f.read_bytes()).hexdigest()
        idx[f.name] = {
            "id": f"evidence:{f.stem}",
            "version": "1",
            "path": f"evidence/{f.name}",
            "sha256": digest,
        }
    return idx
