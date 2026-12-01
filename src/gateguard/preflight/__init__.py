"""A 板块：真实能力探测（preflight）。

不靠版本号推断能力，逐项实测，返回 supported/unsupported/unverified 三态。
"""
from .probe import probe_capabilities

__all__ = ["probe_capabilities"]
