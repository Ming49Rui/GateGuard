"""cgroup v2 进程控制原语。

对应 A 任务拆解「阶段 4」：
  - freeze(target, timeout_s)：写 cgroup.freeze，等 frozen=1。
  - thaw(target)：写 cgroup.freeze 为 0，解冻。
  - terminate(target, timeout_s)：写 cgroup.kill（或回退 SIGKILL），等 populated=0。

约束：
  - 拒绝根组（cgroup 根路径）。
  - 拒绝守护进程所在组（调用方传入受保护组路径，避免冻结自己）。
  - 超时返回失败，不静默降级。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path


class CgroupError(RuntimeError):
    """cgroup 操作失败。"""


@dataclass(frozen=True)
class Cgroup:
    """目标 cgroup 的路径句柄（cgroup v2 挂载点下的相对路径）。"""

    path: str  # 相对 cgroup2 根的路径，如 "user.slice/.../collector.scope"

    FS_ROOT = "/sys/fs/cgroup"  # cgroup v2 统一挂载点

    def _fs_path(self) -> Path:
        p = Path(self.FS_ROOT) / self.path.lstrip("/")
        if not p.exists():
            raise CgroupError(f"cgroup 不存在: {p}")
        return p

    @staticmethod
    def _read(file: Path) -> str:
        return file.read_text().strip()

    @staticmethod
    def _write(file: Path, value: str) -> None:
        file.write_text(value)

    def _wait(self, pred, timeout_s: float, what: str) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if pred():
                return True
            time.sleep(0.05)
        raise CgroupError(f"超时({timeout_s}s): {what} 未在期限内完成")

    def _norm(self) -> str:
        """规范化为相对 cgroup2 根的路径（无首尾斜杠）。"""
        return "/".join(p for p in self.path.split("/") if p)

    def _own_path(self) -> str:
        """当前进程所在 cgroup 的相对路径（cgroup v2 格式 0::<path>）。"""
        for line in Path("/proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::"):
                return line[3:].strip("/")
        return ""

    def _guard_self(self) -> None:
        """拒绝根组；拒绝与当前进程同组（避免冻结自己）。

        用规范化后的**精确相等**比较，而不是字符串后缀匹配：
        后缀匹配会把「自身组的路径后缀」误判成自身（如 own=A/B、目标=B），
        也会把「同名前缀的兄弟组」判错。精确比较只拦真正的自身组，
        自身组的**子组**仍然可以操作（那才是正常用法）。
        """
        me = self._norm()
        if me == "":
            raise CgroupError("拒绝操作根 cgroup")
        if me == self._own_path():
            raise CgroupError(f"拒绝操作当前进程所在组: {self.path}")

    def freeze(self, timeout_s: float = 5.0) -> bool:
        """冻结：写 cgroup.freeze=1，等 cgroup.events 的 frozen=1。"""
        self._guard_self()
        fs = self._fs_path()
        self._write(fs / "cgroup.freeze", "1")
        self._wait(
            lambda: self._read(fs / "cgroup.events").find("frozen 1") >= 0,
            timeout_s, "冻结",
        )
        return True

    def thaw(self, timeout_s: float = 5.0) -> bool:
        """解冻：写 cgroup.freeze=0。"""
        fs = self._fs_path()
        self._write(fs / "cgroup.freeze", "0")
        self._wait(
            lambda: self._read(fs / "cgroup.events").find("frozen 0") >= 0,
            timeout_s, "解冻",
        )
        return True

    def terminate(self, timeout_s: float = 10.0) -> bool:
        """受控终止：优先 cgroup.kill，回退 SIGKILL，等 populated=0。"""
        self._guard_self()
        fs = self._fs_path()
        # cgroup.kill 是 cgroup v2 提供的原子 kill（内核 5.14+）
        kill_file = fs / "cgroup.kill"
        if kill_file.exists():
            self._write(kill_file, "1")
        else:
            # 回退：读 cgroup.procs 逐个 SIGKILL
            procs = (fs / "cgroup.procs").read_text().split()
            for pid in procs:
                try:
                    os.kill(int(pid), 9)
                except (ProcessLookupError, ValueError):
                    pass
        self._wait(
            lambda: self._read(fs / "cgroup.events").find("populated 0") >= 0,
            timeout_s, "终止",
        )
        return True
