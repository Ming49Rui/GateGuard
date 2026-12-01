#!/usr/bin/env bash
# C demo: prepare a fixture live tree, run one fixture scenario, optionally serve
# the read-only panel. No root, no real guard, no real recovery.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
LIVE_ROOT="${LIVE_ROOT:-/tmp/gateguard-demo-live}"
RUN_DIR="${RUN_DIR:-/tmp/gateguard-demo-run}"
SOURCE="${SOURCE:-}"
SERVE=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --live-root) LIVE_ROOT="$2"; shift 2 ;;
    --run-dir) RUN_DIR="$2"; shift 2 ;;
    --source) SOURCE="$2"; shift 2 ;;
    --no-serve) SERVE=0; shift ;;
    -h|--help)
      echo "Usage: $0 [--live-root DIR] [--run-dir DIR] [--source D_LIVE] [--no-serve]"
      exit 0
      ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -n "$SOURCE" ]]; then
  bash "$REPO/scripts/setup_live_tree.sh" --live-root "$LIVE_ROOT" --source "$SOURCE"
else
  bash "$REPO/scripts/setup_live_tree.sh" --live-root "$LIVE_ROOT"
fi

case "$RUN_DIR" in
  /|/home|/home/ubuntu|/tmp) echo "refusing unsafe RUN_DIR: $RUN_DIR" >&2; exit 2 ;;
esac

TARGET="$REPO/examples/power_gateway/target.json"
if [[ ! -f "$TARGET" ]]; then
  echo "missing $TARGET" >&2
  exit 2
fi
TMP_TARGET="$(mktemp)"
python3 - "$TARGET" "$LIVE_ROOT" "$TMP_TARGET" <<'PY'
import json
import sys

src, live_root, dst = sys.argv[1:]
with open(src, encoding="utf-8") as handle:
    target = json.load(handle)
target["launch_info"]["live_root"] = live_root
target["launch_info"]["launcher"] = "C-demo-fixture"
target["launch_info"]["evidence_kind"] = "fixture"
with open(dst, "w", encoding="utf-8") as handle:
    json.dump(target, handle, ensure_ascii=False, indent=2)
    handle.write("\n")
PY

cd "$REPO"
rm -rf "$RUN_DIR"
PYTHONPATH="$REPO/src" python3 -m gateguard.cli scenario run \
  --manifest "$REPO/04_D_正常数据/data/manifests/normal/scenario-normal-startup-sampling.json" \
  --out "$RUN_DIR" \
  --target "$TMP_TARGET" \
  --mode control
rm -f "$TMP_TARGET"

echo "run: $RUN_DIR"
if [[ "$SERVE" -eq 1 ]]; then
  echo "serving read-only panel on 127.0.0.1:5000 (Ctrl+C to stop)"
  PYTHONPATH="$REPO/src" python3 -m gateguard.cli web serve --run "$RUN_DIR" --host 127.0.0.1 --port 5000
fi
