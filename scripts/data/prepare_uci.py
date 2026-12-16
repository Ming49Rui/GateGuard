"""Reproduce the CC BY 4.0 UCI 235 daily replay from the official ZIP."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import zipfile

ARCHIVE_SHA = "9f84b46ade8a2d8e1286ec4b2b6c2987a45a755c59f263be3b3b3d10dfbda3ff"
OUTPUT = Path("data/public/uci235-20061217.jsonl")


def convert(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != ARCHIVE_SHA:
        raise ValueError("unexpected source archive")
    # The source has local wall times, with no zone column. France in December uses CET.
    start = datetime(2006, 12, 17, tzinfo=timezone(timedelta(hours=1)))
    minutes = []
    with zipfile.ZipFile(path) as z, z.open("household_power_consumption.txt") as stream:
        for row in csv.DictReader(io.TextIOWrapper(stream, encoding="ascii"), delimiter=";"):
            if row["Date"] != "17/12/2006":
                continue
            expected = start + timedelta(minutes=len(minutes))
            if row["Time"] != expected.strftime("%H:%M:%S"):
                raise ValueError("missing or duplicated minute")
            values = [Decimal(row[k]) for k in ("Voltage", "Global_intensity", "Global_active_power")]
            if not all(v.is_finite() and v >= 0 for v in values):
                raise ValueError("invalid reading")
            minutes.append(values)
            if len(minutes) == 1440:
                break
    if len(minutes) != 1440:
        raise ValueError("incomplete day")
    result = []
    for offset in range(0, 1440, 15):
        cols = zip(*minutes[offset:offset+15])
        v, i, p = [float(round(sum(col)/15, digits)) for col, digits in zip(cols,(3,3,4))]
        result.append(dict(device_id="meter-01", source_time=(start+timedelta(minutes=offset)).isoformat(),
                           source_type="public_replay", quality="valid", voltage_v=v,
                           current_a=i, active_power_kw=p))
    print("minute integration (kWh)", sum(x[2] for x in minutes)/60)
    return "".join(json.dumps(r, sort_keys=True)+"\n" for r in result).encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    data = convert(args.archive)
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    OUTPUT.write_bytes(data)
    print(OUTPUT, hashlib.sha256(data).hexdigest())
