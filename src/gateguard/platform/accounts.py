"""Platform identities and revocable, database-backed browser sessions."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from flask import Flask, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash


COOKIE = "gg_session"
SESSION_TTL = 8 * 3600
ADMIN = "superooter"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('rooter','superooter')),
    status TEXT NOT NULL CHECK(status IN ('pending','active','disabled')),
    services TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf TEXT NOT NULL,
    expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_by_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS auth_attempts (
    ts INTEGER NOT NULL, kind TEXT NOT NULL, ip TEXT NOT NULL, username TEXT COLLATE NOCASE
);
CREATE INDEX IF NOT EXISTS auth_by_time ON auth_attempts(ts);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    username TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL
);
"""


class _AccountError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _initialize(db_path: Path) -> None:
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(connect(db_path)) as conn:
        conn.executescript(_SCHEMA)


@contextmanager
def _write(db_path: Path):
    with closing(connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        yield conn


def audit(conn: sqlite3.Connection, user: dict | None, action: str, detail: str) -> None:
    """Record a non-secret description in the caller's transaction."""
    conn.execute(
        "INSERT INTO audit_events(username,action,detail) VALUES(?,?,?)",
        (user["username"] if user else "系统", action, detail),
    )


def _public(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "username": row["username"], "role": row["role"],
        "status": row["status"], "services": json.loads(row["services"]),
    }


def _username(value) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9一-龥][A-Za-z0-9一-龥_.-]{1,31}", value):
        raise _AccountError("用户名须为 2–32 位中英文、数字、点、下划线或短横线，以文字或数字开头")
    return value


def _password(value, *, existing=False) -> str:
    # Verify previously provisioned credentials without relaxing new password policy.
    minimum = 1 if existing else 10
    if not isinstance(value, str) or not minimum <= len(value) <= 128 or not value.strip():
        if existing:
            raise _AccountError("请输入有效的原密码")
        raise _AccountError("密码须为 10–128 个字符，不能全为空白")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise _AccountError("密码包含无效字符") from None
    return value


def _services(value) -> list[str]:
    if value not in ([], ["collector"]):
        raise _AccountError("只能授权 collector 服务")
    return value


def _create(conn, name, password_hash, role, status, services) -> dict:
    row = conn.execute(
        "INSERT INTO users(username,password_hash,role,status,services) VALUES(?,?,?,?,?) "
        "ON CONFLICT(username) DO NOTHING RETURNING *",
        (name, password_hash, role, status, json.dumps(services)),
    ).fetchone()
    if row is None:
        raise _AccountError("用户名已被使用", 409)
    return _public(row)


def bootstrap_admin(db_path: Path, username: str, password: str) -> dict:
    """Only the local CLI calls this. Never promote or overwrite an existing account."""
    _initialize(db_path)
    name = _username(username)
    hashed = generate_password_hash(_password(password))
    with _write(db_path) as conn:
        if conn.execute("SELECT 1 FROM users WHERE role=?", (ADMIN,)).fetchone():
            raise _AccountError("已有超级管理员，不能再次初始化")
        user = _create(conn, name, hashed, ADMIN, "active", ["collector"])
        audit(conn, user, "bootstrap", "初始化超级管理员")
        return user


def bootstrap_classroom(db_path: Path) -> bool:
    """Seed public teaching credentials only for a new, isolated demo."""
    _initialize(db_path)
    with _write(db_path) as conn:
        if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return False
        for name, role in (("superrooter", ADMIN), ("rooter", "rooter")):
            # Only these fixed demo logins use their username as the initial password.
            hashed = generate_password_hash(name)
            user = _create(conn, name, hashed, role, "active", ["collector"])
            audit(conn, user, "bootstrap", "初始化教学账号")
        return True


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _lookup(conn):
    return conn.execute(
        "SELECT u.*, s.csrf FROM sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.digest=? AND s.expires>? AND u.status='active'",
        (_digest(request.cookies.get(COOKIE, "")), int(time.time())),
    ).fetchone()


def current_user(conn: sqlite3.Connection) -> dict | None:
    """Revalidate the browser cookie inside the caller's transaction or socket request."""
    row = _lookup(conn)
    return _public(row) if row else None


def _check_actor(conn) -> None:
    # A simultaneous logout, grant change or reset may have revoked this session.
    if _lookup(conn) is None:
        raise _AccountError("登录已过期，请重新登录", 401)


