"""Read only known, hash-pinned replay windows. No network at runtime."""
import hashlib
import json
import os
from pathlib import Path

from ..power import PUBLIC_FILE, PUBLIC_HASH

DATA = Path(__file__).resolve().parents[3] / "data"
DIGEST = {
    "uci235": PUBLIC_HASH,
    "synthetic": "6f40ac0a9ba89f7db5eba4a9ca0b3469c48675e4465efce72e14216b27f55208",
    "ett": "d6f412bd92f408b1180cc668f9804ee6cbdfa08125ad83f1195790111a24efda",
    "kelmarsh": "c9856d2340405edfb02d0f8b176ce7f7255d8e07ca129fc0e2f96020b771f5a2",
}


def samples(dataset):
    if dataset not in DIGEST:
        raise ValueError("未知回放数据集")
    folder = Path(os.getenv("GG_ENERGY_DIR", DATA/"energy"))
    if os.name=="nt" and not folder.exists() and "GG_ENERGY_DIR" not in os.environ:
        folder = DATA.parent/"artifacts/energy"
    path = {"uci235":DATA/"public"/PUBLIC_FILE,
            "synthetic":DATA/"inputs/pwr-n2-holdout-001/readings.jsonl"}.get(dataset, folder/(dataset+".jsonl"))
    try:
        raw = path.read_bytes().replace(b"\r\n",b"\n")
    except OSError as e:
        raise ValueError("请先导入已登记的回放数据集") from e
    if hashlib.sha256(raw).hexdigest()!=DIGEST[dataset]:
        raise ValueError("回放数据校验失败")
    return [json.loads(line) for line in raw.splitlines()]
