"""Same-origin console for the Ubuntu service and loopback-only offline rehearsal."""
from contextlib import closing
import os
from pathlib import Path
import time

from flask import Flask, abort, request, send_from_directory
from werkzeug.exceptions import HTTPException

from .accounts import connect, current_user, register_accounts
from .experiments import register_experiments
from .runner import RunnerClient

DIST = Path(__file__).resolve().parents[3] / 'frontend' / 'dist'


def create_app(state, *, dist=DIST, runner=None, host="127.0.0.1", secure=False):
    state, dist = Path(state).resolve(), Path(dist).resolve()
    db = state / "platform.sqlite3"
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=16384, TRUSTED_HOSTS=[host] if secure else ["localhost", "127.0.0.1"])
    app.json.ensure_ascii = False
    mode = "linux" if runner is not None else "offline"
    app.config["GG_MODE"] = mode

    @app.before_request
    def validate_host():
        allowed = {host} if secure else {"127.0.0.1", "localhost"}
        if request.host.partition(":")[0] not in allowed or (secure and not request.is_secure):
            abort(403, "访问地址不匹配")

    @app.after_request
    def protect(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        return response

    @app.errorhandler(HTTPException)
    def api_error(exc):
        return {"error": exc.description}, exc.code

    register_accounts(app, db, secure=secure)
    register_experiments(app, db, runner)

    @app.route("/api/drill", methods=["GET", "POST"])
    def drill():
        from .accounts import ADMIN, audit
        with closing(connect(db)) as conn, conn:
            user = current_user(conn)
            if not user or user["role"] != ADMIN or user["username"] != "superrooter":
                abort(403, "仅限 superrooter 演示")
            if runner is None:
                abort(409, "故障演示需要 Linux 运行服务")
            kind = None
            if request.method == "POST":
                data = request.get_json()
                if set(data) != {"kind"} or data["kind"] not in ("guard", "runner", "both"):
                    abort(400, "演示类型无效")
                kind = data["kind"]
            try:
                result = runner.drill(kind)
            except ValueError as exc:
                abort(409, str(exc))
            except OSError:
                abort(503, "运行服务连接失败")
            if kind:
                audit(conn, user, "drill", "隔离故障演示 · " + kind)
            return result

    @app.get("/api/health")
    def health():
        return {"ok": True, "mode": mode}

    @app.get("/")
    def index():
        if not (dist / "index.html").is_file():
            return "请在 frontend 目录执行 npm ci 和 npm run build", 503
        return send_from_directory(dist, "index.html", max_age=0)

    @app.get("/<path:filename>")
    def files(filename):
        if filename.startswith("api/"):
            abort(404)
        return send_from_directory(dist, filename)

    try:
        from flask_sock import Sock
    except ImportError:
        # REST polling remains functional with the original Flask-only environment.
        return app

    @Sock(app).route("/api/updates")
    def updates(ws):
        if request.headers.get("Origin") != request.host_url.rstrip("/"):
            ws.close(reason=1008)
            return
        with closing(connect(db)) as conn:
            last = None
            while ws.connected:
                user = current_user(conn)
                if not user:
                    ws.close(reason=1008)
                    return
                if "collector" in user["services"]:
                    row = conn.execute("SELECT id,active,json_extract(payload,'$.updated_at') "
                                       "FROM experiments WHERE mode=? ORDER BY rowid DESC LIMIT 1",
                                       (mode,)).fetchone()
                    marker = tuple(row) if row else ()
                    if last is not None and marker != last:
                        ws.send("refresh")
                    last = marker
                time.sleep(1)

    return app


def from_environment():
    return create_app(os.environ["GG_STATE"], dist=os.environ["GG_DIST"],
                      host=os.environ["GG_HOST"], secure=True,
                      runner=RunnerClient(os.environ["GG_SOCKET"]))
