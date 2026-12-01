#!/usr/bin/env bash
# Portable offline demo. The output must be a new directory.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$REPO/src${PYTHONPATH:+:$PYTHONPATH}"
exec "${PYTHON:-python3}" -m gateguard demo "$@"
