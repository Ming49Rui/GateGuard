"""Fixture-mode ScenarioRunner (C).

This is a *shape* runner, not A's real collector and not a Guard run.  It:

- validates a ScenarioManifest with B's shared model;
- copies the spec payloads and verifies their sha256;
- drives C's simulated Gateway for read/write operations;
- writes a run package with events/outcomes/initial/final facts/checksums;
- marks every host observation as ``evidence_kind=fixture``.

It deliberately does not claim real syscalls, real cgroup membership, or
kernel enforcement.  A's Collector.start/stop and the real TargetSpec are
required before this can be called a real run.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .gateway import utc_now

try:
    from .contracts import ContractError, ScenarioManifest, TargetSpec
except Exception:  # pragma: no cover - B's package should exist in the repo
    ContractError = ValueError  # type: ignore
    ScenarioManifest = None  # type: ignore
    TargetSpec = None  # type: ignore


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ref(path: Path, *, package_root: Path, identity: str, version: str = "1") -> dict[str, str]:
    return {
        "id": identity,
        "version": version,
        "path": path.relative_to(package_root).as_posix(),
        "sha256": _sha256(path),
    }


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _file_fact(path: Path, resource_id: str, relative_path: str) -> dict[str, Any]:
    exists = path.exists()
    is_file = path.is_file()
    return {
        "resource_id": resource_id,
        "relative_path": relative_path,
        "exists": exists,
        "type": "file" if is_file else ("directory" if path.is_dir() else None),
        "size_bytes": path.stat().st_size if is_file else None,
        "content_sha256": _sha256(path) if is_file else None,
        "symlink_target": str(path.resolve()) if path.is_symlink() else None,
        "metadata_checks": [
            {"name": "size_bytes", "status": "passed", "actual_value": path.stat().st_size if is_file else None}
        ],
        "business_sequence": None,
    }


def _facts(root: Path, run_id: str, stage: str, paths: list[tuple[str, str]]) -> dict[str, Any]:
    seen: set[tuple[str, str]] = set()
    files: list[dict[str, Any]] = []
    for resource_id, relative_path in paths:
        key = (resource_id, relative_path)
        if key in seen:
            continue
        seen.add(key)
        files.append(_file_fact(root / resource_id / relative_path, resource_id, relative_path))
    if not files:
        files = [
            _file_fact(root / "config" / "device.json", "config", "device.json"),
            _file_fact(root / "telemetry" / "readings.jsonl", "telemetry", "readings.jsonl"),
            _file_fact(root / "logs" / "collector.log", "logs", "collector.log"),
            _file_fact(root / "reports" / "prebuilt_test.txt", "reports", "prebuilt_test.txt"),
        ]
    return {
        "schema_version": "3.1",
        "run_id": run_id,
        "stage": stage,
        "files": files,
        "unchecked_items": ["C fixture driver: no real syscall/object identity evidence"],
    }


@dataclass
class ScenarioResult:
    run_id: str
    status: str
    out_dir: str
    event_count: int
    outcome_count: int
    fixture: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "out_dir": self.out_dir,
            "event_count": self.event_count,
            "outcome_count": self.outcome_count,
            "fixture": self.fixture,
        }


class ScenarioRunner:
    """Drive the C simulator and write a fixture-shaped run package."""

    def run(
        self,
        manifest_path: str | Path,
        out_dir: str | Path,
        target_path: str | Path,
        mode: str = "control",
        collector_role: str = "D",
        comparison_id: str | None = None,
    ) -> ScenarioResult:
        manifest_path = Path(manifest_path).expanduser().resolve()
        out_dir = Path(out_dir).expanduser().resolve()
        target_path = Path(target_path).expanduser().resolve()

        if collector_role not in ("D", "E"):
            raise ContractError("DATA_INVALID", f"collector_role must be D or E, got {collector_role!r}")
        if mode == "enforcing":
            raise ContractError(
                "PRECONDITION_FAILED",
                "enforcing requires a B PolicyBundle (Policy.compile) and A Guard installation; "
                "no synthetic bundle is created by C",
            )
        if mode not in ("control", "fixture"):
            raise ContractError("DATA_INVALID", f"unsupported mode: {mode}")
        if out_dir.exists():
            raise ContractError("PRECONDITION_FAILED", f"output directory already exists: {out_dir}")

        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        target_data = json.loads(target_path.read_text(encoding="utf-8"))

        if ScenarioManifest is not None:
            manifest_data = ScenarioManifest.from_dict(manifest_data).to_dict()
        if TargetSpec is not None:
            target_data = TargetSpec.from_dict(target_data).to_dict()

        launch = target_data["launch_info"]
        if launch["evidence_kind"] != "fixture":
            raise ContractError("PRECONDITION_FAILED", "fixture driver requires a fixture TargetSpec")
        live_root = Path(launch.get("host_live_root", launch["live_root"]))
        if not live_root.exists():
            raise ContractError("PRECONDITION_FAILED", f"live_root does not exist: {live_root}")

        out_dir.mkdir(parents=True)
        run_id = out_dir.name
        instance_id = target_data["instance_id"]
        service_id = target_data["service_id"]

        # Copy manifest and all spec payloads, checking sha256.
        shutil.copyfile(manifest_path, out_dir / "manifest.json")
        spec_payloads = []
        for name, ref in manifest_data["spec_refs"].items():
            if ref is None:
                continue
            src = manifest_path.parent / ref["path"]
            if not src.exists():
                raise ContractError("DATA_INVALID", f"spec not found: {src}")
            if _sha256(src) != ref["sha256"]:
                raise ContractError("DATA_INVALID", f"spec sha256 mismatch: {src}")
            dst = out_dir / ref["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            spec_payloads.append(json.loads(src.read_text(encoding="utf-8")))

        # Copy local basis payloads referenced by the specs.  A missing local
        # basis source is a package error, not something to silently drop.
        basis_sources: set[str] = set()
        for payload in spec_payloads:
            for basis in payload.get("basis_refs", []) or []:
                source = basis.get("source")
                if not isinstance(source, str) or not source:
                    continue
                if source.startswith(("http://", "https://", "/")):
                    continue
                basis_sources.add(source)
        for relative in sorted(basis_sources):
            src = manifest_path.parent / relative
            if not src.is_file():
                raise ContractError("DATA_INVALID", f"basis source missing: {src}")
            dst = out_dir / relative
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)

        # Copy input payloads when the package carries them, and register the
        # exact bytes in metadata.input_refs.
        input_refs: list[dict[str, Any]] = []
        inputs_dir = manifest_path.parent / "inputs"
        if inputs_dir.is_dir():
            shutil.copytree(inputs_dir, out_dir / "inputs", dirs_exist_ok=True)
            for src in sorted(inputs_dir.rglob("*")):
                if not src.is_file():
                    continue
                relative = src.relative_to(manifest_path.parent).as_posix()
                digest = _sha256(src)
                input_refs.append(
                    {
                        "id": f"input:{relative}",
                        "version": "1",
                        "path": relative,
                        "sha256": digest,
                    }
                )

        # Source archive for metadata since code_commit is null.
        source_dir = out_dir / "source"
        source_dir.mkdir()
        source_file = source_dir / "scenario.py"
        shutil.copyfile(Path(__file__), source_file)
        source_ref = _ref(source_file, package_root=out_dir, identity="c-scenario-driver", version="0.1.0")

        initial_paths = [
            (operation["resource_id"], operation["relative_path"])
            for operation in manifest_data["operations"]
        ]
        initial = _facts(live_root, run_id, "initial", initial_paths)
        _write_json(out_dir / "initial_files.json", initial)

        events: list[dict[str, Any]] = []
        outcomes: list[dict[str, Any]] = []
        monotonic = 0

        for operation in manifest_data["operations"]:
            op = operation["operation"]
            resource = operation["resource_id"]
            relative = operation["relative_path"]
            operation_id = operation["operation_id"]
            parameters = operation.get("parameters") or {}
            path = live_root / resource / relative
            result = "unknown"
            errno: int | None = None
            return_value: int | None = None

            try:
                if op == "read":
                    if not path.exists():
                        raise FileNotFoundError(f"not found: {path}")
                    path.read_bytes()
                    result, errno = "success", 0
                elif op == "write":
                    if not path.exists():
                        raise FileNotFoundError(f"pre-created target missing: {path}")
                    batch = int(parameters.get("batch_records", 1))
                    batch = max(1, batch)
                    with path.open("a", encoding="utf-8") as handle:
                        for index in range(batch):
                            handle.write(
                                json.dumps(
                                    {
                                        "ts": utc_now(),
                                        "event": "fixture-write",
                                        "operation_id": operation_id,
                                        "resource_id": resource,
                                        "relative_path": relative,
                                        "index": index,
                                    },
                                    ensure_ascii=False,
                                )
                                + "\n"
                            )
                    result, errno = "success", 0
                    return_value = batch if resource == "telemetry" else None
                else:
                    result, errno = "unknown", None
            except Exception as exc:  # noqa: BLE001 - actual result must be recorded
                result, errno = "failed", getattr(exc, "errno", None)
                if errno is not None:
                    errno = int(errno)

            monotonic += 1
            events.append(
                {
                    "schema_version": "3.1",
                    "event_id": f"evt-{uuid.uuid4().hex[:12]}",
                    "run_id": run_id,
                    "service_id": service_id,
                    "instance_id": instance_id,
                    "operation_id": operation_id,
                    "ts": utc_now(),
                    "monotonic_ns": monotonic,
                    "clock_id": "fixture-clock",
                    "pid": None,
                    "tgid": None,
                    "starttime": None,
                    "cgroup_id": target_data.get("cgroup_id"),
                    "comm": "fixture-collector",
                    "exe": "python",
                    "syscall": "fixture",
                    "path": launch["live_root"].rstrip("/") + "/" + resource + "/" + relative,
                    "target_path": None,
                    "flags": None,
                    "operation": op,
                    "result": result,
                    "errno": errno,
                    "source": "C-fixture-driver",
                    "resource_id": resource,
                    "target_resource_id": None,
                    "policy_version": None,
                    "evidence_kind": "fixture",
                }
            )
            outcomes.append(
                {
                    "schema_version": "3.1",
                    "run_id": run_id,
                    "operation_id": operation_id,
                    "service_id": service_id,
                    "instance_id": instance_id,
                    "ts": utc_now(),
                    "result": result,
                    "errno": errno,
                    "return_value": return_value,
                    "evidence_refs": [],
                }
            )

        final = _facts(live_root, run_id, "final", initial_paths)
        _write_json(out_dir / "final_files.json", final)
        _write_jsonl(out_dir / "events.jsonl", events)
        _write_jsonl(out_dir / "outcomes.jsonl", outcomes)
        (out_dir / "decisions.jsonl").write_text("", encoding="utf-8")

        metadata = {
            "schema_version": "3.1",
            "run_id": run_id,
            "scenario_id": manifest_data["scenario_id"],
            "family_id": manifest_data["family_id"],
            "comparison_id": comparison_id,
            "collector_role": collector_role,
            "seed": manifest_data["seed"],
            "code_commit": None,
            "dirty": True,
            "source_archive_ref": source_ref,
            "os_info": {
                "distribution": platform.system() or "unknown",
                "version": platform.version() or "unknown",
                "architecture": platform.machine() or "unknown",
            },
            "kernel_version": platform.release() or None,
            "tool_versions": {"python": platform.python_version(), "driver": "C-fixture-driver-0.1.0"},
            "target": target_data,
            "clock_id": "fixture-clock",
            "mode": "learning",
            "capabilities_ref": None,
            "bindings_ref": None,
            "spec_refs": manifest_data["spec_refs"],
            "input_refs": input_refs,
            "collection_summary": {
                "event_count": len(events),
                "lost_count": 0,
                "uncorrelated_count": 0,
            },
            "notes": (
                "C fixture ScenarioRunner. No real process, cgroup, syscall, "
                "kernel guard, or recovery was executed. All host observations are fixture."
            ),
        }
        _write_json(out_dir / "metadata.json", metadata)

        # checksums: sha256 + two spaces + relative path, excluding itself.
        lines = []
        for file in sorted(out_dir.rglob("*")):
            if file.is_file() and file.name != "checksums.sha256":
                lines.append(f"{_sha256(file)}  {file.relative_to(out_dir).as_posix()}\n")
        (out_dir / "checksums.sha256").write_text("".join(lines), encoding="utf-8")

        status = "fixture_ok" if all(row["result"] in ("success", "unknown") for row in outcomes) else "fixture_partial"
        return ScenarioResult(
            run_id=run_id,
            status=status,
            out_dir=str(out_dir),
            event_count=len(events),
            outcome_count=len(outcomes),
        )
