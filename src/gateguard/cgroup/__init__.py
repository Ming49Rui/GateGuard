"""A 板块：cgroup 进程控制原语（freeze / thaw / terminate）。

为 C 的恢复流程提供底层能力：冻结、解冻、受控终止。
不实现恢复状态机（那是 C 的职责），只提供无状态的原语。
"""
from .freeze import Cgroup

__all__ = ["Cgroup"]
