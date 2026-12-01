#!/usr/bin/env bash
# C: create/mount the Btrfs loop sandbox, prepare the live tree, and snapshot
# an initial baseline. Run from the VM's GUI terminal (sudo may prompt).
#
# Usage:
#   bash scripts/setup_sandbox.sh
#   bash scripts/setup_sandbox.sh --source '04_D_正常数据/data/inputs/pwr-n1-train-001/live'
#
# It refuses to format an existing image with an invalid superblock; use a new
# --sandbox-root instead of destroying an old experiment.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
ROOT="${HOME}/gg-sandbox"
SIZE="6G"
SOURCE=""
MAKE_BASELINE=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --sandbox-root) ROOT="$2"; shift 2 ;;
    --size) SIZE="$2"; shift 2 ;;
    --source) SOURCE="$2"; shift 2 ;;
    --no-baseline) MAKE_BASELINE=0; shift ;;
    -h|--help)
      echo "Usage: $0 [--sandbox-root DIR] [--size 6G] [--source LIVE_TREE] [--no-baseline]"
      exit 0
      ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

ROOT="$(realpath -m "$ROOT")"
case "$ROOT" in
  /|/home|/home/ubuntu|/tmp) echo "refusing unsafe sandbox root: $ROOT" >&2; exit 2 ;;
esac

IMG="$ROOT/gg-btrfs.img"
MNT="$ROOT/mnt"
LIVE="$MNT/live"
SNAP="$MNT/snap-baseline"
BASELINE="$ROOT/baseline.json"

mkdir -p "$ROOT" "$MNT"

echo "=== [1/5] image ==="
if [[ ! -f "$IMG" ]]; then
  echo "creating $IMG ($SIZE)"
  truncate -s "$SIZE" "$IMG"
  sudo mkfs.btrfs -f "$IMG"
else
  if ! sudo btrfs inspect-internal dump-super "$IMG" >/dev/null 2>&1; then
    echo "ERROR: $IMG exists but has no valid Btrfs superblock." >&2
    echo "Use a new --sandbox-root; refusing to reformat an existing image." >&2
    exit 2
  fi
  echo "existing image: $IMG"
fi

SANDBOX_ID="c-sandbox-$(printf '%s\n%s\n%s\n' "$IMG" "$SIZE" "$(stat -c '%s:%Y' "$IMG" 2>/dev/null || echo missing)" | sha256sum | cut -c1-12)"
echo "sandbox_id: $SANDBOX_ID"

echo "=== [2/5] mount ==="
if mountpoint -q "$MNT"; then
  echo "already mounted: $MNT"
else
  sudo mount -o loop "$IMG" "$MNT"
  echo "mounted $IMG at $MNT"
fi

echo "=== [3/5] live subvolume ==="
if ! sudo btrfs subvolume show "$LIVE" >/dev/null 2>&1; then
  sudo btrfs subvolume create "$LIVE"
fi
sudo chown -R "$(id -un):$(id -gn)" "$LIVE"

echo "=== [4/5] pre-built files ==="
if [[ -n "$SOURCE" ]]; then
  bash "$REPO/scripts/setup_live_tree.sh" --live-root "$LIVE" --source "$SOURCE"
else
  bash "$REPO/scripts/setup_live_tree.sh" --live-root "$LIVE"
fi

echo "=== [5/5] baseline ==="
if [[ "$MAKE_BASELINE" -eq 1 ]]; then
  if sudo btrfs subvolume show "$SNAP" >/dev/null 2>&1; then
    echo "baseline already exists: $SNAP (not overwritten)"
  else
    sudo btrfs subvolume snapshot -r "$LIVE" "$SNAP"
    echo "created read-only baseline: $SNAP"
  fi

  if [[ ! -f "$BASELINE" ]]; then
    SUBVOL_ID="$(sudo btrfs subvolume show "$LIVE" | awk '/Subvolume ID:/ {print $3; exit}')"
    MANIFEST_SHA="$({
      find "$LIVE" -type f -print0 | sort -z | xargs -0 sha256sum
    } | sha256sum | awk '{print $1}')"
  else
    SUBVOL_ID=""
    MANIFEST_SHA=""
  fi
  python3 - "$BASELINE" "$IMG" "$MNT" "$LIVE" "$SNAP" "$SUBVOL_ID" "$MANIFEST_SHA" "$SANDBOX_ID" <<'PY'
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

path, img, mnt, live, snap, subvol_id, manifest_sha, sandbox_id = sys.argv[1:]
p = Path(path)
if p.is_file():
    data = json.loads(p.read_text(encoding="utf-8"))
    if not data.get("sandbox_id"):
        data["sandbox_id"] = sandbox_id
else:
    data = {
        "schema_version": "3.1",
        "kind": "c_btrfs_baseline",
        "sandbox_id": sandbox_id,
        "image": img,
        "mount": mnt,
        "live": live,
        "snapshot": snap,
        "live_subvol_id": int(subvol_id) if subvol_id.isdigit() else subvol_id,
        "file_manifest_sha256": manifest_sha,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "note": "C sandbox baseline; not a GateGuard Incident/Snapshot contract model.",
    }
p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
  echo "baseline metadata: $BASELINE (sandbox_id=$SANDBOX_ID)"
fi

echo
echo "sandbox ready"
echo "  image:  $IMG"
echo "  mount:  $MNT"
echo "  live:   $LIVE"
echo "  snap:   $SNAP"
echo "  meta:   $BASELINE"
echo
echo "Next: run a fixture scenario with --target pointing at the live root, or"
echo "wait for A's real collector/cgroup before claiming a real run."
