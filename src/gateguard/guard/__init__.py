"""A 板块：Guard（内核限制）。

prepare_install 只做数据校验与编译，不声称已安装；
install 调用真实后端，状态来自后端回执；set_mode 未实现则明确报不支持。
"""
from .guard import (
    Guard, GuardError, InstallReceipt, PreparedInstall,
    MAP_ABI_VERSION, CONTRACT_VERSION, fnv1a32,
)

__all__ = [
    "Guard", "GuardError", "InstallReceipt", "PreparedInstall",
    "MAP_ABI_VERSION", "CONTRACT_VERSION", "fnv1a32",
]
