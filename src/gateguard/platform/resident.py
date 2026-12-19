"""One private, runner-owned BPF attachment. Only one experiment owns the pipes at a time."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import re
import uuid
import socket
import subprocess
import time


ROLE = re.compile(r"[a-z][a-z0-9_]{0,24}")


def group_path(token, role):
    if not re.fullmatch("[0-9a-f]{32}", token) or not ROLE.fullmatch(role):
        raise ValueError("invalid power group")
    return Path("/sys/fs/cgroup") / f"gg-shared-{token}-{role}"


class Protection:
    """A private per-experiment bpffs lease. Never sweep unrelated pins or groups."""

    def __init__(self, state, run_id, token):
        if not all(re.fullmatch("[0-9a-f]{32}", s) for s in (run_id, token)):
            raise ValueError("invalid protection record")
        self.marker = state / "active-power.json"
        self.folder = Path("/sys/fs/bpf") / ("gg-power-" + token)
        self.run_id, self.token = run_id, token

    @classmethod
    def pending(cls, state):
        try:
            record = json.loads((state / "active-power.json").read_bytes())
        except FileNotFoundError:
            return None
        return cls(state, record["run_id"], record["token"])

    @classmethod
    def begin(cls, state, run_id, links):
        import ctypes
        from ..live import atomic_json
        if len(links) != 2 or cls.pending(state):
            raise RuntimeError("incomplete links or pending cleanup")
        pin = ctypes.CDLL("libbpf.so.1", use_errno=True).bpf_obj_pin
        pin.argtypes = (ctypes.c_int, ctypes.c_char_p)
        lease = cls(state, run_id, uuid.uuid4().hex)
        atomic_json(lease.marker, dict(run_id=run_id, token=lease.token))
        try:
            lease.folder.mkdir(mode=0o700)
            for i, fd in enumerate(links):
                if pin(fd, os.fsencode(lease.folder / str(i))) != 0:
                    err = ctypes.get_errno()
                    raise OSError(err, os.strerror(err))
        except BaseException:
            lease.finish()
            raise
        return lease

    def drain(self):
        # Recovery must find new roles even if the process died before GROUP.
        prefix = f"gg-shared-{self.token}-"
        for cg in Path("/sys/fs/cgroup").glob(prefix + "*"):
            if not ROLE.fullmatch(cg.name[len(prefix):]) or cg.is_symlink():
                continue
            try:
                if (cg / "cgroup.procs").read_text().strip():
                    with (cg / "cgroup.kill").open("w") as sink:
                        sink.write("1")
                deadline = time.monotonic() + 5
                while "populated 1" in (cg / "cgroup.events").read_text():
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"busy power group {cg.name}")
                    time.sleep(.025)
                cg.rmdir()
            except FileNotFoundError:
                if cg.exists():
                    raise

    def finish(self):
        self.drain()
        for i in range(2):
            (self.folder / str(i)).unlink(missing_ok=True)
        try:
            self.folder.rmdir()
        except FileNotFoundError:
            pass
        self.marker.unlink()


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

    def update(self, folder, roles=None):
        folder = Path(folder)
        entries = list(folder.iterdir())
        names = {p.name for p in entries}
        if (not 1 <= len(entries) <= 8 or any(not ROLE.fullmatch(p.name)
                or p.is_symlink() or not p.is_file() for p in entries)
                or (roles is not None and set(roles) != names)):
            raise ValueError("invalid shared service registry")
        if not folder.is_absolute() or folder.is_symlink() or not str(folder).isprintable():
            raise ValueError("invalid policy folder")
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
        self.links = []
        rx, tx = socket.socketpair()
        with rx, tx:
            fd = tx.fileno()
            proc = subprocess.Popen([binary, str(fd)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    bufsize=0, pass_fds=(fd,))
            tx.close()
            self.proc = proc
            super().__init__(proc.pid, proc.stdin.fileno(), proc.stdout.fileno())
            try:
                rx.settimeout(12)
                marker, self.links, flags, _ = socket.recv_fds(rx, 1, 2, socket.MSG_CMSG_CLOEXEC)
                if marker != b"G" or len(self.links) != 2 or flags & socket.MSG_CTRUNC:
                    raise RuntimeError("kernel link transfer failed")
                for link in self.links:
                    os.set_inheritable(link, False)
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
        while self.links:
            os.close(self.links.pop())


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
