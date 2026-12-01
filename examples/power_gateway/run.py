#!/usr/bin/env python3
"""Run the simulated collector without installing the package.

Usage:
    python examples/power_gateway/run.py --root /tmp/gg-gateway --once
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gateguard.gateway import Gateway  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="GateGuard simulated power gateway")
    parser.add_argument("--root", default="/tmp/gg-gateway", help="gateway data root")
    parser.add_argument("--device-id", help="override device_id")
    parser.add_argument("--once", action="store_true", help="write one sample and exit")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds between samples")
    parser.add_argument("--iterations", type=int, help="number of samples (default: forever unless --once)")
    args = parser.parse_args()

    gateway = Gateway(args.root, device_id=args.device_id)
    gateway.ensure_layout()
    if args.once:
        record = gateway.sample_once()
        print(record)
        return 0

    iterations = args.iterations
    count = gateway.run(iterations=iterations, interval_s=args.interval)
    print(f"wrote {count} sample(s) under {gateway.root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
