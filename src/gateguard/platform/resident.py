"""One private, runner-owned BPF attachment. Only one experiment owns the pipes at a time."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import subprocess
import time


class Channel:
    def __init__(self, pid, write_fd, read_fd):
        self.pid = pid
        self.write_fd = write_fd
        self.read_fd = read_fd
        self.buffer = bytearray()
        self.epoch = None

    def poll(self):
        listener = select.poll()
        listener.register(self.read_fd, select.POLLHUP | select.POLLERR)
        return 1 if listener.poll(0) else None

    def request(self, command, prefix):
        if command:
            data = (command+"\n").encode()
            if len(data) >= 4096 or os.write(self.write_fd, data) != len(data):
                raise RuntimeError("invalid guard command")
        deadline = time.monotonic() + 12
        while b"\n" not in self.buffer:
            if not select.select([self.read_fd], [], [], max(0, deadline-time.monotonic()))[0]:
                raise TimeoutError("shared guard did not respond")
            chunk = os.read(self.read_fd, 65536)
            if not chunk:
                raise RuntimeError("shared guard disconnected")
            self.buffer.extend(chunk)
        line, _, self.buffer = self.buffer.partition(b"\n")
        reply = line.decode()
        if not reply.startswith(prefix):
            raise RuntimeError("shared guard: " + reply[:120])
        return reply

    def update(self, folder):
        reply = self.request("GROUP "+str(folder), "GROUP_OK ")
        epoch = int(reply.split()[1].split("=")[1])
        if self.epoch is not None and epoch != self.epoch+1:
            raise RuntimeError("unexpected policy generation")
        self.epoch = epoch
        return epoch

    def audit(self):
        line = self.request("AUDIT", "AUDIT")
        events = []
        while line.startswith("AUDIT "):
            events.append(json.loads(line[6:]))
            line = self.request(None, "AUDIT")
        if line != "AUDIT_DONE lost=0":
            raise RuntimeError("incomplete shared audit")
        return events

    def clear(self):
        self.request("CLEAR", "CLEARED")
        if self.audit():
            raise RuntimeError("unconsumed events from previous experiment")


class Resident(Channel):
    def __init__(self):
        binary = Path(__file__).resolve().parents[1]/"bpf/guard_shared"
        proc = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.proc = proc
        super().__init__(proc.pid, proc.stdin.fileno(), proc.stdout.fileno())
        try:
            self.request(None, f"READY pid={proc.pid}")
        except BaseException:
            self.close()
            raise

    def close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()


@contextmanager
def attached(args):
    if args:
        channel = Channel(*map(int, args))
        os.set_inheritable(channel.write_fd, False)
        os.set_inheritable(channel.read_fd, False)
        yield channel
    else:
        resident = Resident()
        try:
            yield resident
        finally:
            resident.close()
