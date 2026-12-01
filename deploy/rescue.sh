#!/usr/bin/env bash
# C rescue planner.
#
# Real recovery requires A's freeze/terminate/wait and B's Incident/RecoveryReport.
# This script only prints the required sequence and refuses to perform a
# destructive cutover until those interfaces exist.

set -euo pipefail

LIVE_ROOT=""
SNAPSHOT=""
SERVICE="gateguard-collector.service"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --live-root) LIVE_ROOT="$2"; shift 2 ;;
    --snapshot) SNAPSHOT="$2"; shift 2 ;;
    --service) SERVICE="$2"; shift 2 ;;
    -h|--help)
      echo "Usage: $0 --live-root DIR --snapshot DIR [--service UNIT]"
      exit 0
      ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$LIVE_ROOT" || -z "$SNAPSHOT" ]]; then
  echo "missing --live-root or --snapshot" >&2
  exit 2
fi

cat <<EOF
rescue plan (NOT executed):
  1. A: freeze $SERVICE's cgroup and confirm frozen=1
  2. C: save evidence, stop $SERVICE, wait for process exit and populated=0
  3. C: release old files/cwd/mmap/listeners; verify no references to $LIVE_ROOT
  4. C: switch $LIVE_ROOT from $SNAPSHOT into a new writable subvolume
  5. A/B: create new instance_id, Bindings and reinstall protection
  6. C: start $SERVICE only after protection is installed
  7. C: check new samples/files/metadata and emit RecoveryReport

BLOCKED: A's Cgroup.freeze/terminate/wait and B's Incident/RecoveryReport are not available.
This script will not stop, mount, or delete anything.
EOF
exit 3
