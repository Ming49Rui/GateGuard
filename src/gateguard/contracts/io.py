"""Read-only local packages. Never resolve a Linux target path on Windows."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from .schema import ContractError, _valid_format
from .models import checked


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(data: Any) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def strict_json(data: bytes, location: str) -> Any:
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError(f"duplicate JSON key: {key}")
            out[key] = value
        return out

    def number(text):
        value = float(text)
        if not math.isfinite(value):
            raise ValueError("non-finite JSON number")
        return value

    def constant(text):
        raise ValueError(f"invalid JSON constant: {text}")

    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_float=number, parse_constant=constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ContractError("DATA_INVALID", str(exc), location) from exc


class Package:
    """Cache verified bytes so a later JSON read uses the bytes that were hashed."""

    def __init__(self, root: Path):
        self.root = Path(root).absolute()
        if not self.root.is_dir():
            raise ContractError("DATA_INVALID", "package directory missing", str(root))
        self.cache: dict[str, bytes] = {}
        self.verified: dict[str, str] = {}
        self.parsed_paths: set[str] = set()

    def path(self, relative: str) -> Path:
        if not isinstance(relative, str) or not _valid_format("package_path", relative):
            raise ContractError("DATA_INVALID", "unsafe package path", str(relative))
        candidate = self.root
        for part in relative.split("/"):
            candidate = candidate / part
            if candidate.exists():
                stat = candidate.lstat()
                if candidate.is_symlink() or getattr(stat, "st_file_attributes", 0) & 0x400:
                    raise ContractError("DATA_INVALID", "package link/reparse point is forbidden", relative)
        if not candidate.resolve().is_relative_to(self.root.resolve()):
            raise ContractError("DATA_INVALID", "package path escapes root", relative)
        return candidate

    def read(self, relative: str) -> bytes:
        if relative not in self.cache:
            try:
                self.cache[relative] = self.path(relative).read_bytes()
            except OSError as exc:
                raise ContractError("DATA_INVALID", "cannot read package file", relative) from exc
        return self.cache[relative]

    def json(self, relative: str, model: str | None = None):
        self.parsed_paths.add(relative)
        value = strict_json(self.read(relative), relative)
        return checked(model, value, relative) if model else value

    def jsonl(self, relative: str, model: str):
        self.parsed_paths.add(relative)
        rows = []
        for line, raw in enumerate(self.read(relative).splitlines(), 1):
            if not raw.strip():
                raise ContractError("DATA_INVALID", "blank JSONL line", f"{relative}:{line}")
            rows.append(checked(model, strict_json(raw, f"{relative}:{line}"), f"{relative}:{line}"))
        return rows

    def reference(self, reference: dict, prefix: str = "") -> str:
        checked("Ref", reference)
        path = f"{prefix}/{reference['path']}" if prefix else reference["path"]
        if digest(self.read(path)) != reference["sha256"]:
            raise ContractError("DATA_INVALID", "reference checksum mismatch", path)
        return path

    def checksums(self, prefix: str = "") -> None:
        name = f"{prefix}/checksums.sha256" if prefix else "checksums.sha256"
        try:
            lines = self.read(name).decode("utf-8").splitlines()
        except UnicodeError as exc:
            raise ContractError("DATA_INVALID", "checksum file is not UTF-8", name) from exc
        listed: set[str] = set()
        for line in lines:
            match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
            if not match:
                raise ContractError("DATA_INVALID", "invalid checksum line", name)
            value, relative = match.groups()
            full = f"{prefix}/{relative}" if prefix else relative
            self.path(full)
            if relative == "checksums.sha256" or relative.casefold() in listed:
                raise ContractError("DATA_INVALID", "duplicate/self checksum entry", full)
            listed.add(relative.casefold())
            if digest(self.read(full)) != value:
                raise ContractError("DATA_INVALID", "payload checksum mismatch", full)
            self.verified[full] = value
        directory = self.path(prefix) if prefix else self.root
        actual = set()
        for item in directory.rglob("*"):
            relative = item.relative_to(directory).as_posix()
            self.path(f"{prefix}/{relative}" if prefix else relative)
            if item.is_file() and relative != "checksums.sha256":
                if relative.casefold() in actual:
                    raise ContractError("DATA_INVALID", "case-colliding payload names are not portable", relative)
                actual.add(relative.casefold())
        if actual != listed:
            raise ContractError("DATA_INVALID", "checksum coverage differs from package files", name,
                                missing=sorted(actual - listed), extra=sorted(listed - actual))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json_bytes(value))


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join((json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n").encode("utf-8") for row in rows))
