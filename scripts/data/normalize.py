"""Compatibility CLI for the shared F normalizer."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from gateguard.data.normalize import *
if __name__ == "__main__":
    raise SystemExit(main())
