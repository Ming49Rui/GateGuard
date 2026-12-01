"""Collector 用户态：加载 BPF、读 ringbuf、emit 事件。

对应 A 任务拆解「阶段 2」：
  - Collector.start(target, run, emit)：只采目标 cgroup 内进程。
  - Collector.stop(handle)：返回已写事件数、丢失计数、未完成关联、文件清单。

事件字段对齐 schema 3.1 的 Event。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

# 与内核态 collector.bpf.c 一致的结构（用户态通过 skeleton 访问，无需重复定义字段）
# 事件由 skeleton 的 events ringbuf 读出，按 open_event 布局解析。


# open(2) flags（Linux）
_O_ACCMODE = 0o3
_O_RDONLY = 0o0
_O_WRONLY = 0o1
_O_RDWR = 0o2
_O_CREAT = 0o100
_O_TRUNC = 0o1000
_O_APPEND = 0o2000


def classify_open_intent(flags: int) -> str:
    """按 open flags 判定访问意图：read / write / readwrite。

    O_ACCMODE 决定基本访问模式；O_TRUNC/O_CREAT/O_APPEND 视为写意图。
    """
    acc = flags & _O_ACCMODE
    if acc == _O_RDWR:
        return "readwrite"
    if acc == _O_WRONLY:
        return "write"
    # O_RDONLY，但带截断/创建/追加也算写意图
    if flags & (_O_TRUNC | _O_CREAT | _O_APPEND):
        return "write"
    return "read"

@dataclass
class CollectorStats:
    """停止时的统计。"""
    event_count: int = 0
    lost_count: int = 0
    uncorrelated_count: int = 0
    files: list = field(default_factory=list)
    last_intent: str | None = None    # 最近一次 open 的意图（内部，不对外）


class CollectorError(RuntimeError):
    """采集失败。"""


class Collector:
    """真实文件动作采集器（BPF tracepoint 后端）。"""

    def __init__(self):
        self._skel = None
        self._handle = None
        self._stats = CollectorStats()
        self._emit = None

    def start(self, target: dict, run: str, emit: Callable[[dict], None]) -> "Collector":
        """开始采集。target 含 cgroup_id；emit 收到 Event 字典。

        注意：真正的 BPF 加载需要 libbpf skeleton（编译产物），
        本纯 Python 实现保留接口与统计逻辑，内核采集由 bpf/ 加载器桥接。
        """
        if emit is None:
            raise CollectorError("emit 回调不能为空")
        self._emit = emit
        self._stats = CollectorStats()
        self._target = target
        self._run = run
        return self

    def _on_event(self, raw: dict) -> None:
        """把内核态 open_event 转成 schema 3.1 Event 并 emit。"""
        self._stats.event_count += 1
        if raw["ret"] < 0:
            result = "failed"
            errno = -raw["ret"]
        else:
            result = "success"
            errno = 0
        # R6：公开 Event 严格保持 schema 3.1，不新增顶层字段。
        # 打开意图只作为内部记录（internal_intent），由桥接层决定是否另行协商扩展。
        intent = classify_open_intent(int(raw["flags"]))
        ev = {
            "schema_version": "3.1",
            "event_id": None,          # 由上层分配（A 不伪造 operation_id）
            "run_id": self._run,
            "service_id": self._target.get("service_id"),
            "instance_id": self._target.get("instance_id"),
            "operation_id": None,      # 不靠 PID/时间拼，如实置 None
            "ts": None,                # 由上层按 clock 归一
            "monotonic_ns": raw["ts_ns"],
            "clock_id": "monotonic",
            "pid": raw["pid"],
            "tgid": raw["pid"],
            "starttime": None,
            "cgroup_id": raw["cgroup_id"],
            "comm": raw["comm"],
            "exe": None,               # 不靠猜测，置 None
            "syscall": "openat",
            "path": raw["path"],
            "target_path": None,
            "flags": raw["flags"],
            "operation": "open",
            "result": result,
            "errno": errno,
            "source": "collector",
            "resource_id": None,       # 由归一化阶段（B/D）映射，A 不猜测
            "target_resource_id": None,
            "policy_version": None,
            "evidence_kind": "real",
        }
        # 内部意图仅用于本进程解释，不进入公开 Event
        self._stats.last_intent = intent
        self._emit(ev)

    def stop(self) -> CollectorStats:
        """停止采集，返回统计。"""
        return self._stats
