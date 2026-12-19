"""Local Modbus TCP replay and separate collector, analyzer and reporter processes."""
import argparse
import hashlib
from datetime import datetime, timedelta
from decimal import Decimal
from collections import Counter
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import socket
import socketserver
import struct
import subprocess
import sys
from threading import Thread
import time

from .gateway import Gateway, utc_now

HOST = "127.0.0.1"
PUBLIC_FILE = "uci235-20061217.jsonl"
PUBLIC_HASH = "699aff745f943de82f0b0746bd3bcd02dcd87018dc8b86bcf394f8eedeb8f27c"
QUALITY = ("valid", "missing", "invalid")
VALUES = ("voltage_v", "current_a", "active_power_kw")
# FC04: each indexed sample occupies seven input registers, starting at zero.
HEADER = struct.Struct(">HHHB")
BLOCK = struct.Struct(">Hfff")
WIDTH = BLOCK.size // 2


def receive(sock, n):
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("incomplete Modbus frame")
        data.extend(chunk)
    return data


class Meter:
    def __init__(self, port, on_retry=None, timestamps=None):
        self.timestamps = timestamps
        self.port, self.on_retry = port, on_retry
        self.index = 0

    def read(self, unit):
        if unit not in (1, 2) or self.index >= 65536 // WIDTH:
            raise ValueError("invalid replay address")
        tx = self.index + 1
        frame = HEADER.pack(tx, 0, 6, unit) + struct.pack(">BHH", 4, self.index * WIDTH, WIDTH)
        for attempt in range(3):
            try:
                with socket.create_connection((HOST, self.port), timeout=2) as sock:
                    sock.sendall(frame)
                    reply = HEADER.unpack(receive(sock, HEADER.size))
                    if reply != (tx, 0, BLOCK.size + 3, unit):
                        raise ValueError("unexpected Modbus response header")
                    if receive(sock, 2) != bytes((4, BLOCK.size)):
                        raise ValueError("unexpected function or byte count")
                    quality, *values = BLOCK.unpack(receive(sock, BLOCK.size))
                break
            except OSError:
                if attempt == 2:
                    raise
                if self.on_retry:
                    self.on_retry(self.index, attempt + 1)
                time.sleep(.05 * (attempt + 1))
        if quality >= len(QUALITY) or not all(map(math.isfinite, values)):
            raise ValueError("invalid meter data")
        self.index += 1
        origin = {}
        if self.timestamps:
            origin = dict(source_time=self.timestamps[self.index-1], source_type="public_replay")
        return {**origin, "quality": QUALITY[quality], **{
            name: None if quality == 1 else round(value, digits)
            for name, value, digits in zip(VALUES, values, (3, 3, 4))}}


