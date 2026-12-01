"""A 板块：Collector（真实访问采集，阶段 2）。

只采集登记目标 cgroup 内进程的文件动作，返回结果，
报告丢失/未知/未关联。emit 不阻塞内核裁决。
"""
from .collector import Collector, CollectorStats, CollectorError, classify_open_intent

__all__ = ["Collector", "CollectorStats", "CollectorError", "classify_open_intent"]
