"""GateGuard CLI: offline tools, foreground protection and Linux acceptance."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .gateway import Gateway, SCHEMA_VERSION

EXIT_OK = 0
EXIT_ARG = 2
EXIT_UNSUPPORTED = 3
EXIT_PRECONDITION = 4


def _error(code: str, message: str, *, retryable: bool = False, context: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "retryable": retryable,
        "context": context or {},
    }


def _print(payload: Any, out: str | None = None) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if out:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    print(text)


def _require_linux() -> bool:
    return platform.system() == "Linux"


def cmd_preflight(args: argparse.Namespace) -> int:
    if not _require_linux():
        _print(
            _error(
                "PLATFORM_UNSUPPORTED",
                "preflight requires Linux (BPF LSM, cgroup v2, Btrfs).",
                context={"platform": platform.system()},
            )
        )
        return EXIT_UNSUPPORTED

    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})

    add("linux", True, platform.platform())
    add("python", sys.version_info >= (3, 12), f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")

    cgroup = Path("/sys/fs/cgroup/cgroup.controllers")
    add("cgroup_v2", cgroup.exists(), str(cgroup) if cgroup.exists() else "cgroup v2 not found")
    add("btrfs", shutil.which("btrfs") is not None, shutil.which("btrfs") or "btrfs command not found")
    add("systemd", Path("/run/systemd/system").exists(), "/run/systemd/system")

    capabilities: dict[str, Any] | None = None
    capabilities_error: str | None = None
    try:
        from .guard import Guard

        capabilities = Guard().capabilities()
        add("capabilities", True, f"capability_id={capabilities.get('capability_id')}")
    except Exception as exc:  # noqa: BLE001 - report A's capability failure honestly
        capabilities_error = f"{type(exc).__name__}: {exc}"
        add("capabilities", False, capabilities_error)

    ok = all(item["ok"] for item in checks)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "kind": "preflight",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "overall": "ok" if ok else "failed",
        "checks": checks,
        "capabilities": capabilities,
        "capabilities_error": capabilities_error,
    }
    _print(payload, args.out)
    return EXIT_OK if ok else EXIT_PRECONDITION


def cmd_gateway_sample(args: argparse.Namespace) -> int:
    gateway = Gateway(args.root, device_id=args.device_id)
    gateway.ensure_layout()
    records = gateway.sample_once()
    _print({"ok": True, "records": records})
    return EXIT_OK


def cmd_demo(args: argparse.Namespace) -> int:
    from .demo import create_demo
    try:
        result = create_demo(args.out)
    except (ValueError, OSError) as exc:
        _print(_error("PRECONDITION_FAILED", str(exc)))
        return EXIT_PRECONDITION
    _print(result)
    if args.serve:
        from .web.app import create_app
        create_app(result["run_dir"], result["profile"]).run(host="127.0.0.1", port=args.port, debug=False)
    return EXIT_OK


def cmd_gateway_health(args: argparse.Namespace) -> int:
    gateway = Gateway(args.root, device_id=args.device_id, max_age_s=args.max_age_s)
    report = gateway.health()
    _print(report.as_dict())
    return EXIT_OK if report.status == "healthy" else EXIT_PRECONDITION


def cmd_dataset_validate(args: argparse.Namespace) -> int:
    try:
        from .contracts import Dataset, ContractError
    except Exception as exc:  # noqa: BLE001
        _print(_error("SCHEMA_UNSUPPORTED", f"contracts unavailable: {exc}"))
        return EXIT_UNSUPPORTED

    try:
        report = Dataset.validate(Path(args.dataset))
    except ContractError as exc:
        _print(exc.to_dict())
        return EXIT_ARG
    except Exception as exc:  # noqa: BLE001
        _print(_error("DATA_INVALID", str(exc), context={"dataset": str(args.dataset)}))
        return EXIT_ARG

    payload = report.to_dict() if hasattr(report, "to_dict") else report
    _print(payload)
    return EXIT_OK if payload.get("status") == "passed" else EXIT_ARG


def cmd_policy_explain(args: argparse.Namespace) -> int:
    try:
        from .contracts import ContractError, Profile
        from .policy import Policy
    except Exception as exc:  # noqa: BLE001
        _print(_error("SCHEMA_UNSUPPORTED", f"policy API unavailable: {exc}"))
        return EXIT_UNSUPPORTED

    try:
        profile = Profile.from_dict(json.loads(Path(args.profile).read_text(encoding="utf-8")))
        explanation = Policy.explain(profile, args.rule)
    except ContractError as exc:
        _print(exc.to_dict())
        return EXIT_ARG
    except Exception as exc:  # noqa: BLE001
        _print(_error("DATA_INVALID", str(exc), context={"profile": str(args.profile), "rule": args.rule}))
        return EXIT_ARG

    _print(explanation.to_dict() if hasattr(explanation, "to_dict") else explanation)
    return EXIT_OK


def cmd_policy_validate(args: argparse.Namespace) -> int:
    try:
        from .contracts import ContractError, Profile
        from .policy import Policy
    except Exception as exc:  # noqa: BLE001
        _print(_error("SCHEMA_UNSUPPORTED", f"policy API unavailable: {exc}"))
        return EXIT_UNSUPPORTED

    try:
        profile = Profile.from_dict(json.loads(Path(args.profile).read_text(encoding="utf-8")))
        report = Policy.validate_replay(profile, Path(args.dataset), args.split)
    except ContractError as exc:
        _print(exc.to_dict())
        return EXIT_ARG
    except Exception as exc:  # noqa: BLE001
        _print(_error("DATA_INVALID", str(exc), context={"profile": str(args.profile), "dataset": str(args.dataset)}))
        return EXIT_ARG

    payload = report.to_dict() if hasattr(report, "to_dict") else report
    _print(payload)
    return EXIT_OK


def cmd_policy_learn(args: argparse.Namespace) -> int:
    try:
        from .contracts import ContractError, LearnConfig
        from .policy import Policy
    except Exception as exc:  # noqa: BLE001
        _print(_error("SCHEMA_UNSUPPORTED", f"policy API unavailable: {exc}"))
        return EXIT_UNSUPPORTED

    try:
        config = LearnConfig.from_dict(json.loads(Path(args.config).read_text(encoding="utf-8")))
        result = Policy.learn(Path(args.dataset), config, Path(args.out))
    except ContractError as exc:
        _print(exc.to_dict())
        return EXIT_ARG
    except Exception as exc:  # noqa: BLE001
        _print(_error("DATA_INVALID", str(exc), context={"dataset": str(args.dataset), "out": str(args.out)}))
        return EXIT_ARG

    _print(result.to_dict() if hasattr(result, "to_dict") else result)
    return EXIT_OK


def cmd_policy_install(args: argparse.Namespace) -> int:
    if not _require_linux():
        _print(_error("PLATFORM_UNSUPPORTED", "policy install is Linux-only."))
        return EXIT_UNSUPPORTED
    if not args.bindings or not args.capabilities:
        _print(
            _error(
                "PRECONDITION_FAILED",
                "policy install needs --bindings and --capabilities from a real target registration.",
                context={"profile": args.profile, "target": args.target},
            )
        )
        return EXIT_PRECONDITION

    from .enforcing import GuardAdapter
    from .contracts import ContractError
    from .guard import GuardError

    adapter = GuardAdapter()
    try:
        from .contracts import checked
        target = checked("TargetSpec", json.loads(Path(args.target).read_text(encoding="utf-8")))
        bindings = checked("Bindings", json.loads(Path(args.bindings).read_text(encoding="utf-8")))
        if target != bindings["target"]:
            raise GuardError("--target differs from the registered Bindings target")
        result = adapter.compile_and_install(
            args.profile,
            args.capabilities,
            args.bindings,
            args.out,
            install=not args.dry_run,
            mode=args.mode,
        )
    except (ContractError, GuardError, OSError, ValueError) as exc:
        adapter.guard.shutdown()
        _print(_error("PRECONDITION_FAILED", str(exc), context={"profile": args.profile}))
        return EXIT_PRECONDITION

    _print(result)
    if args.dry_run:
        return EXIT_OK
    install = result.get("install") or {}
    if not install.get("installed"):
        adapter.guard.shutdown()
        return EXIT_PRECONDITION
    # Keep the object that owns the BPF links alive. A one-shot successful
    # receipt followed by EOF used to unload protection immediately.
    import time
    from .contracts.io import write_json
    lifecycle_path = Path(args.out) / "runtime.json"
    audit_path = Path(args.out) / "kernel-audit.jsonl"
    write_json(lifecycle_path, {"active": True, "policy_version": install["policy_version"], "lifecycle": "foreground"})
    print("Protection is active while this command runs. Ctrl+C unloads protection.", file=sys.stderr, flush=True)
    try:
        with audit_path.open("a", encoding="utf-8") as audit_file:
            while True:
                time.sleep(.2)
                rows, lost = adapter.guard.audit()
                for row in rows:
                    audit_file.write(json.dumps(row, ensure_ascii=False) + "\n")
                audit_file.flush()
                if lost:
                    print(f"AUDIT_LOST: {lost}", file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        return EXIT_OK
    except (GuardError, OSError) as exc:
        _print(_error("RUNTIME_FAILED", str(exc)))
        return EXIT_PRECONDITION
    finally:
        adapter.guard.shutdown()
        write_json(lifecycle_path, {"active": False, "policy_version": install["policy_version"], "lifecycle": "stopped"})


def cmd_mode_set(args: argparse.Namespace) -> int:
    if getattr(args, "session", None):
        from .workflow import send_command
        _print(send_command(args.session, "mode", mode=args.mode))
        return EXIT_OK
    if not _require_linux():
        _print(_error("PLATFORM_UNSUPPORTED", "mode set is Linux-only."))
        return EXIT_UNSUPPORTED
    _print(
        _error(
            "CAPABILITY_UNSUPPORTED",
            "Use policy install --mode in the foreground session or lab run; this command cannot control another session.",
            context={"target": args.target, "mode": args.mode},
        )
    )
    return EXIT_UNSUPPORTED


def cmd_web_serve(args: argparse.Namespace) -> int:
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        _print(_error("PRECONDITION_FAILED", "read-only panel must bind to loopback"))
        return EXIT_PRECONDITION
    try:
        from .web.app import create_app
    except Exception as exc:  # noqa: BLE001
        _print(_error("INTERNAL_ERROR", f"panel unavailable: {exc}"))
        return EXIT_UNSUPPORTED
    app = create_app(args.run, args.profile)
    app.run(host=args.host, port=args.port, debug=False)
    return EXIT_OK


def cmd_scenario_run(args: argparse.Namespace) -> int:
    if getattr(args, "session", None):
        from .contracts import checked
        from .contracts.io import write_json
        from .workflow import send_command
        manifest = checked("ScenarioManifest", json.loads(Path(args.manifest).read_text(encoding="utf-8")))
        result = send_command(args.session, "scenario", manifest=manifest,
            mode="permissive" if args.mode == "control" else "enforcing")
        output = Path(args.out)
        output.mkdir(parents=True, exist_ok=False)
        write_json(output / "request.json", result)
        _print(result)
        return EXIT_OK
    if args.mode == "enforcing" and not _require_linux():
        _print(_error("PLATFORM_UNSUPPORTED", "enforcing scenarios require Linux."))
        return EXIT_UNSUPPORTED

    try:
        from .contracts import ContractError
        from .scenario import ScenarioRunner

        result = ScenarioRunner().run(
            manifest_path=args.manifest,
            out_dir=args.out,
            target_path=args.target,
            mode=args.mode,
            collector_role=args.collector_role,
            comparison_id=args.comparison_id,
        )
    except Exception as exc:  # noqa: BLE001 - map known contract errors
        code = getattr(exc, "code", "INTERNAL_ERROR")
        if hasattr(exc, "to_dict"):
            payload = exc.to_dict()
        else:
            payload = _error(code, str(exc), context={"manifest": str(args.manifest), "out": str(args.out)})
        _print(payload)
        if code in ("PLATFORM_UNSUPPORTED", "CAPABILITY_UNSUPPORTED"):
            return EXIT_UNSUPPORTED
        if code == "PRECONDITION_FAILED":
            return EXIT_PRECONDITION
        return EXIT_ARG

    _print(result.as_dict())
    return EXIT_OK


def cmd_incident_recover(args: argparse.Namespace) -> int:
    if args.execute and not _require_linux():
        _print(_error("PLATFORM_UNSUPPORTED", "recovery execution requires Linux."))
        return EXIT_UNSUPPORTED
    try:
        from .response.service import Response
    except Exception as exc:  # noqa: BLE001
        _print(_error("INTERNAL_ERROR", f"recovery service unavailable: {exc}"))
        return EXIT_UNSUPPORTED

    response = Response(args.state_dir)
    job = response.recover(
        incident_id=args.incident,
        point_id=args.point,
        request_id=args.request,
        live_root=args.live_root,
        snapshot=args.snapshot,
        dry_run=not args.execute,
        session_dir=getattr(args, "session", None),
    )
    _print(job.as_dict())
    return EXIT_UNSUPPORTED if args.execute and job.state == "blocked" else EXIT_OK


def cmd_incident_status(args: argparse.Namespace) -> int:
    try:
        from .response.service import Response
    except Exception as exc:  # noqa: BLE001
        _print(_error("INTERNAL_ERROR", f"recovery service unavailable: {exc}"))
        return EXIT_UNSUPPORTED

    job = Response(args.state_dir).status(args.job)
    if job is None:
        _print(_error("DATA_INVALID", f"recovery job not found: {args.job}"))
        return EXIT_ARG
    _print(job.as_dict())
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gateguard",
        description="GateGuard: collector file protection, isolated Linux recovery acceptance, and read-only dashboard.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    live = sub.add_parser("live", help="watch a real VM demonstration over SSH")
    live.add_argument("--ssh-host", required=True)
    live.add_argument("--ssh-user", required=True)
    live.add_argument("--ssh-port", type=int, default=22)
    live.add_argument("--remote-repo", required=True)
    live.add_argument("--known-hosts", help="verified SSH known_hosts file; default is ~/.ssh/known_hosts")
    live.add_argument("--duration", type=int, default=180, help="seconds of sampling after recovery (1..3600)")
    live.add_argument("--port", type=int, default=5001)
    live.add_argument("--out", help="new local session directory")
    live.add_argument("--automatic-lab", action="store_true", help="use the earlier fixed-rule automatic lab instead of the review workflow")
    def cmd_live(args):
        from .live_remote import serve_remote
        return serve_remote(args)
    live.set_defaults(func=cmd_live)

    workflow = sub.add_parser("workflow", help="real data collection, learning, review, publish and recovery")
    workflow_sub = workflow.add_subparsers(dest="workflow_command", required=True)
    workflow_status = workflow_sub.add_parser("status", help="show phase, candidate hash and real session identifiers")
    workflow_status.add_argument("--session", required=True)
    def cmd_workflow_status(args):
        from .live import read_live
        data = read_live(Path(args.session) / "live.json")
        _print({"runtime": data["runtime"], "workflow": data.get("workflow")})
        return 0
    workflow_status.set_defaults(func=cmd_workflow_status)
    workflow_run = workflow_sub.add_parser("run", help="run an operator-controlled isolated workflow")
    workflow_run.add_argument("--out", required=True)
    workflow_run.add_argument("--uid", required=True, type=int)
    workflow_run.add_argument("--gid", required=True, type=int)
    workflow_run.add_argument("--approve-lab", required=True)
    workflow_run.add_argument("--live-seconds", type=int, default=180)
    workflow_run.add_argument("--pace", type=float, default=.3)
    workflow_run.add_argument("--stream-json", action="store_true")
    def cmd_workflow_run(args):
        from .workflow import run_workflow
        return run_workflow(args.out, args.uid, args.gid, args.approve_lab,
            live_seconds=args.live_seconds, pace=args.pace, stream=args.stream_json)
    workflow_run.set_defaults(func=cmd_workflow_run)
    workflow_command = workflow_sub.add_parser("command", help="send a fixed command to a registered local workflow session")
    workflow_command.add_argument("--session", required=True)
    workflow_command.add_argument("--action", required=True)
    workflow_command.add_argument("--reviewer")
    workflow_command.add_argument("--candidate-sha256")
    workflow_command.add_argument("--mode", choices=("learning", "permissive", "enforcing"))
    def cmd_workflow_command(args):
        from .workflow import send_command
        fields = {k: getattr(args, k) for k in ("reviewer", "candidate_sha256", "mode") if getattr(args, k) is not None}
        _print(send_command(args.session, args.action, **fields))
        return 0
    workflow_command.set_defaults(func=cmd_workflow_command)

    lab = sub.add_parser("lab", help="real Linux acceptance in a fresh isolated Btrfs sandbox")
    lab_sub = lab.add_subparsers(dest="lab_command", required=True)
    lab_run = lab_sub.add_parser("run", help="run real control/enforcement and stop/restore acceptance")
    lab_run.add_argument("--out", required=True, help="new output directory; never overwritten")
    lab_run.add_argument("--uid", required=True, type=int, help="non-root business worker UID")
    lab_run.add_argument("--gid", required=True, type=int, help="business worker GID")
    lab_run.add_argument("--approve-lab", required=True, metavar="OPERATOR", help="operator approving this isolated experiment's fixed policy and baseline")
    lab_run.add_argument("--live-seconds", type=int, default=0, help="continue real sampling after recovery")
    lab_run.add_argument("--pace", type=float, default=0, help="presentation pause per stage (0..2 seconds)")
    lab_run.add_argument("--stream-json", action="store_true", help="emit live views for an authenticated SSH bridge")
    def cmd_lab(args):
        from .linuxlab import run_lab
        try:
            return run_lab(args.out, args.uid, args.gid, args.approve_lab,
                live_seconds=args.live_seconds, pace=args.pace, stream=args.stream_json)
        except (RuntimeError, ValueError, OSError) as exc:
            print(f"LAB_FAILED: {exc}", file=sys.stderr)
            return 1
    lab_run.set_defaults(func=cmd_lab)

    demo = sub.add_parser("demo", help="create a portable offline visualization demo")
    demo.add_argument("--out", required=True, help="new output directory")
    demo.add_argument("--serve", action="store_true", help="open local read-only dashboard server")
    demo.add_argument("--port", type=int, default=5000)
    demo.set_defaults(func=cmd_demo)

    preflight = sub.add_parser("preflight", help="probe Linux capabilities needed by GateGuard")
    preflight.add_argument("--out", help="write JSON to this path")
    preflight.set_defaults(func=cmd_preflight)

    gateway = sub.add_parser("gateway", help="simulated collector commands")
    gateway_sub = gateway.add_subparsers(dest="gateway_command", required=True)

    sample = gateway_sub.add_parser("sample", help="append one synthetic reading")
    sample.add_argument("--root", required=True, help="gateway root (contains config/, telemetry/, logs/)")
    sample.add_argument("--device-id", help="override device_id")
    sample.set_defaults(func=cmd_gateway_sample)

    health = gateway_sub.add_parser("health", help="check config, latest sample, and log")
    health.add_argument("--root", required=True, help="gateway root")
    health.add_argument("--device-id", help="override device_id")
    health.add_argument("--max-age-s", type=float, default=30.0, help="maximum age of the last sample")
    health.set_defaults(func=cmd_gateway_health)

    dataset = sub.add_parser("dataset", help="dataset commands")
    dataset_sub = dataset.add_subparsers(dest="dataset_command", required=True)
    validate = dataset_sub.add_parser("validate", help="validate a complete dataset with B's validator")
    validate.add_argument("--dataset", required=True)
    validate.set_defaults(func=cmd_dataset_validate)

    policy = sub.add_parser("policy", help="offline policy commands")
    policy_sub = policy.add_subparsers(dest="policy_command", required=True)

    approve = policy_sub.add_parser("approve", help="approve an exact candidate after checking its displayed SHA256 and validation")
    approve.add_argument("--profile", required=True)
    approve.add_argument("--dataset", required=True)
    approve.add_argument("--sha256", required=True)
    approve.add_argument("--reviewer", required=True)
    approve.add_argument("--out", required=True)
    def cmd_policy_approve(args):
        from .workflow import approve_candidate
        from .policy import Policy
        from .contracts.dataset import LearningDataset
        from .contracts.io import write_json
        raw = Path(args.profile).read_bytes(); candidate = json.loads(raw)
        dataset = LearningDataset(Path(args.dataset))
        business = dataset.package.json(dataset.index["spec_refs"]["business_spec"]["path"], "BusinessSpec")
        validation = Policy.validate_replay(candidate, Path(args.dataset), "validation").to_dict()
        approved, review = approve_candidate(candidate, args.sha256, raw, validation, business, args.reviewer)
        output = Path(args.out); output.mkdir(parents=True, exist_ok=False)
        write_json(output / "profile.json", approved); write_json(output / "review.json", review)
        _print({"profile": str(output / "profile.json"), "review": review})
        return 0
    approve.set_defaults(func=cmd_policy_approve)

    explain = policy_sub.add_parser("explain", help="explain one rule in a profile")
    explain.add_argument("--profile", required=True)
    explain.add_argument("--rule", required=True)
    explain.set_defaults(func=cmd_policy_explain)

    validate_policy = policy_sub.add_parser("validate", help="replay normal train/validation for a profile")
    validate_policy.add_argument("--profile", required=True)
    validate_policy.add_argument("--dataset", required=True)
    validate_policy.add_argument("--split", default="validation", choices=("train", "validation"))
    validate_policy.set_defaults(func=cmd_policy_validate)

    learn = policy_sub.add_parser("learn", help="learn exact rules from a dataset")
    learn.add_argument("--dataset", required=True)
    learn.add_argument("--config", required=True)
    learn.add_argument("--out", required=True)
    learn.set_defaults(func=cmd_policy_learn)

    install = policy_sub.add_parser("install", help="compile+install an approved profile and keep protection running in foreground")
    install.add_argument("--profile", required=True)
    install.add_argument("--target", required=True)
    install.add_argument("--bindings", required=True)
    install.add_argument("--capabilities", required=True)
    install.add_argument("--out", default="runs/policy-install")
    install.add_argument("--mode", choices=("learning", "permissive", "enforcing"), default="enforcing")
    install.add_argument("--dry-run", action="store_true", help="compile only; do not touch the kernel")
    install.set_defaults(func=cmd_policy_install)

    mode = sub.add_parser("mode", help="set guard mode (requires A)")
    mode_sub = mode.add_subparsers(dest="mode_command", required=True)
    mode_set = mode_sub.add_parser("set", help="set learning/permissive/enforcing")
    mode_set.add_argument("--target")
    mode_set.add_argument("--session", help="registered running workflow session")
    mode_set.add_argument("--mode", required=True, choices=("learning", "permissive", "enforcing"))
    mode_set.set_defaults(func=cmd_mode_set)

    web = sub.add_parser("web", help="read-only panel")
    web_sub = web.add_subparsers(dest="web_command", required=True)
    web_serve = web_sub.add_parser("serve", help="serve the read-only panel on loopback")
    web_serve.add_argument("--run", required=True)
    web_serve.add_argument("--profile")
    web_serve.add_argument("--host", default="127.0.0.1")
    web_serve.add_argument("--port", type=int, default=5000)
    web_serve.set_defaults(func=cmd_web_serve)

    scenario = sub.add_parser("scenario", help="scenario runner (C fixture/control mode)")
    scenario_sub = scenario.add_subparsers(dest="scenario_command", required=True)
    run = scenario_sub.add_parser("run", help="run a manifest with the C fixture driver")
    run.add_argument("--manifest", required=True)
    run.add_argument("--session", help="execute basic read/write on this running workflow session")
    run.add_argument("--out", required=True)
    run.add_argument("--target", default="examples/power_gateway/target.json")
    run.add_argument("--mode", choices=("control", "fixture", "enforcing"), default="control")
    run.add_argument("--collector-role", choices=("D", "E"), default="D")
    run.add_argument("--comparison-id", help="pair control/enforcing runs; null when omitted")
    run.set_defaults(func=cmd_scenario_run)

    incident = sub.add_parser("incident", help="recovery jobs (plan/status; execution requires A/B)")
    incident_sub = incident.add_subparsers(dest="incident_command", required=True)
    recover = incident_sub.add_parser("recover", help="create a recovery job; dry-run by default")
    recover.add_argument("--incident", required=True)
    recover.add_argument("--point", required=True)
    recover.add_argument("--request", required=True)
    recover.add_argument("--state-dir")
    recover.add_argument("--live-root")
    recover.add_argument("--snapshot")
    recover.add_argument("--execute", action="store_true", help="execute on a registered workflow session")
    recover.add_argument("--session", help="registered workflow session; required for execution")
    recover.set_defaults(func=cmd_incident_recover)
    status = incident_sub.add_parser("status", help="query a recovery job")
    status.add_argument("--job", required=True)
    status.add_argument("--state-dir")
    status.set_defaults(func=cmd_incident_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
