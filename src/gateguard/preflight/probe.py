"""真实能力探测：BTF / BPF LSM / cgroup v2 / 内核 BPF 配置。

对应 A 任务拆解「阶段 1.1」。每项用真实系统状态判定，不猜测。
结果三态：supported / unsupported / unverified。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def _has(path: str) -> bool:
    return Path(path).exists()


def _read(path: str) -> str:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def _cmd(args) -> tuple[bool, str]:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=10)
        return r.returncode == 0, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired):
        return False, ""


def _tri(state: bool, checked: bool) -> str:
    """checked=False 表示没测到，返回 unverified。"""
    if not checked:
        return "unverified"
    return "supported" if state else "unsupported"


def probe_capabilities() -> dict:
    """逐项实测，返回 Capabilities 字典。"""
    caps: dict = {}

    # 1. 内核版本
    uname = _read("/proc/sys/kernel/osrelease")
    caps["kernel_version"] = uname or "unknown"

    # 2. BTF
    caps["btf"] = _tri(_has("/sys/kernel/btf/vmlinux"), True)

    # 3. BPF LSM：从 /sys/kernel/security/lsm 读 LSM 列表，看是否含 bpf
    lsm = _read("/sys/kernel/security/lsm")
    if lsm:
        caps["bpf_lsm"] = _tri("bpf" in lsm.split(","), True)
        caps["lsm_list"] = lsm
    else:
        caps["bpf_lsm"] = "unverified"
        caps["lsm_list"] = ""

    # 4. cgroup v2：/sys/fs/cgroup 是否 cgroup2fs
    caps["cgroup_v2"] = _tri(_has("/sys/fs/cgroup/cgroup.controllers"), True)

    # 5. 内核 BPF 配置（CONFIG_BPF_SYSCALL / BPF_JIT / DEBUG_INFO_BTF / BPF_LSM）
    configs = {}
    boot_config = _read("/boot/config-" + uname) if uname else ""
    if boot_config:
        for k in ("CONFIG_BPF_SYSCALL", "CONFIG_BPF_JIT", "CONFIG_DEBUG_INFO_BTF", "CONFIG_BPF_LSM"):
            configs[k] = _read_config_flag(boot_config, k)
    else:
        # 回退：/proc/config.gz 或 /sys 探测
        configs = _probe_config_via_sysfs()
    caps["kernel_config"] = configs

    # 6. 工具链
    for tool in ("clang", "bpftool", "gcc"):
        ok, ver = _cmd([tool, "--version"])
        caps[f"tool_{tool}"] = "supported" if ok else "unsupported"

    # 7. libbpf 头文件
    caps["libbpf_headers"] = _tri(
        _has("/usr/include/bpf/libbpf.h") or _has("/usr/include/bpf/bpf_helpers.h"),
        True,
    )

    # 8. unprivileged_bpf_disabled（0=允许非特权，2=需 root）
    caps["unprivileged_bpf_disabled"] = _read("/proc/sys/kernel/unprivileged_bpf_disabled") or "unknown"

    return caps


def _read_config_flag(boot_config: str, flag: str) -> str:
    for line in boot_config.splitlines():
        if line.startswith(flag + "="):
            return line.split("=", 1)[1]
    return "unset"


def _probe_config_via_sysfs() -> dict:
    """无 boot config 时，用运行时特征近似判断（标 unverified 到不能再实测为止）。"""
    out = {}
    out["CONFIG_BPF_SYSCALL"] = "y" if _has("/proc/sys/kernel/unprivileged_bpf_disabled") else "unknown"
    out["CONFIG_BPF_JIT"] = "y" if _has("/proc/sys/net/core/bpf_jit_enable") else "unknown"
    out["CONFIG_DEBUG_INFO_BTF"] = "y" if _has("/sys/kernel/btf/vmlinux") else "unknown"
    out["CONFIG_BPF_LSM"] = "y" if "bpf" in _read("/sys/kernel/security/lsm").split(",") else "unknown"
    return out


if __name__ == "__main__":
    import json
    print(json.dumps(probe_capabilities(), indent=2, ensure_ascii=False))
