#!/usr/bin/env python3
"""Assemble a spec release (collector-v2) into a run/dataset root.

This is the C-side "规格装配" entry:
- reads spec_refs.json from a release directory;
- verifies each ref's sha256;
- copies specs/ and basis/ into the destination, preserving package-relative paths;
- writes assembly.json with the source release and verified hashes.

It does not call B's models and does not modify the source release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble a GateGuard spec release")
    parser.add_argument("--release", required=True, help="directory containing spec_refs.json, specs/, basis/")
    parser.add_argument("--out", required=True, help="destination run/dataset root")
    parser.add_argument("--force", action="store_true", help="allow writing into an existing directory")
    parser.add_argument("--check-only", action="store_true", help="verify refs without copying")
    args = parser.parse_args()

    release = Path(args.release).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    refs_path = release / "spec_refs.json"
    if not refs_path.is_file():
        raise SystemExit(f"missing {refs_path}")

    refs = json.loads(refs_path.read_text(encoding="utf-8"))
    checked = {}
    for name, ref in refs.items():
        if ref is None:
            checked[name] = None
            continue
        src = release / ref["path"]
        if not src.is_file():
            raise SystemExit(f"missing spec payload: {src}")
        digest = sha256(src)
        if digest != ref["sha256"]:
            raise SystemExit(f"sha256 mismatch: {src}")
        checked[name] = {"path": ref["path"], "sha256": digest, "version": ref["version"]}

    if args.check_only:
        print(json.dumps({"status": "ok", "release": str(release), "refs": checked}, ensure_ascii=False, indent=2))
        return 0

    if out.exists() and not args.force:
        raise SystemExit(f"output exists; use --force: {out}")
    out.mkdir(parents=True, exist_ok=True)

    for name, ref in refs.items():
        if ref is None:
            continue
        src = release / ref["path"]
        dst = out / ref["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

    basis = release / "basis"
    if basis.is_dir():
        shutil.copytree(basis, out / "basis", dirs_exist_ok=True)

    assembly = {
        "schema_version": "3.1",
        "kind": "c_spec_assembly",
        "release": str(release),
        "output": str(out),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "refs": checked,
        "note": "C-side assembly; does not approve business permissions or prove Linux enforcement.",
    }
    (out / "assembly.json").write_text(json.dumps(assembly, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(assembly, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
