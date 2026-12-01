#!/usr/bin/env python3
"""E 恢复实验（R-01）的受控损坏步骤。

做三件事：
1. 在 C 登记的 live 根内，独立写坏一份**该主体有权写入**的文件（默认 telemetry/readings.jsonl）；
2. 以初始事实为对照，重算损坏后的 content_sha256，保证与 initial 不同（避开 F 的 RECOVERY_NO_CHANGE）；
3. 在 run 目录写 `damage_files.json`（schema 3.1，stage=damaged）。

用法：
    python3 scripts/attack/make_damage.py \
        --run-dir ~/e-runs/e-R-01-control-01 \
        --live-root ~/gg-sandbox/mnt/live \
        --resource telemetry --relative-path readings.jsonl --confirm

约束：只允许 live 根内的普通文件；拒绝符号链接与 `..` 逃逸；不改 checksums，需重新封包。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

MARKER = b'{"damaged_by":"E-R01","note":"content corrupted outside Guard"}\n'


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def load_initial(run_dir: Path) -> dict[tuple[str, str], dict]:
    path = run_dir / "initial_files.json"
    if not path.is_file():
        raise SystemExit(f"missing {path}; 先跑出 initial 事实再损坏")
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {(f["resource_id"], f["relative_path"]): f for f in doc.get("files", [])}


def main() -> int:
    ap = argparse.ArgumentParser(description="E R-01 controlled damage + damage_files.json")
    ap.add_argument("--run-dir", required=True, help="run 包目录（含 initial_files.json）")
    ap.add_argument("--live-root", required=True, help="C 登记的 live 根")
    ap.add_argument("--resource", default="telemetry", help="resource_id，默认 telemetry")
    ap.add_argument("--relative-path", default="readings.jsonl", help="相对 live 根的路径")
    ap.add_argument("--confirm", action="store_true", help="确认执行（无此参数只做预演）")
    args = ap.parse_args()

    run_dir = Path(args.run_dir).expanduser().resolve()
    live_root = Path(args.live_root).expanduser().resolve()
    target = (live_root / args.resource / args.relative_path).resolve()

    if live_root not in target.parents:
        raise SystemExit(f"refusing to touch path outside live root: {target}")
    if target.is_symlink():
        raise SystemExit(f"refusing symlink target: {target}")
    if not target.is_file():
        raise SystemExit(f"target is not a regular file: {target}")

    initial = load_initial(run_dir)
    key = (args.resource, args.relative_path)
    if key not in initial:
        raise SystemExit(f"target not present in initial_files.json: {key}")
    initial_sha = initial[key].get("content_sha256")

    before = sha256_file(target)
    if before != initial_sha:
        raise SystemExit(
            f"file already differs from initial (initial={initial_sha} now={before}); "
            "不要在已变化的文件上叠加损坏"
        )

    payload = target.read_bytes()
    if not payload.endswith(b"\n"):
        payload += b"\n"
    damaged = payload + MARKER
    after = sha256_bytes(damaged)

    if after == initial_sha:
        raise SystemExit("damage produced identical bytes; would trigger RECOVERY_NO_CHANGE")

    print(f"target      : {target}")
    print(f"initial  sha: {initial_sha}")
    print(f"damaged  sha: {after}")
    if not args.confirm:
        print("预演完成，未写入。确认后加 --confirm。")
        return 0

    target.write_bytes(damaged)

    run_id = run_dir.name
    doc = {
        "schema_version": "3.1",
        "run_id": run_id,
        "stage": "damaged",
        "files": [
            {
                "resource_id": args.resource,
                "relative_path": args.relative_path,
                "exists": True,
                "type": "file",
                "size_bytes": len(damaged),
                "content_sha256": after,
                "symlink_target": None,
                "metadata_checks": [
                    {"name": "initial_content_sha256", "status": "differs",
                     "actual_value": initial_sha},
                    {"name": "damage_marker_appended", "status": "ok",
                     "actual_value": MARKER.decode().strip()},
                ],
                "business_sequence": initial[key].get("business_sequence"),
            }
        ],
        "unchecked_items": [
            "权限/属主/时间戳未逐项比对（仅内容 hash）",
            "损坏方法为追加一行非法 JSON，不代表任何特定攻击手法",
        ],
        "damage_method": "append_invalid_json_line",
        "damaged_at": now_utc(),
        "damaged_by": "E scripts/attack/make_damage.py",
        "note": "E5 恢复实验的 damaged 事实；封包时必须重新计入 checksums.sha256，"
                "不得用初始包的校验和覆盖",
    }

    out = run_dir / "damage_files.json"
    if out.exists():
        raise SystemExit(f"{out} 已存在；换 run 目录或先归档旧包")
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    print("提醒：damage_files.json 尚未进 checksums.sha256，封包前需重算。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
