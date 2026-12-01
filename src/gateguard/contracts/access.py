"""Pure POSIX lexical ranges, never Linux object identity verification."""

from .schema import ContractError, _valid_format


def matches(item: dict, relative: str) -> bool:
    if not _valid_format("relative", relative):
        raise ContractError("DATA_INVALID", "invalid relative Linux path", relative)
    base = item["relative_path"]
    if item["match"] == "exact":
        return base == relative
    base_parts = [] if base == "." else base.split("/")
    parts = [] if relative == "." else relative.split("/")
    if parts[:len(base_parts)] != base_parts:
        return False
    depth = len(parts) - len(base_parts)
    return 0 <= depth <= item["max_depth"] and (item["recursive"] or depth <= 1)


def constraint_permission(constraints: dict, subject: str, resource: str, relative: str, action: str) -> tuple[bool, list[str]]:
    if {"subject_id": subject, "resource_id": resource} not in constraints["scope"]:
        return False, []
    found = [b for b in constraints["boundaries"] if b["subject_id"] == subject
             and b["resource_id"] == resource and matches(b, relative)]
    if any(action in b["forbidden_actions"] for b in found):
        return False, [b["boundary_id"] for b in found if action in b["forbidden_actions"]]
    allowed = [b["boundary_id"] for b in found if action in b["allowed_actions"]]
    return bool(allowed), sorted(allowed)
