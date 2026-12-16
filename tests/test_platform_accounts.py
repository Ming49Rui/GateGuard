from contextlib import closing

import pytest
from flask import Flask, g

from gateguard.platform.accounts import (
    COOKIE,
    audit,
    bootstrap_admin,
    connect,
    current_user,
    register_accounts,
)


PASSWORD = "a-long-test-value"
NEW_PASSWORD = "another-long-test-value"


@pytest.fixture
def db(tmp_path):
    return tmp_path / "state" / "platform.sqlite"


@pytest.fixture
def app(db):
    bootstrap_admin(db, "chief", PASSWORD)
    app = Flask(__name__)
    app.testing = True
    register_accounts(app, db, secure=True)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.route("/api/service", methods=["GET", "POST"])
    def service():
        return {"user": g.user}

    return app


def credentials(username="chief", password=PASSWORD):
    return {"username": username, "password": password}


def login(client, username="chief", password=PASSWORD):
    result = client.post("/api/login", json=credentials(username, password))
    assert result.status_code == 200, result.json
    return {"X-CSRF-Token": result.json["csrf"]}


def test_bootstrap_is_one_time_and_does_not_promote_registered_user(db):
    app = Flask(__name__)
    register_accounts(app, db, secure=False)
    client = app.test_client()
    assert client.post("/api/register", json=credentials()).status_code == 201
    with pytest.raises(ValueError):
        bootstrap_admin(db, "CHIEF", NEW_PASSWORD)
    with pytest.raises(ValueError):
        bootstrap_admin(db, "guard", "short")
    admin = bootstrap_admin(db, "guard", PASSWORD)
    assert admin["role"] == "superooter"
    with pytest.raises(ValueError):
        bootstrap_admin(db, "other", NEW_PASSWORD)
    assert client.post("/api/login", json=credentials()).status_code == 403


def test_api_defaults_to_private_and_requires_same_origin_json_and_csrf(app):
    client = app.test_client()
    assert client.get("/api/session").json["user"] is None
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/service").status_code == 401
    foreign = {"Origin": "https://elsewhere.example"}
    for path in ("/api/login", "/api/register"):
        assert client.post(path, json=credentials(), headers=foreign).status_code == 403
        assert client.post(path, data=credentials()).status_code == 415
        assert client.post(path, json=[]).status_code == 400
    result = client.post("/api/login", json=credentials(), headers={"Origin": "http://localhost"})
    assert all(flag in result.headers["Set-Cookie"] for flag in ("HttpOnly", "SameSite=Strict", "Secure"))
    session = client.get("/api/session")
    assert session.json == result.json
    assert session.headers["Cache-Control"] == "no-store"
    headers = {"X-CSRF-Token": session.json["csrf"]}
    assert client.post("/api/service", json={}).status_code == 403
    assert client.post("/api/service", headers=headers | foreign, json={}).status_code == 403
    assert client.post("/api/service", headers=headers, json={}).json["user"] == session.json["user"]


def test_session_rotation_revocation_and_expiration(app, db):
    client, replay = app.test_client(), app.test_client()
    login(client)
    previous = client.get_cookie(COOKIE).value
    headers = login(client)
    current = client.get_cookie(COOKIE).value
    assert current != previous
    replay.set_cookie(COOKIE, previous)
    assert replay.get("/api/service").status_code == 401
    replay.set_cookie(COOKIE, current)
    with app.test_request_context("/socket", headers={"Cookie": f"{COOKIE}={current}"}):
        with closing(connect(db)) as conn:
            assert current_user(conn)["username"] == "chief"
            assert client.post("/api/logout", headers=headers, json={}).status_code == 200
            assert current_user(conn) is None
    assert replay.get("/api/service").status_code == 401
    login(client)
    with closing(connect(db)) as conn, conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        digest = conn.execute("SELECT digest FROM sessions").fetchone()[0]
        assert digest != client.get_cookie(COOKIE).value
        conn.execute("UPDATE sessions SET expires=0")
    assert client.get("/api/session").json["user"] is None