@contextmanager
def simulator(rows, disconnect_at=None):
    blocks = []
    for row in rows:
        code = QUALITY.index(row["quality"])
        if row["device_id"] not in ("meter-01", "meter-02"):
            raise ValueError("unsupported meter")
        values = [0.0 if code == 1 else float(row[k]) for k in VALUES]
        blocks.append(BLOCK.pack(code, *values))
    dropped = set()

    class Device(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.settimeout(2)
            try:
                tx, proto, length, unit = HEADER.unpack(receive(self.request, HEADER.size))
                if (proto, length) != (0, 6) or unit not in (1, 2):
                    return
                fn, start, count = struct.unpack(">BHH", receive(self.request, 5))
                index, offset = divmod(start, WIDTH)
                if (fn != 4 or count != WIDTH or offset or index >= len(blocks)
                        or rows[index]["device_id"] != f"meter-{unit:02d}"):
                    self.request.sendall(HEADER.pack(tx, 0, 3, unit) + bytes([fn | 128, 1 if fn != 4 else 2]))
                    return
                if index == disconnect_at and index not in dropped:
                    dropped.add(index)
                    return
                self.request.sendall(HEADER.pack(tx, 0, 3 + BLOCK.size, unit)
                                     + bytes([4, BLOCK.size]) + blocks[index])
            except OSError:
                return

    with socketserver.TCPServer((HOST, 0), Device) as server:
        thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join()


class Demand:
    """Quarter-hour mean kW integrated only across valid measured intervals."""
    def __init__(self):
        self.energy = Decimal(0)
        self.peak = -1
        self.peak_at = None
        self.previous = None
        self.streak = self.longest = self.episodes = 0

    def update(self, row):
        stamp = datetime.fromisoformat(row["source_time"])
        if self.previous and stamp <= self.previous:
            raise ValueError("non-increasing interval timestamp")
        if not self.previous or stamp - self.previous != timedelta(minutes=15):
            self.streak = 0
        self.previous = stamp
        if row["quality"] != "valid":
            self.streak = 0
            return
        kw = row["active_power_kw"]
        self.energy += Decimal(str(kw)) / 4
        if kw > self.peak:
            self.peak, self.peak_at = kw, stamp.strftime("%H:%M")
        self.streak = self.streak + 1 if kw >= 3 else 0
        self.longest = max(self.longest, self.streak)
        if self.streak == 2:
            self.episodes += 1

    def summary(self):
        return dict(energy_kwh=float(round(self.energy, 4)), peak_kw=self.peak if self.peak_at else None,
                    peak_at=self.peak_at, high_periods=self.episodes,
                    longest_minutes=self.longest*15 if self.longest >= 2 else 0,
                    high_now=self.streak >= 2)


def worker(role, root, port, count, pipeline=False):
    done = offset = 0
    seen = set()
    quality = Counter()
    voltage_sum = 0.0
    demand = Demand()
    if role == "collector":
        def retry(index, attempt):
            with (root / "logs/collector.log").open("a", encoding="utf8") as out:
                print(json.dumps(dict(event="retry", ts=utc_now(), index=index, attempt=attempt)), file=out)
        gateway = Gateway(root, meter=Meter(port, retry))
        config = gateway.load_config()
        order = config["poll_order"]
        gateway.meter.timestamps = config.get("interval_times")
    if pipeline:
        print("ready", flush=True)
    while done < count:
        target = int(input()) if pipeline else count
        if not done < target <= count:
            raise ValueError("invalid batch boundary")
        if role == "collector":
            for device_id in order[done:target]:
                gateway.device_id = device_id
                gateway.sample_once(cached_config=config if pipeline and os.getenv("GG_CACHE_CONFIG") == "1" else None)
                if os.getenv("GG_POWER_PACED") == "1":
                    time.sleep(.1)
        elif role == "analyzer":
            with (root / "telemetry/readings.jsonl").open("rb") as stream:
                stream.seek(offset)
                for _ in range(done, target):
                    line = stream.readline()
                    if not line.endswith(b"\n"):
                        raise ValueError("incomplete batch")
                    row = json.loads(line)
                    if row["record_id"] in seen:
                        raise ValueError("duplicated readings")
                    seen.add(row["record_id"])
                    if row["source_type"] == "public_replay":
                        demand.update(row)
                    quality[row["quality"]] += 1
                    if row["quality"] == "valid":
                        voltage_sum += row["voltage_v"]
                offset = stream.tell()
                if target == count and stream.read(1):
                    raise ValueError("extra readings")
            stats = dict(total=target, quality=quality,
                         mean_voltage_v=round(voltage_sum/quality["valid"], 3) if quality["valid"] else None)
            if demand.previous:
                stats["demand"] = demand.summary()
            (root / "analysis/summary.json").write_text(json.dumps(stats), encoding="utf8")
        else:
            stats = json.loads((root / "analysis/summary.json").read_bytes())
            if stats["total"] != target:
                raise ValueError("stale summary")
            q = stats["quality"]
            mean = stats["mean_voltage_v"]
            d = stats.get("demand")
            title = "合成电表回放"
            if d:
                title = (f"UCI 235 家庭用电实测回放 · 2006-12-17 CET\n累计 {d['energy_kwh']} kWh，"
                         f"峰值 {d['peak_kw']} kW（{d['peak_at']}），持续高负荷 {d['high_periods']} 段，"
                         f"最长 {d['longest_minutes']} 分钟")
            (root / "reports/summary.txt").write_text(
                f"{title}，共 {stats['total']} 条\n有效 {q.get('valid',0)} 条，缺测 {q.get('missing',0)} 条，"
                f"无效 {q.get('invalid',0)} 条\n有效读数平均电压 {str(mean)+' V' if mean is not None else '暂无'}\n",
                encoding="utf8")
        done = target
        if pipeline:
            print(done, flush=True)
    if pipeline:
        if input() != "finish":
            raise ValueError("incomplete pipeline")
    else:
        print(os.getpid())


def replay(source, root, disconnect_at=None, *, run_pipeline=None):
    raw = source.read_bytes()
    public = hashlib.sha256(raw).hexdigest() == PUBLIC_HASH
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if not public and (source.name == PUBLIC_FILE or any(r.get("source_type") != "synthetic" for r in rows)):
        raise ValueError("unverified public replay source")
    if not 0 < len(rows) <= 65536 // WIDTH:
        raise ValueError("sample count outside replay range")
    if disconnect_at is not None and not 0 <= disconnect_at < len(rows):
        raise ValueError("disconnect index outside replay range")
    root.mkdir(parents=True, exist_ok=False)
    gateway = Gateway(root)
    gateway.prepare_layout()
    config = gateway.load_config()
    config["devices"] = [dict(device_id=f"meter-{i:02d}", bus="modbus-tcp", address=i) for i in (1, 2)]
    config["poll_order"] = [r["device_id"] for r in rows]
    if public:
        config["devices"] = config["devices"][:1]
        config["interval_times"] = [r["source_time"] for r in rows]
    gateway.config_path.write_text(json.dumps(config), encoding="utf8")
    (root / "analysis").mkdir()
    for path in ("analysis/summary.json", "reports/summary.txt"):
        (root / path).touch()
    pids = {}
    with simulator(rows, disconnect_at) as port:
        commands = {role: [sys.executable, "-m", "gateguard.power", "--worker", role,
                           "--out", str(root), "--port", str(port), "--count", str(len(rows))]
                    for role in ("collector", "analyzer", "reporter")}
        if run_pipeline:
            pids = run_pipeline(root, commands, len(rows))
        else:
            for role, cmd in commands.items():
                pids[role] = int(subprocess.check_output(cmd, timeout=120))
    result = dict(transport="Modbus TCP", source=source.name, synthetic=not public, enforced=False,
                  pids=pids, disconnect_at=disconnect_at, **json.loads((root/"analysis/summary.json").read_bytes()))
    (root/"experiment.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=Path("data/inputs/pwr-n2-holdout-001/readings.jsonl"))
    parser.add_argument("--disconnect-at", type=int)
    parser.add_argument("--worker", choices=("collector","analyzer","reporter"), help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--count", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--pipeline", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.out, args.port, args.count, args.pipeline)
    else:
        print(json.dumps(replay(args.source, args.out, args.disconnect_at), indent=2))
