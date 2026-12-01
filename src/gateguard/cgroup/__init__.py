"""A 板块：cgroup v2 进程控制原语（阶段 4）。

freeze / thaw / terminate，拒绝根组与自身组，超时报错不降级。
"""
from .freeze import Cgroup, CgroupError

__all__ = ["Cgroup", "CgroupError"]