def test_registration_approval_service_revocation_and_disabled_user(app):
    client, admin = app.test_client(), app.test_client()
    auth = login(admin)
    data = credentials("worker")
    for extra in ({"role": "superooter"}, {"services": ["collector"]}, {"status": "active"}):
        assert client.post("/api/register", json=data | extra).status_code == 400
    user = client.post("/api/register", json=data).json["user"]
    assert user["role"] == "rooter" and user["status"] == "pending" and not user["services"]
    assert client.post("/api/login", json=data).status_code == 403
    url = f"/api/users/{user['id']}"
    assert admin.post(url, headers=auth, json={"services": ["other"]}).status_code == 400
    assert admin.post(url, headers=auth, json={"role": "superooter"}).status_code == 400
    result = admin.post(url, headers=auth, json={"status": "active", "services": ["collector"]})
    assert result.json["user"]["status"] == "active"
    token = login(client, "worker")
    assert client.get("/api/service").json["user"]["services"] == ["collector"]
    for path in ("/api/users", "/api/audit"):
        assert client.get(path).status_code == 403
    assert client.post(url, headers=token, json={"services": []}).status_code == 403
    assert client.post("/api/users", headers=token, json=data).status_code == 403
    assert admin.post(url, headers=auth, json={"services": []}).status_code == 200
    assert client.get("/api/service").status_code == 401
    login(client, "worker")
    assert client.get("/api/session").json["user"]["services"] == []
    assert admin.post(url, headers=auth, json={"status": "disabled"}).status_code == 200
    assert client.get("/api/service").status_code == 401
    assert client.post("/api/login", json=data).status_code == 403


def test_admin_create_reset_and_protect_self(app, db):
    admin, client = app.test_client(), app.test_client()
    token = login(admin)
    own = admin.get("/api/session").json["user"]
    url = f"/api/users/{own['id']}"
    for patch in ({"status": "disabled"}, {"status": "pending"}, {"password": NEW_PASSWORD}):
        assert admin.post(url, json=patch, headers=token).status_code == 400
    data = credentials("新用户") | {"role": "rooter", "services": ["collector"]}
    result = admin.post("/api/users", json=data, headers=token)
    assert result.status_code == 201
    assert admin.post("/api/users", json=data, headers=token).status_code == 409
    login(client, "新用户")
    url = f"/api/users/{result.json['user']['id']}"
    assert admin.post(url, headers=token, json={"password": NEW_PASSWORD}).status_code == 200
    assert client.get("/api/service").status_code == 401
    assert client.post("/api/login", json=credentials("新用户")).status_code == 401
    login(client, "新用户", NEW_PASSWORD)
    events = admin.get("/api/audit").json["events"]
    assert events[0]["action"] == "login"
    assert any(event["action"] == "user.update" for event in events)
    assert [e["id"] for e in events] == sorted((e["id"] for e in events), reverse=True)
    users = admin.get("/api/users").json["users"]
    assert len(users) == 2
    assert all(secret not in str([users, events]) for secret in (PASSWORD, NEW_PASSWORD, "password_hash"))
    with closing(connect(db)) as conn:
        assert all(PASSWORD not in row[0] for row in conn.execute("SELECT password_hash FROM users"))
        audit(conn, own, "uncommitted", "回滚")
        conn.rollback()
    assert admin.get("/api/audit").json["events"] == events


def test_password_change_invalidates_all_sessions(app):
    client, other = app.test_client(), app.test_client()
    auth = login(client)
    login(other)
    data = {"old_password": PASSWORD, "password": NEW_PASSWORD}
    path = "/api/password"
    assert client.post(path, headers=auth, json=data | {"old_password": NEW_PASSWORD}).status_code == 403
    for invalid in ("a" * 129, "a" * 9, " " * 10, None, []):
        assert client.post(path, headers=auth, json=data | {"password": invalid}).status_code == 400
    assert client.post(path, headers=auth, json=data).status_code == 200
    assert other.get("/api/service").status_code == 401
    assert client.get("/api/service").status_code == 401
    login(client, password=NEW_PASSWORD)


def test_login_limit_shared_across_clients_and_case(app, db):
    for _ in range(5):
        result = app.test_client().post("/api/login", json=credentials("CHIEF", NEW_PASSWORD))
        assert result.status_code == 401
    client = app.test_client()
    assert client.post("/api/login", json=credentials()).status_code == 429
    with closing(connect(db)) as conn, conn:
        conn.execute("UPDATE auth_attempts SET ts=0")
    login(client)
