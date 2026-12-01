#!/usr/bin/env bash
# Render and optionally install C-owned systemd units.
# Default is render-only; actual install/enable requires root and explicit flags.

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
DO_INSTALL=0
DO_ENABLE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --install) DO_INSTALL=1; shift ;;
    --enable) DO_ENABLE=1; DO_INSTALL=1; shift ;;
    -h|--help)
      echo "Usage: $0 [--install] [--enable]"
      echo "Env: LIVE_ROOT, RUN_DIR, PYTHON, COLLECTOR_USER, WEB_USER, GUARD_EXEC, PORT"
      exit 0
      ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "${LIVE_ROOT:-}" || -z "${RUN_DIR:-}" ]]; then
  echo "set LIVE_ROOT and RUN_DIR first" >&2
  exit 2
fi

REPO="$REPO" LIVE_ROOT="$LIVE_ROOT" RUN_DIR="$RUN_DIR" bash "$HERE/render_units.sh"

if [[ "$DO_INSTALL" -eq 0 ]]; then
  echo
  echo "render-only. Re-run with --install (as root) to copy units."
  exit 0
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "--install requires root" >&2
  exit 2
fi

for unit in "$HERE"/generated/*.service; do
  install -m 0644 "$unit" "/etc/systemd/system/$(basename "$unit")"
done
systemctl daemon-reload

if [[ "$DO_ENABLE" -eq 1 ]]; then
  # Guard is A-owned and is deliberately not enabled here.
  systemctl enable --now gateguard-collector.service gateguard-web.service
  echo "enabled collector/web; guard unit not enabled (A-owned)."
else
  echo "installed units; not enabled. Review before enabling."
fi
