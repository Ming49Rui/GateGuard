#!/usr/bin/env python3
"""Register a real TargetSpec from an already-running collector process.

This script does NOT create a cgroup or launch the collector.  It:
- reads /proc/<pid>/cgroup;
- obtains the cgroup id with name_to_handle_at() (not stat st_ino);
- verifies the cgroup path;
- writes a TargetSpec with evidence_kind=real.

Requires Linux and usually root/CAP_DAC_READ_SEARCH for name_to_handle_at.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import sys
from pathlib import Path

CGROUP_ROOT = "/sys/fs/cgroup"
AT_FDCWD = -100
SYS_NAME_TO_HANDLE_AT = {"x86_64": 303, "amd64": 303, "aarch64": 264}


class FileHandle(ctypes.Structure):
    _fields_ = [
        ("handle_bytes", ctypes.c_uint),
        ("handle_type", ctypes.c_int),
        ("f_handle", ctypes.c_ubyte * 128),
    ]


def read_proc_cgroup(pid: int) -> str:
    path = Path(f"/proc/{pid}/cgroup")
    if not path.is_file():
        raise SystemExit(f"pid not found: {pid}")
    for line in path.read_text(encoding="utf-8").splitlines():
        # cgroup v2: 0::/path
        if line.startswith("0::"):
            return line[3:].strip()
    raise SystemExit(f"not a cgroup v2 process: {pid}")


def cgroup_id(path: Path) -> int:
    machine = platform.machine().lower()
    number = SYS_NAME_TO_HANDLE_AT.get(machine)
    if number is None:
        raise SystemExit(f"name_to_handle_at syscall number unknown for {machine}")
    libc = ctypes.CDLL(None, use_errno=True)
    handle = FileHandle()
    handle.handle_bytes = ctypes.sizeof(handle.f_handle)
    handle.handle_type = 0
    mount_id = ctypes.c_int()
    rc = libc.syscall(
        ctypes.c_long(number),
        ctypes.c_int(AT_FDCWD),
        ctypes.c_char_p(os.fsencode(path)),
        ctypes.byref(handle),
        ctypes.byref(mount_id),
        ctypes.c_int(0),
    )
    if rc != 0:
        errno = ctypes.get_errno()
        raise SystemExit(f"name_to_handle_at({path}) failed: {os.strerror(errno)} (try sudo)")
    # kernfs ID is u64; truncating to u32 can silently target the wrong group.
    if handle.handle_bytes < 8:
        raise SystemExit("kernfs handle does not contain a full 64-bit cgroup ID")
    return int.from_bytes(bytes(handle.f_handle[:8]), sys.byteorder)


def main() -> int:
    parser = argparse.ArgumentParser(description="Register a real GateGuard TargetSpec")
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--live-root", required=True)
    parser.add_argument("--launcher", required=True)
    parser.add_argument("--service-id", default="collector")
    parser.add_argument("--cgroup-path", help="expected cgroup v2 path; default from /proc/<pid>/cgroup")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    if platform.system() != "Linux":
        raise SystemExit("register_target.py is Linux-only")

    relative = args.cgroup_path or read_proc_cgroup(args.pid)
    if not relative.startswith("/"):
        raise SystemExit(f"cgroup path must be absolute: {relative}")
    actual = read_proc_cgroup(args.pid)
    if actual != relative:
        raise SystemExit(f"pid {args.pid} is in {actual}, not {relative}")

    fs_path = Path(CGROUP_ROOT) / relative.lstrip("/")
    if not fs_path.is_dir():
        raise SystemExit(f"cgroup path does not exist: {fs_path}")

    cid = cgroup_id(fs_path)
    target = {
        "service_id": args.service_id,
        "instance_id": args.instance_id,
        "cgroup_path": str(fs_path),
        "cgroup_id": cid,
        "pid": args.pid,
        "launch_info": {
            "launcher": args.launcher,
            "live_root": str(Path(args.live_root).resolve()),
            "evidence_kind": "real",
        },
    }

    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from gateguard.contracts import TargetSpec

        TargetSpec.from_dict(target)
    except ImportError:
        pass  # B's contracts are optional for this helper

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(target, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(target, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
