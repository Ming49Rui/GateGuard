"""Live identity checks immediately before touching kernel policy maps."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys


def cgroup_id(path):
    class Handle(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("kind", ctypes.c_int), ("data", ctypes.c_ubyte * 128)]
    handle = Handle(); handle.size = 128; mount = ctypes.c_int()
    libc = ctypes.CDLL(None, use_errno=True)
    rc = libc.name_to_handle_at(-100, os.fsencode(path), ctypes.byref(handle), ctypes.byref(mount), 0)
    if rc or handle.size < 8:
        raise RuntimeError("Cannot resolve full 64-bit cgroup identity")
    return int.from_bytes(bytes(handle.data[:8]), sys.byteorder)


def validate_live_bindings(bindings):
    if Path("/proc/sys/kernel/random/boot_id").read_text().strip() != bindings["host_boot_id"]:
        raise RuntimeError("Bindings belong to a different host boot")
    target = bindings["target"]
    cg = Path(target["cgroup_path"])
    cg_root = Path("/sys/fs/cgroup")
    if cg == cg_root or not cg.is_relative_to(cg_root) or cg.resolve() != cg:
        raise RuntimeError("Target must be an explicit non-root cgroup below /sys/fs/cgroup")
    if cgroup_id(cg) != target["cgroup_id"]:
        raise RuntimeError("Live cgroup ID differs from registration")
    pid = target.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        raise RuntimeError("A live registered worker PID is required")
    actual_cg = next((line[3:] for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines() if line.startswith("0::")), None)
    if actual_cg != "/" + cg.relative_to(cg_root).as_posix():
        raise RuntimeError("Registered worker is no longer in the target cgroup")
    own_cg = next((line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::")), None)
    if actual_cg == own_cg:
        raise RuntimeError("Guard supervisor must be outside the business cgroup")
    root = Path(bindings["mount"]["live_root"])
    if root.resolve() != root:
        raise RuntimeError("Live root must be a resolved path without symlinks")
    mount = json.loads(subprocess.run(["findmnt", "-J", "-T", str(root), "-o", "ID,FSTYPE"],
        check=True, capture_output=True, text=True, timeout=5).stdout)["filesystems"][0]
    if mount["fstype"] != "btrfs" or int(mount["id"]) != bindings["mount"]["mount_id"]:
        raise RuntimeError("Live mount identity differs from registration")
    subvol = int(subprocess.run(["btrfs", "inspect-internal", "rootid", str(root)],
        check=True, capture_output=True, text=True, timeout=5).stdout.strip())
    if subvol != bindings["mount"]["btrfs_subvol_id"]:
        raise RuntimeError("Live subvolume differs from registration")
    for resource in bindings["resources"]:
        paths = [(root / resource["root_relative_path"], resource["object"])]
        paths.extend((root / resource["root_relative_path"] / f["relative_path"], f["object"]) for f in resource["files"])
        for path, expected in paths:
            if path.resolve() != path or not path.is_relative_to(root):
                raise RuntimeError("Resource path contains a symlink or escapes live root")
            st = path.stat()
            if (st.st_ino, os.major(st.st_dev), os.minor(st.st_dev)) != (expected["inode"], expected["device_major"], expected["device_minor"]):
                raise RuntimeError("Live file object changed after registration: " + str(path))
