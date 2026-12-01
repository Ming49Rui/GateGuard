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

from flask import Flask, render_template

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
    failed: list[str] = []
    checked = 0
    for line in checksum_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        expected, _, relative = line.partition("  ")
        if not relative:
            continue
        checked += 1
        path = run_dir / relative
        if not path.is_file() or _sha256(path) != expected:
            failed.append(relative)
    return {"status": "ok" if not failed else "failed", "checked": checked, "failed": failed}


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
