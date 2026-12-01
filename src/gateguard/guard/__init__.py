"""A 板块：Guard（内核限制）。

提供 capabilities / install / set_mode，通过 BPF LSM 实施访问控制。
decision.py 是 B 的离线裁决，本包不修改它。
"""
from .guard import Guard, GuardError, InstallReceipt, fnv1a32

__all__ = ["Guard", "GuardError", "InstallReceipt", "fnv1a32"]
