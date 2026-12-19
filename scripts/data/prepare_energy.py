"""Extract deterministic, non-interpolated ETTm1 and Kelmarsh-1 windows."""
import argparse
import csv
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path

SOURCES = {
    "ett": ("2016-07-01", 15, 96, "ett-01", {**{k:k for k in ("HUFL","HULL","MUFL","MULL","LUFL","LULL")}, "OT":"oil_temperature"}),
    "kelmarsh": ("2020-01-01", 10, 90, "kelmarsh-01", {"Power (kW)":"active_power_kw","Wind speed (m/s)":"wind_speed_ms"}),
}


def extract(source, dataset):
    start, step, size, device, keys = SOURCES[dataset]
    with source.open(encoding="utf-8-sig", newline="") as fp:
        if dataset == "kelmarsh":
            preamble = "".join(next(fp) for _ in range(9))
            if "# Turbine: Kelmarsh 1" not in preamble or "# Time zone: UTC" not in preamble:
                raise ValueError("unexpected SCADA source")
        rows = csv.DictReader(fp)
        result = []
        for i in range(size):
            r = next(rows, None)
            stamp = datetime.fromisoformat(start) + timedelta(minutes=i*step)
            if not r or r.get("date" if dataset == "ett" else "# Date and time") != str(stamp):
                raise ValueError("incomplete or unexpected interval")
            result.append(dict(source_time=stamp.isoformat()+("Z" if dataset == "kelmarsh" else ""),
                               device_id=device, quality="valid", source_type=dataset,
                               **{alias:float(r[k]) for k,alias in keys.items()}))
    return "".join(json.dumps(r, allow_nan=False, sort_keys=True)+"\n" for r in result).encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=SOURCES)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--out", type=Path, default=Path("artifacts/energy"))
    args = parser.parse_args()
    raw = extract(args.csv, args.dataset)
    args.out.mkdir(parents=True, exist_ok=True)
    print(hashlib.sha256(raw).hexdigest())
    (args.out/(args.dataset+".jsonl")).write_bytes(raw)

