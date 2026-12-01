"""Local workflow dashboard and authenticated SSH stream.

Passwords are obtained interactively and remain in memory. SSH host keys must
already be trusted. Only fixed session actions are forwarded on the existing SSH channel; no arbitrary shell input is exposed.
"""
from __future__ import annotations
import getpass
import json
from pathlib import Path
import shlex
import stat
import threading
import uuid

from .live import atomic_json, now


class RemoteSession:
    def __init__(self, args, password):
        self.args, self.password = args, password
        self.root = Path(args.out or ("artifacts/live-" + uuid.uuid4().hex[:10])).resolve()
        self.root.mkdir(parents=True, exist_ok=False)
        self.run_dir = self.root / "run"; self.run_dir.mkdir()
        self.view_path = self.root / "live.json"
        self.client = None
        self.command_stdin = None
        self.sent = {}
        self.lock = threading.RLock()
        self.last = {"view_kind": "live", "live_enabled": True, "run_dir": str(self.run_dir),
            "metadata": {}, "target": {}, "launch": {}, "evidence_kind": "unknown", "fixture": False,
            "events": [], "outcomes": [], "decisions": [], "telemetry": [], "rules": [], "profile": None,
            "initial": {}, "final": {}, "manifest": {}, "gateway_health": None, "incident": None,
            "snapshot": None, "recovery": None, "damage": None, "workflow": None,
            "checksums": {"status": "collecting", "checked": 0, "failed": []},
            "runtime": {"state": "connecting", "active": None, "updated_at": now(), "message": "正在连接虚拟机"}}
        self.update()

    def update(self, state=None, message=None):
        with self.lock:
            if state:
                self.last["runtime"]["state"] = state
            if message:
                self.last["runtime"]["message"] = message
            if state in ("failed", "disconnected"):
                self.last["runtime"]["active"] = None
            self.last["runtime"]["received_at"] = now()
            try:
                atomic_json(self.view_path, self.last)
            except PermissionError:
                # The display has an in-memory snapshot; a temporary Windows
                # storage lock must never tear down the SSH experiment.
                print("Live snapshot file is busy; retaining in-memory updates.", flush=True)

    def view(self):
        from .live import live_view
        with self.lock:
            return live_view(self.last)

    def submit(self, body):
        from .workflow import ACTIONS
        if not isinstance(body, dict) or body.get("action") not in ACTIONS:
            raise ValueError("unsupported action")
        with self.lock:
            request_id = body.get("request_id") or uuid.uuid4().hex
            command = {**body, "request_id": request_id}
            signature = json.dumps(command, ensure_ascii=False, sort_keys=True)
            if request_id in self.sent:
                if self.sent[request_id] != signature:
                    raise ValueError("request_id conflict")
                return {"request_id": request_id, "status": "queued"}
            allowed = (self.last.get("workflow") or {}).get("allowed_actions", [])
            if body["action"] not in allowed or self.command_stdin is None:
                raise ValueError("当前阶段不允许此操作")
            self.command_stdin.write("COMMAND " + json.dumps(command, ensure_ascii=False) + "\n")
            self.command_stdin.flush(); self.sent[request_id] = signature
            return {"request_id": request_id, "status": "queued"}

    def sync_source(self, sftp):
        # Only source code under the already-existing, user-owned checkout.
        # Never upload passwords, VM images, generated evidence or .git.
        remote = self.args.remote_repo.rstrip("/")
        if not remote.startswith("/home/") or sftp.normalize(remote) != remote:
            raise ValueError("remote-repo must be a resolved existing checkout under /home/")
        source = Path(__file__).resolve().parent
        for p in sorted(source.rglob("*")):
            if p.is_file() and p.suffix in (".py", ".html", ".css", ".js") and "__pycache__" not in p.parts:
                target = remote + "/src/gateguard/" + p.relative_to(source).as_posix()
                try:
                    sftp.stat(str(Path(target).parent).replace("\\", "/"))
                except FileNotFoundError:
                    sftp.mkdir(str(Path(target).parent).replace("\\", "/"))
                sftp.put(str(p), target)

    def download(self, sftp, remote, local):
        local.mkdir(parents=True, exist_ok=True)
        for entry in sftp.listdir_attr(remote):
            if entry.filename in (".", "..") or "/" in entry.filename or "\\" in entry.filename:
                raise ValueError("unsafe remote evidence name")
            target = local / entry.filename
            if stat.S_ISLNK(entry.st_mode):
                raise ValueError("evidence symlinks are not supported")
            if stat.S_ISDIR(entry.st_mode):
                self.download(sftp, remote + "/" + entry.filename, target)
            else:
                sftp.get(remote + "/" + entry.filename, str(target))

    def run(self):
        import paramiko
        client = paramiko.SSHClient(); self.client = client
        client.load_system_host_keys()
        known = Path(self.args.known_hosts).expanduser() if self.args.known_hosts else Path.home() / ".ssh/known_hosts"
        if known.is_file():
            client.load_host_keys(str(known))
        # Default RejectPolicy deliberately rejects unknown/changed keys.
        try:
            client.connect(self.args.ssh_host, port=self.args.ssh_port, username=self.args.ssh_user,
                password=self.password, timeout=8, auth_timeout=8, look_for_keys=False, allow_agent=False)
            client.get_transport().set_keepalive(10)
            sftp = client.open_sftp()
            self.update("connecting", "SSH 已连接，正在同步本地演示代码")
            self.sync_source(sftp)
            home = sftp.normalize("."); sftp.close()
            stdin, stdout, stderr = client.exec_command("id -u; id -g", timeout=8)
            uid, gid = map(int, stdout.read().decode().splitlines())
            if uid <= 0:
                raise ValueError("SSH account must be an ordinary user with sudo")
            remote_out = home + "/gg-live-" + uuid.uuid4().hex[:10]
            repo = shlex.quote(self.args.remote_repo)
            entry = "lab" if getattr(self.args, "automatic_lab", False) else "workflow"
            cmd = (f"cd {repo} && sudo -S -p '' env PYTHONPATH={repo}/src python3 -u -m gateguard {entry} run "
                f"--out {shlex.quote(remote_out)} --uid {uid} --gid {gid} --approve-lab {shlex.quote(self.args.ssh_user)} "
                f"--live-seconds {self.args.duration} --pace 0.7 --stream-json")
            stdin, stdout, stderr = client.exec_command(cmd)
            stdin.write(self.password + "\n"); stdin.flush()
            self.command_stdin = stdin
            self.password = None
            errors = []
            def drain_errors():
                for line in stderr:
                    errors.append(line.rstrip())
                    if len(errors) > 30:
                        del errors[0]
            reader = threading.Thread(target=drain_errors, daemon=True); reader.start()
            with (self.root / "bridge.log").open("w", encoding="utf-8") as log:
                for line in stdout:
                    if line.startswith("LIVE "):
                        data = json.loads(line[5:])
                        if data.get("view_kind") != "live" or not isinstance(data.get("runtime"), dict):
                            raise ValueError("invalid SSH live record")
                        self.last = data; self.update()
                    else:
                        log.write(line); log.flush()
                        print(line.rstrip(), flush=True)
            code = stdout.channel.recv_exit_status(); reader.join(timeout=2)
            if code or self.last["runtime"].get("state") not in ("completed", "stopped"):
                raise RuntimeError("VM experiment failed: " + "\n".join(errors[-5:]))
            self.update("completed", "实验已结束，保护已卸载；正在下载完整证据")
            sftp = client.open_sftp(); self.download(sftp, remote_out + "/run", self.run_dir); sftp.close()
            sftp = client.open_sftp()
            for folder in ("dataset", "learning", "evaluation"):
                try:
                    sftp.stat(remote_out + "/" + folder)
                except FileNotFoundError:
                    continue
                self.download(sftp, remote_out + "/" + folder, self.root / folder)
            sftp.close()
            from .web.app import _checksum_status
            self.last["checksums"] = _checksum_status(self.run_dir)
            self.update("completed", "实验已结束，保护已卸载；完整证据已下载")
        except Exception as exc:
            self.password = None
            self.update("failed" if self.last["runtime"].get("state") == "connecting" else "disconnected",
                f"{type(exc).__name__}: {exc}")
        finally:
            client.close()


def serve_remote(args, *, password=None):
    if not 1 <= args.duration <= 3600:
        raise ValueError("duration must be 1..3600 seconds")
    try:
        import paramiko  # noqa: F401
    except ImportError:
        raise SystemExit('Install SSH support: python -m pip install -e ".[remote]"')
    password = password if password is not None else getpass.getpass("VM SSH / sudo password (not saved): ")
    session = RemoteSession(args, password)
    from .web.app import create_app
    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", args.port, create_app(session.run_dir, live_provider=session.view,
        action_handler=session.submit), threaded=True)
    thread = threading.Thread(target=session.run, daemon=True)
    thread.start()
    print(f"Live dashboard: http://127.0.0.1:{args.port}\nLocal evidence: {session.root}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if session.client:
            session.client.close()
        server.server_close()
    return 0
