"""Read-only GateGuard panel (C).

The panel is intentionally narrow:

- binds to loopback only (the CLI refuses non-loopback hosts);
- reads one fixed run directory and one optional profile;
- exposes GET routes only; there is no approve/install/mode/recover write route;
- marks fixture runs clearly so a fixture is never mistaken for a real run.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from flask import Flask, render_template, jsonify
from gateguard.contracts import ContractError
from gateguard.contracts.io import Package

FIXTURE_BANNER = (
    "This run is marked fixture. It is not a real process, syscall, cgroup, "
    "kernel enforcement, or recovery result."
)


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _checksum_status(run_dir: Path) -> dict[str, Any]:
    checksum_file = run_dir / "checksums.sha256"
    if not checksum_file.exists():
        return {"status": "missing", "checked": 0, "failed": []}
    package = Package(run_dir)
    try:
        package.checksums()
    except (ContractError, OSError, UnicodeError) as exc:
        return {"status": "failed", "checked": len(package.verified), "failed": [str(exc)]}
    return {"status": "ok", "checked": len(package.verified), "failed": []}


def _load_run(run_dir: Path, profile_path: Path | None = None) -> dict[str, Any]:
    metadata = _read_json(run_dir / "metadata.json", {}) or {}
    manifest = _read_json(run_dir / "manifest.json", {}) or {}
    events = _read_jsonl(run_dir / "events.jsonl")
    outcomes = _read_jsonl(run_dir / "outcomes.jsonl")
    decisions = _read_jsonl(run_dir / "decisions.jsonl")
    initial = _read_json(run_dir / "initial_files.json", {}) or {}
    final = _read_json(run_dir / "final_files.json", {}) or {}
    recovery = _read_json(run_dir / "recovery_report.json", None)

    target = metadata.get("target") or {}
    launch = target.get("launch_info") or {}
    evidence = launch.get("evidence_kind") or "unknown"

    profile = None
    if profile_path is not None and profile_path.exists():
        profile = _read_json(profile_path, {})

    return {
        "run_dir": str(run_dir),
        "metadata": metadata,
        "manifest": manifest,
        "events": events,
        "outcomes": outcomes,
        "decisions": decisions,
        "initial": initial,
        "final": final,
        "recovery": recovery,
        "target": target,
        "launch": launch,
        "evidence_kind": evidence,
        "fixture": evidence == "fixture",
        "checksums": _checksum_status(run_dir),
        "profile": profile,
        "rules": (profile or {}).get("rules", []),
        "telemetry": _read_json(run_dir / "telemetry-preview.json", []) or [],
        "gateway_health": _read_json(run_dir / "gateway-health.json", None),
        "damage": _read_json(run_dir / "damage_files.json", None),
        "incident": _read_json(run_dir / "incident.json", None),
        "snapshot": _read_json(run_dir / "snapshot.json", None),
    }


def create_app(run_dir: str | Path, profile_path: str | Path | None = None) -> Flask:
    run_path = Path(run_dir).expanduser().resolve()
    if not run_path.is_dir():
        raise FileNotFoundError(f"run directory not found: {run_path}")
    profile = Path(profile_path).expanduser().resolve() if profile_path else None

    app = Flask(__name__, template_folder="templates")
    app.config["GATEGUARD_RUN_DIR"] = str(run_path)
    app.config["GATEGUARD_PROFILE"] = str(profile) if profile else None

    @app.get("/")
    def index():
        data = _load_run(run_path, profile)
        return render_template("index.html", **data)

    @app.get("/api/run")
    def run_data():
        try:
            return jsonify(_load_run(run_path, profile))
        except (ValueError, OSError) as exc:
            return {"error": "RUN_UNREADABLE", "message": str(exc)}, 422

    @app.errorhandler(ValueError)
    @app.errorhandler(OSError)
    def invalid_run(error):
        return render_template("error.html", message=str(error)), 422

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "run_dir": str(run_path), "read_only": True}

    return app


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="GateGuard read-only panel")
    parser.add_argument("--run", required=True, help="run directory")
    parser.add_argument("--profile", help="optional profile.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("read-only panel must bind to loopback (127.0.0.1)")

    app = create_app(args.run, args.profile)
    app.run(host=args.host, port=args.port, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
