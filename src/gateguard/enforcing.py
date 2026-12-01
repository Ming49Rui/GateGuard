"""C-side adapter from an approved Profile to A's Guard installation.

This module does not compile policy itself.  It only:
  * validates and serializes the three B inputs with the canonical writer;
  * asks B's ``Policy.compile`` for a PolicyBundle;
  * asks A's ``Guard`` to prepare/install it and set enforcing mode.

No fixture bundle, invented capability or synthetic binding is accepted here.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import json

from .contracts import ContractError, checked
from .contracts.io import write_json
from .guard import Guard
from .policy import Policy


def _load(path: str | Path, label: str) -> dict[str, Any]:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise ContractError("PRECONDITION_FAILED", f"{label} not found: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContractError("DATA_INVALID", f"{label} is not JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError("DATA_INVALID", f"{label} must be a JSON object")
    return value


@dataclass
class CompiledPolicy:
    profile: dict[str, Any]
    capabilities: dict[str, Any]
    bindings: dict[str, Any]
    bundle: dict[str, Any]
    out_dir: Path

    def summary(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle.get("bundle_id"),
            "policy_version": self.bundle.get("policy_version"),
            "service_id": self.bundle.get("service_id"),
            "instance_id": self.bundle.get("instance_id"),
            "binding_id": self.bundle.get("binding_id"),
            "binding_generation": self.bundle.get("binding_generation"),
            "rule_count": len(self.bundle.get("rules") or []),
            "out_dir": str(self.out_dir),
        }


class GuardAdapter:
    """Single, explicit path: B compile -> A prepare/install -> A mode."""

    def __init__(self, guard: Guard | None = None):
        self.guard = guard or Guard()

    def compile(
        self,
        profile_path: str | Path,
        capabilities_path: str | Path,
        bindings_path: str | Path,
        out_dir: str | Path,
    ) -> CompiledPolicy:
        profile = checked("Profile", _load(profile_path, "profile"))
        capabilities = checked("Capabilities", _load(capabilities_path, "capabilities"))
        bindings = checked("Bindings", _load(bindings_path, "bindings"))

        bundle = Policy.compile(profile, capabilities, bindings)
        bundle_dict = bundle.to_dict()

        out = Path(out_dir).expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        # B's refs hash json_bytes(); write_json uses the same canonical bytes.
        write_json(out / "profile.json", profile)
        write_json(out / "capabilities.json", capabilities)
        write_json(out / "bindings.json", bindings)
        write_json(out / "bundle.json", bundle_dict)
        return CompiledPolicy(profile, capabilities, bindings, bundle_dict, out)

    def install(self, compiled: CompiledPolicy, mode: str = "enforcing") -> dict[str, Any]:
        prepared = self.guard.prepare_install(
            compiled.bundle, compiled.bindings, compiled.capabilities
        )
        receipt = self.guard.install(prepared)
        if not receipt.installed:
            from .guard import GuardError
            raise GuardError(f"Kernel installation failed: {receipt.reason}")
        mode_result = self.guard.set_mode(mode)
        return {
            "installed": receipt.installed,
            "status": receipt.status,
            "reason": receipt.reason,
            "map_abi_version": receipt.map_abi_version,
            "binding_generation": receipt.binding_generation,
            "rule_count": receipt.rule_count,
            "scope_count": receipt.scope_count,
            "policy_version": receipt.policy_version,
            "checksum_verified": receipt.checksum_verified,
            "runtime_verified": receipt.runtime_verified,
            "install_epoch": receipt.install_epoch,
            "mode": mode_result,
            "bundle": compiled.summary(),
        }

    def compile_and_install(
        self,
        profile_path: str | Path,
        capabilities_path: str | Path,
        bindings_path: str | Path,
        out_dir: str | Path,
        *,
        install: bool = True,
        mode: str = "enforcing",
    ) -> dict[str, Any]:
        compiled = self.compile(profile_path, capabilities_path, bindings_path, out_dir)
        result: dict[str, Any] = {"compiled": compiled.summary()}
        if install:
            result["install"] = self.install(compiled, mode=mode)
        return result


def install_from_artifacts(
    bundle_path: str | Path,
    capabilities_path: str | Path,
    bindings_path: str | Path,
    *,
    mode: str = "enforcing",
    guard: Guard | None = None,
) -> dict[str, Any]:
    """Install using a caller-owned long-lived Guard; caller must shut it down."""
    if guard is None:
        raise ContractError("PRECONDITION_FAILED", "Pass a long-lived Guard owner; a temporary owner would immediately unload protection")
    bundle = checked("PolicyBundle", _load(bundle_path, "bundle"))
    capabilities = checked("Capabilities", _load(capabilities_path, "capabilities"))
    bindings = checked("Bindings", _load(bindings_path, "bindings"))
    prepared = guard.prepare_install(bundle, bindings, capabilities)
    receipt = guard.install(prepared)
    if not receipt.installed:
        from .guard import GuardError
        raise GuardError(f"Kernel installation failed: {receipt.reason}")
    mode_result = guard.set_mode(mode)
    return {
        "installed": receipt.installed,
        "status": receipt.status,
        "reason": receipt.reason,
        "install_epoch": receipt.install_epoch,
        "mode": mode_result,
    }
