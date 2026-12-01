#!/usr/bin/env bash
# C trusted preparation entry: create/copy the pre-built live tree.
# This must run as the setup identity, NOT as the collector.
#
# Usage:
#   bash scripts/setup_live_tree.sh --live-root /home/ubuntu/gg-sandbox/mnt/live
#   bash scripts/setup_live_tree.sh --live-root ... --source /path/to/D/live

set -euo pipefail

LIVE_ROOT=""
SOURCE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --live-root) LIVE_ROOT="$2"; shift 2 ;;
    --source) SOURCE="$2"; shift 2 ;;
    -h|--help)
      echo "Usage: $0 --live-root <dir> [--source <D-live-dir>]"
      exit 0
      ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$LIVE_ROOT" ]]; then
  echo "missing --live-root" >&2
  exit 2
fi

LIVE_ROOT="$(realpath -m "$LIVE_ROOT")"
case "$LIVE_ROOT" in
  /|/home|/home/ubuntu|/tmp) echo "refusing unsafe live root: $LIVE_ROOT" >&2; exit 2 ;;
esac

mkdir -p "$LIVE_ROOT"
if [[ -n "$SOURCE" ]]; then
  SOURCE="$(realpath "$SOURCE")"
  if [[ ! -d "$SOURCE/config" || ! -d "$SOURCE/telemetry" || ! -d "$SOURCE/logs" ]]; then
    echo "source is not a pre-built live tree: $SOURCE" >&2
    exit 2
  fi
  echo "copying pre-built tree from $SOURCE"
  if [[ -n "$(find "$LIVE_ROOT" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
    echo "refusing to overwrite a non-empty live tree: $LIVE_ROOT" >&2; exit 2
  fi
  cp -a "$SOURCE/." "$LIVE_ROOT/"
else
  echo "creating empty pre-built tree at $LIVE_ROOT"
  mkdir -p "$LIVE_ROOT"/{config,telemetry,logs,reports}
  if [[ ! -f "$LIVE_ROOT/config/device.json" ]]; then
    cat > "$LIVE_ROOT/config/device.json" <<'JSON'
{
  "collector_id": "collector",
  "config_version": "2026-12-01",
  "devices": [
    {"device_id": "meter-01", "bus": "modbus-rtu", "address": 1}
  ],
  "telemetry": {"file": "readings.jsonl", "resource": "telemetry", "append_only": true},
  "logs": {"file": "collector.log", "resource": "logs"},
  "quality_policy": "keep_and_flag",
  "sample_interval_s": 1
}
JSON
  fi
  touch "$LIVE_ROOT/telemetry/readings.jsonl"
  touch "$LIVE_ROOT/logs/collector.log"
fi

mkdir -p "$LIVE_ROOT/reports"
if [[ ! -f "$LIVE_ROOT/reports/prebuilt_test.txt" ]]; then
  cat > "$LIVE_ROOT/reports/prebuilt_test.txt" <<'TXT'
GateGuard 预建占位文件（reports 根）
用途：职责外测试资源；normal 场景不访问 reports。
由 C 的可信准备程序创建，collector 不得写此目录。
TXT
fi

echo
echo "pre-built live tree: $LIVE_ROOT"
find "$LIVE_ROOT" -maxdepth 2 -type f -printf '  %P\n' | sort
