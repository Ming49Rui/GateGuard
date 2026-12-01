#!/usr/bin/env bash
# Render C-owned systemd unit templates. Does not install or enable them.
#
# Usage:
#   REPO=/home/ubuntu/GateGuard \
#   LIVE_ROOT=/home/ubuntu/gg-sandbox/mnt/live \
#   RUN_DIR=/tmp/c-run-001 \
#   bash deploy/render_units.sh
#
# Override COLLECTOR_USER/WEB_USER/GUARD_EXEC/PYTHON/PORT as needed.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${REPO:-$(cd "$HERE/.." && pwd)}"
PYTHON="${PYTHON:-$(command -v python3)}"
LIVE_ROOT="${LIVE_ROOT:-}"
RUN_DIR="${RUN_DIR:-}"
COLLECTOR_USER="${COLLECTOR_USER:-collector}"
COLLECTOR_GROUP="${COLLECTOR_GROUP:-collector}"
WEB_USER="${WEB_USER:-gateguard-web}"
WEB_GROUP="${WEB_GROUP:-gateguard-web}"
GUARD_EXEC="${GUARD_EXEC:-/usr/local/libexec/gateguard/guard}"
PORT="${PORT:-5000}"
INTERVAL="${INTERVAL:-1}"
OUT="$HERE/generated"

if [[ -z "$LIVE_ROOT" || -z "$RUN_DIR" ]]; then
  echo "set LIVE_ROOT and RUN_DIR (see header)" >&2
  exit 2
fi
if [[ ! -d "$REPO/src/gateguard" ]]; then
  echo "REPO does not look like the GateGuard repo: $REPO" >&2
  exit 2
fi

mkdir -p "$OUT"

render() {
  local src="$1" dst="$2"
  sed \
    -e "s|@REPO@|$REPO|g" \
    -e "s|@PYTHON@|$PYTHON|g" \
    -e "s|@LIVE_ROOT@|$LIVE_ROOT|g" \
    -e "s|@RUN_DIR@|$RUN_DIR|g" \
    -e "s|@COLLECTOR_USER@|$COLLECTOR_USER|g" \
    -e "s|@COLLECTOR_GROUP@|$COLLECTOR_GROUP|g" \
    -e "s|@WEB_USER@|$WEB_USER|g" \
    -e "s|@WEB_GROUP@|$WEB_GROUP|g" \
    -e "s|@GUARD_EXEC@|$GUARD_EXEC|g" \
    -e "s|@PORT@|$PORT|g" \
    -e "s|@INTERVAL@|$INTERVAL|g" \
    "$src" > "$dst"
}

render "$HERE/gateguard-collector.service.in" "$OUT/gateguard-collector.service"
render "$HERE/gateguard-web.service.in" "$OUT/gateguard-web.service"
render "$HERE/gateguard-guard.service.in" "$OUT/gateguard-guard.service"

echo "rendered units in $OUT"
for unit in "$OUT"/*.service; do
  echo "--- $unit"
  if command -v systemd-analyze >/dev/null 2>&1; then
    systemd-analyze verify "$unit" 2>&1 || true
  fi
done

echo
echo "Not installed. Review, then copy to /etc/systemd/system/ as root."
echo "Collector unit is a fixture/dev unit; replace it when A's real collector is available."