def _reserve_attempt(db_path, name, kind):
    """Reserve before hashing so simultaneous attempts share the same limit."""
    now = int(time.time())
    ip = request.remote_addr or "unknown"
    with _write(db_path) as conn:
        conn.execute("DELETE FROM auth_attempts WHERE ts<=?", (now - 300,))
        counts = conn.execute(
            "SELECT count(*) FILTER(WHERE ip=?), count(*) FILTER(WHERE username=?) "
            "FROM auth_attempts WHERE kind=?", (ip, name, kind),
        ).fetchone()
        if counts[0] >= 30 or counts[1] >= 5:
            raise _AccountError("尝试过于频繁，请 5 分钟后再试", 429)
        conn.execute("INSERT INTO auth_attempts VALUES(?,?,?,?)", (now, kind, ip, name))


def register_accounts(app: Flask, db_path: Path, secure: bool) -> None:
    _initialize(db_path)
    dummy_hash = generate_password_hash(secrets.token_hex(32))
    cookie_attrs = dict(httponly=True, secure=secure, samesite="Strict", path="/")

    @app.errorhandler(_AccountError)
    def account_error(exc):
        return {"error": str(exc)}, exc.status

    @app.before_request
    def authenticate():
        g.user = g.csrf = None
        if not request.path.startswith("/api/"):
            return
        g.digest = _digest(request.cookies.get(COOKIE, ""))
        unsafe = request.method not in ("GET", "HEAD", "OPTIONS")
        public_post = request.method == "POST" and request.path in ("/api/login", "/api/register")
        if unsafe:
            if request.headers.get("Origin", request.host_url[:-1]) != request.host_url[:-1]:
                raise _AccountError("不允许跨站操作", 403)
        if not public_post and COOKIE in request.cookies:
            with closing(connect(db_path)) as conn:
                row = _lookup(conn)
                if row:
                    g.user, g.csrf = _public(row), row["csrf"]
        if request.method in ("GET", "HEAD") and request.path in ("/api/health", "/api/session"):
            return
        if not public_post:
            if not g.user:
                raise _AccountError("请先登录", 401)
            token = request.headers.get("X-CSRF-Token", "")
            # Browser tabs share a cookie but keep the original session token in memory.
            if (unsafe or token) and not secrets.compare_digest(token.encode(), g.csrf.encode()):
                return {"error": "请求校验失败，请刷新页面", "session_changed": True}, 403
        if unsafe and not isinstance(request.get_json(silent=True), dict):
            raise _AccountError("请提交 JSON 对象", 400 if request.is_json else 415)

    @app.after_request
    def no_cache(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/session")
    def current_session():
        return {"user": g.user, "csrf": g.csrf, "mode": app.config.get("GG_MODE", "offline")}

    @app.post("/api/login")
    def login():
        data = request.get_json()
        name = _username(data.get("username"))
        password = _password(data.get("password"), existing=True)
        _reserve_attempt(db_path, name, "login")
        with closing(connect(db_path)) as conn:
            row = conn.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
        valid = check_password_hash(row["password_hash"] if row else dummy_hash, password)
        with _write(db_path) as conn:
            # Check again after the expensive hash, in the transaction issuing the session.
            fresh = conn.execute("SELECT * FROM users WHERE username=?", (name,)).fetchone()
            if not valid or not row or not fresh or row["password_hash"] != fresh["password_hash"]:
                audit(conn, {"username": name}, "login.failed", "登录失败")
                return {"error": "用户名或密码错误"}, 401
            user = _public(fresh)
            conn.execute("DELETE FROM auth_attempts WHERE kind='login' AND username=?", (name,))
            if user["status"] != "active":
                msg = "账号等待审批" if user["status"] == "pending" else "账号已停用"
                audit(conn, user, "login.denied", msg)
                return {"error": msg}, 403
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            now = int(time.time())
            conn.execute("DELETE FROM sessions WHERE expires<=? OR digest=?", (now, g.digest))
            conn.execute(
                "INSERT INTO sessions(digest,user_id,csrf,expires) VALUES(?,?,?,?)",
                (_digest(token), user["id"], csrf, now + SESSION_TTL),
            )
            audit(conn, user, "login", "登录成功")
        response = jsonify(user=user, csrf=csrf, mode=app.config.get("GG_MODE", "offline"))
        response.set_cookie(COOKIE, token, max_age=SESSION_TTL, **cookie_attrs)
        return response

    @app.post("/api/logout")
    def logout():
        with _write(db_path) as conn:
            conn.execute("DELETE FROM sessions WHERE digest=?", (g.digest,))
            audit(conn, g.user, "logout", "退出登录")
        response = jsonify(ok=True)
        response.delete_cookie(COOKIE, **cookie_attrs)
        return response

    @app.post("/api/password")
    def change_password():
        data = request.get_json()
        password = _password(data.get("password"))
        old = _password(data.get("old_password"), existing=True)
        _reserve_attempt(db_path, g.user["username"], "password")
        with closing(connect(db_path)) as conn:
            row = _lookup(conn)
        if not row or not check_password_hash(row["password_hash"], old):
            with _write(db_path) as conn:
                audit(conn, g.user, "password.failed", "原密码校验失败")
            return {"error": "原密码错误"}, 403
        hashed = generate_password_hash(password)
        with _write(db_path) as conn:
            _check_actor(conn)
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hashed, g.user["id"]))
            conn.execute("DELETE FROM sessions WHERE user_id=?", (g.user["id"],))
            conn.execute("DELETE FROM auth_attempts WHERE username=?", (g.user["username"],))
            audit(conn, g.user, "password", "修改密码，撤销所有会话")
        response = jsonify(ok=True)
        response.delete_cookie(COOKIE, **cookie_attrs)
        return response

    @app.post("/api/register")
    def register():
        data = request.get_json()
        if data.keys() - {"username", "password"}:
            raise _AccountError("自助注册仅接受用户名和密码")
        name, password = _username(data.get("username")), _password(data.get("password"))
        _reserve_attempt(db_path, name, "register")
        hashed = generate_password_hash(password)
        with _write(db_path) as conn:
            user = _create(conn, name, hashed, "rooter", "pending", [])
            audit(conn, user, "register", "申请注册，等待审批")
        return {"user": user}, 201

    def require_admin():
        if g.user["role"] != ADMIN:
            with _write(db_path) as conn:
                audit(conn, g.user, "access.denied", "拒绝访问管理接口")
            raise _AccountError("仅超级管理员可操作", 403)

    @app.get("/api/users")
    def list_users():
        require_admin()
        with closing(connect(db_path)) as conn:
            return {"users": [_public(row) for row in conn.execute("SELECT * FROM users ORDER BY id")]}

    @app.post("/api/users")
    def create_user():
        require_admin()
        data = request.get_json()
        role = data.get("role", "rooter")
        if role not in ("rooter", ADMIN):
            raise _AccountError("角色无效")
        name = _username(data.get("username"))
        services = _services(data.get("services", []))
        if role == ADMIN:
            services = ["collector"]
        hashed = generate_password_hash(_password(data.get("password")))
        with _write(db_path) as conn:
            _check_actor(conn)
            user = _create(conn, name, hashed, role, "active", services)
            audit(conn, g.user, "user.create", f"创建 {name}，角色 {role}，授权 {services}")
        return {"user": user}, 201

    @app.post("/api/users/<int:user_id>")
    def update_user(user_id):
        require_admin()
        data = request.get_json()
        if not data or data.keys() - {"status", "services", "password"}:
            raise _AccountError("仅可更新账号状态、授权服务或密码")
        if user_id == g.user["id"]:
            raise _AccountError("不能修改自己的管理权限，请在个人设置修改密码")
        if "status" in data and data["status"] not in ("active", "pending", "disabled"):
            raise _AccountError("账号状态无效")
        if "services" in data:
            _services(data["services"])
        hashed = generate_password_hash(_password(data["password"])) if "password" in data else None
        with _write(db_path) as conn:
            _check_actor(conn)
            row = conn.execute("SELECT * FROM users WHERE id=?", (str(user_id),)).fetchone()
            if not row:
                raise _AccountError("账号不存在", 404)
            user = _public(row)
            user["services"] = data.get("services", user["services"])
            user["status"] = data.get("status", user["status"])
            if user["role"] == ADMIN and user["services"] != ["collector"]:
                raise _AccountError("超级管理员拥有全部服务权限")
            conn.execute(
                "UPDATE users SET status=?,services=?,password_hash=coalesce(?,password_hash) WHERE id=?",
                (user["status"], json.dumps(user["services"]), hashed, user_id),
            )
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            if hashed:
                conn.execute("DELETE FROM auth_attempts WHERE username=?", (user["username"],))
            detail = f"更新 {user['username']}，状态 {user['status']}，授权 {user['services']}"
            audit(conn, g.user, "user.update", detail + ("，重置密码" if hashed else ""))
        return {"user": user}

    @app.get("/api/audit")
    def list_audit():
        require_admin()
        with closing(connect(db_path)) as conn:
            rows = conn.execute("SELECT * FROM audit_events ORDER BY id DESC LIMIT 200")
            return {"events": [dict(row) for row in rows]}
