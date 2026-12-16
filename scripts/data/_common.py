"""Keep the standalone data tools on the same validation rules as the runtime."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from gateguard.data.common import *  # noqa: E402,F401,F403
