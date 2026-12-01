#!/usr/bin/env python3
"""Compatibility entry for the real isolated Linux acceptance runner."""
import argparse
import os
from pathlib import Path
import sys
import uuid
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gateguard.linuxlab import run_lab

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", default="runs/joint-" + uuid.uuid4().hex[:10])
    p.add_argument("--uid", type=int, default=int(os.environ.get("SUDO_UID", "0")))
    p.add_argument("--gid", type=int, default=int(os.environ.get("SUDO_GID", "0")))
    p.add_argument("--approve-lab", required=True, metavar="OPERATOR")
    a = p.parse_args()
    raise SystemExit(run_lab(a.out, a.uid, a.gid, a.approve_lab))
