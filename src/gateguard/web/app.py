"""Local dashboard. Historical views are read-only; managed live workflows
optionally expose token-protected, same-origin fixed experiment actions.
No endpoint accepts arbitrary paths, shell commands or policy edits.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from flask import Flask, render_template, jsonify, request, abort
import secrets
import hmac
from urllib.parse import urlsplit
from gateguard.contracts import ContractError
from gateguard.contracts.io import Package

FIXTURE_BANNER = (
    "This run is marked fixture. It is not a real process, syscall, cgroup, "
    "kernel enforcement, or recovery result."
)

PAGES = {
    "overview": ("运行概览", "看清当前状态，掌握实验的下一步。", "grid"),
    "live": ("实时演示", "观察真实采样与任务进度，按步骤审核和操作。", "activity"),
    "permissions": ("权限规则", "从业务职责到具体文件，每条权限都有依据。", "shield"),
    "events": ("访问记录", "逐条查看文件读写、操作结果与内核裁决。", "list"),
    "recovery": ("故障恢复", "从隔离留证到重新采样，核对每一步恢复结果。", "restore"),
    "evidence": ("证据校验", "查看原始事实与完整性校验，复核实验结论。", "file"),
}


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
        "runtime": None,
        "live_enabled": False,
        "workflow": None,
    }


def create_app(run_dir: str | Path, profile_path: str | Path | None = None, *, live_path=None, live_provider=None, action_handler=None, history_root=None) -> Flask:
    run_path = Path(run_dir).expanduser().resolve()
    if not run_path.is_dir():
        raise FileNotFoundError(f"run directory not found: {run_path}")
    profile = Path(profile_path).expanduser().resolve() if profile_path else None
    live_file = Path(live_path).resolve() if live_path else None
    from .history import Experiments
    experiments = Experiments(run_path, history_root)
    def display_data():
        if live_provider:
            return live_provider()
        if live_file:
            from gateguard.live import read_live
            return read_live(live_file)
        return _load_run(run_path, profile)

    app = Flask(__name__, template_folder="templates")
    app.config["GATEGUARD_RUN_DIR"] = str(run_path)
    app.config["GATEGUARD_PROFILE"] = str(profile) if profile else None
    app.config["MAX_CONTENT_LENGTH"] = 128 * 1024
    control_token = secrets.token_urlsafe(32) if action_handler else None

    def dashboard(data, page="overview", *, experiment_id=None, summary=None):
        if page not in PAGES:
            abort(404)
        title, subtitle, _ = PAGES[page]
        prefix = f"/experiments/{experiment_id}" if experiment_id else "/console"
        navigation = [{"key": key, "label": spec[0], "icon": spec[2],
                       "href": ("/" if key == "overview" and not experiment_id else f"{prefix}/{key}")}
                      for key, spec in PAGES.items()]
        return render_template("index.html", **data, page=page, title=title, subtitle=subtitle,
                               navigation=navigation, experiment_summary=summary,
                               historical=experiment_id is not None)

    @app.before_request
    def local_host_only():
        # Prevent an unrelated website from using DNS rebinding to read the
        # local action token. No CORS headers are granted.
        if urlsplit("//" + request.host).hostname not in ("localhost", "127.0.0.1", "::1"):
            abort(403)

    @app.context_processor
    def control_context():
        historical = request.view_args and "experiment_id" in request.view_args
        return {"control_enabled": action_handler is not None and not historical,
                "control_token": None if historical else control_token}

    def history_path(experiment_id):
        path = experiments.entries().get(experiment_id)
        if path is None:
            abort(404)
        return path

    @app.get("/experiments")
    def history_index():
        return render_template("history.html", page="history", title="历史实验报告",
                               subtitle="每一次实验，都有迹可循。按审核人查找并回看完整记录。",
                               navigation=[{"key": key, "label": spec[0], "icon": spec[2],
                                            "href": "/" if key == "overview" else f"/console/{key}"}
                                           for key, spec in PAGES.items()], historical=False)

    @app.get("/api/experiments")
    def history_list():
        current = display_data()
        rows = [experiments.summary(key, path, current if path == run_path else None)
                for key, path in experiments.entries().items()]
        reviewers = sorted({row["reviewer"] for row in rows if row["reviewer"]}, key=str.casefold)
        reviewer = request.args.get("reviewer", "").strip().casefold()
        if reviewer:
            rows = [row for row in rows if reviewer in row["reviewer"].casefold()]
        rows.sort(key=lambda row: (row["is_current"], row["updated_at"]), reverse=True)
        response = jsonify({"experiments": rows, "reviewers": reviewers})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/experiments/<experiment_id>")
    @app.get("/experiments/<experiment_id>/<page>")
    def history_detail(experiment_id, page="overview"):
        path = history_path(experiment_id)
        if (path / "metadata.json").is_file():
            data = _load_run(path, path / "profile.json")
        else:
            snapshot = experiments.snapshot(path)
            if not snapshot:
                abort(404)
            data = _load_run(path)
            data.update(snapshot)
        # A saved live snapshot never represents currently active protection.
        data.update(runtime=None, live_enabled=False)
        snapshot_flow = (experiments.snapshot(path).get("workflow") or {})
        data["workflow"] = {**snapshot_flow, "allowed_actions": []}
        data["workflow"]["review"] = _read_json(path / "workflow/review.json", None) or snapshot_flow.get("review")
        summary = experiments.summary(experiment_id, path)
        return dashboard(data, page, experiment_id=experiment_id, summary=summary)

    if action_handler:
        @app.post("/api/action")
        def action():
            if not hmac.compare_digest(request.headers.get("X-GateGuard-Token", ""), control_token):
                return {"error": "CONTROL_TOKEN_REQUIRED"}, 403
            origin = request.headers.get("Origin")
            if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                return {"error": "ORIGIN_REJECTED"}, 403
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or set(body) - {"action", "request_id", "reviewer", "candidate_sha256", "mode", "manifest", "review_kind"}:
                return {"error": "INVALID_COMMAND"}, 400
            try:
                return jsonify(action_handler(body)), 202
            except (ValueError, OSError) as exc:
                return {"error": "ACTION_REJECTED", "message": str(exc)}, 409

    @app.get("/")
    def index():
        data = display_data()
        return dashboard(data)

    @app.get("/console/<page>")
    def console_page(page):
        return dashboard(display_data(), page)

    @app.get("/api/run")
    def run_data():
        try:
            response = jsonify(display_data())
            response.headers["Cache-Control"] = "no-store"
            return response
        except (ValueError, OSError) as exc:
            return {"error": "RUN_UNREADABLE", "message": str(exc)}, 422

    @app.errorhandler(ValueError)
    @app.errorhandler(OSError)
    def invalid_run(error):
        return render_template("error.html", message=str(error)), 422

    @app.get("/healthz")
    def healthz():
        return {"ok": True, "run_dir": str(run_path), "read_only": action_handler is None}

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
