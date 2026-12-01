#!/usr/bin/env bash
# Ubuntu dependency/build entry. Does not alter boot parameters or enable units.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$(uname -m)" != x86_64 ]]; then
  echo 'This release has been tested on x86_64 only.' >&2; exit 2
fi
sudo apt-get update
sudo apt-get install -y clang llvm libbpf-dev libelf-dev zlib1g-dev btrfs-progs pkg-config build-essential python3-venv linux-tools-common
if ! command -v bpftool >/dev/null || ! bpftool version >/dev/null 2>&1; then
  echo 'Install a working bpftool for this kernel before building.' >&2; exit 2
fi
python3 -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ required"'
python3 -m venv "$REPO/.venv"
"$REPO/.venv/bin/python" -m pip install -e "$REPO[test]"
if ! grep -q " bpf_path_d_path$" /proc/kallsyms; then
  echo "Missing bpf_path_d_path: this backend requires Linux 6.12+ with BPF LSM support." >&2; exit 2
fi
make -C "$REPO/src/gateguard/bpf" -j2
make -C "$REPO/src/gateguard/collector" -j2
echo 'Build complete. See README for the fresh-sandbox lab run command.'
