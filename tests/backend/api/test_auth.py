import sqlite3

import pytest

from app.security import SESSION_COOKIE
from app.services import audit
from tests.backend.conftest import PASSWORD

ADMIN = {"username": "admin", "display_name": "Admin", "password": PASSWORD}


def test_first_run_setup_creates_admin_once(h):
    client = h.anonymous()
    assert client.get("/api/v1/setup/status").json() == {"setup_required": True}
    created = client.post("/api/v1/setup/admin", json=ADMIN)
    assert created.status_code == 201
    assert created.json()["role"] == "admin"
    assert client.get("/api/v1/auth/me").json()["username"] == "admin"
    assert client.get("/api/v1/setup/status").json() == {"setup_required": False}
    again = h.anonymous().post("/api/v1/setup/admin", json={**ADMIN, "username": "intruder"})
    assert again.status_code == 403


def test_short_password_rejected_without_echoing_it(h):
    response = h.anonymous().post("/api/v1/setup/admin", json={**ADMIN, "password": "short-pw"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "short-pw" not in response.text


def test_password_stored_as_argon2id(h):
    h.user("admin")
    with sqlite3.connect(h.container.settings.db_path) as db:
        (stored,) = db.execute("SELECT password_hash FROM users").fetchone()
    assert stored.startswith("$argon2id$")


def test_session_cookie_flags(h):
    response = h.anonymous().post("/api/v1/setup/admin", json=ADMIN)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "max-age=43200" in cookie


def test_requires_authentication(h):
    for path in ("/auth/me", "/documents", "/documents/1", "/users", "/users/directory"):
        response = h.anonymous().get(f"/api/v1{path}")
        assert response.status_code == 401, path
        assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_tampered_cookie_rejected(h):
    client = h.user("admin")
    token = client.cookies[SESSION_COOKIE]
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, token[:-2] + ("aa" if token[-2:] != "aa" else "bb"))
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_invalidates_a_copied_cookie(h):
    client = h.user("admin")
    token = client.cookies[SESSION_COOKIE]
    assert client.post("/api/v1/auth/logout").status_code == 204
    thief = h.anonymous()
    thief.cookies.set(SESSION_COOKIE, token)
    assert thief.get("/api/v1/auth/me").status_code == 401


def test_idle_session_expires_and_active_session_is_renewed(h, monkeypatch):
    client = h.user("admin")
    import itsdangerous.timed as timed

    real = timed.time.time
    monkeypatch.setattr("itsdangerous.timed.time.time", lambda: real() + 3600)
    monkeypatch.setattr("app.security.time.time", lambda: real() + 3600)
    renewed = client.get("/api/v1/auth/me")
    assert renewed.status_code == 200
    assert SESSION_COOKIE in renewed.headers["set-cookie"]
    stale = h.anonymous()
    stale.cookies.set(SESSION_COOKIE, client.cookies[SESSION_COOKIE])
    monkeypatch.setattr("itsdangerous.timed.time.time", lambda: real() + 3600 * 14)
    assert stale.get("/api/v1/auth/me").status_code == 401


def test_password_change_and_deactivation_end_sessions(h):
    bob = h.user("bob")
    bob_id = h.user_id("bob")
    admin = h.user("admin")
    assert admin.patch(f"/api/v1/users/{bob_id}", json={"password": "another long one"}).status_code == 200
    assert bob.get("/api/v1/auth/me").status_code == 401
    login = {"username": "BOB", "password": "another long one"}
    assert bob.post("/api/v1/auth/login", json=login).status_code == 200
    assert admin.patch(f"/api/v1/users/{bob_id}", json={"is_active": False}).status_code == 200
    assert bob.get("/api/v1/auth/me").status_code == 401
    assert bob.post("/api/v1/auth/login", json=login).status_code == 401


def test_login_rate_limit(h):
    h.user("admin")
    client = h.anonymous()
    wrong = {"username": "admin", "password": "wrong"}
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json=wrong).status_code == 401
    blocked = client.post("/api/v1/auth/login", json={"username": "ADMIN", "password": PASSWORD})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert int(blocked.headers["retry-after"]) > 0


def test_unknown_user_and_wrong_password_are_indistinguishable(h):
    h.user("admin")
    client = h.anonymous()
    bodies = []
    for name in ("admin", "nobody"):
        body = client.post("/api/v1/auth/login", json={"username": name, "password": "wrong"}).json()["error"]
        body.pop("request_id")
        bodies.append(body)
    assert bodies[0] == bodies[1]


def test_csrf_header_required(h):
    client = h.user("admin")
    response = client.post("/api/v1/auth/logout", headers={"X-Requested-With": "other"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_HEADER_MISSING"


def test_member_cannot_use_admin_routes(h):
    bob = h.user("bob")
    assert bob.get("/api/v1/users").status_code == 403
    assert bob.post("/api/v1/users", json={**ADMIN, "username": "eve"}).status_code == 403
    assert bob.patch(f"/api/v1/users/{h.user_id('bob')}", json={"role": "admin"}).status_code == 403
    assert [u["username"] for u in bob.get("/api/v1/users/directory").json()] == ["admin", "bob"]


def test_usernames_unique_ignoring_case_and_last_admin_protected(h):
    admin = h.user("admin")
    body = {**ADMIN, "username": "Admin", "role": "member"}
    assert admin.post("/api/v1/users", json=body).status_code == 400
    admin_id = h.user_id("admin")
    for change in ({"role": "member"}, {"is_active": False}):
        assert admin.patch(f"/api/v1/users/{admin_id}", json=change).status_code == 400
    assert admin.get("/api/v1/auth/me").json()["role"] == "admin"


def test_security_headers_and_error_shape(h):
    response = h.anonymous().get("/api/v1/nope")
    assert response.status_code == 404
    assert set(response.json()["error"]) == {"code", "message", "details", "request_id"}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]


def test_internal_errors_do_not_leak(h, monkeypatch):
    client = h.user("admin")

    def explode(*_args, **_kwargs):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(h.container.users, "directory", explode)
    response = client.get("/api/v1/users/directory")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret internals" not in response.text
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_audit_log_is_chained_and_append_only(h):
    h.user("bob")
    with h.container.db.read() as session:
        assert audit.verify_chain(session)
    with sqlite3.connect(h.container.settings.db_path) as db:
        actions = [row[0] for row in db.execute("SELECT action FROM audit_log ORDER BY id")]
        assert actions == ["ADMIN_CREATED", "USER_CREATED", "LOGIN"]
        for statement in ("UPDATE audit_log SET action='x'", "DELETE FROM audit_log"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                db.execute(statement)
        db.execute("DROP TRIGGER audit_log_no_update")
        db.execute("UPDATE audit_log SET action='FORGED' WHERE id=2")
    with h.container.db.read() as session:
        assert not audit.verify_chain(session)


def test_parallel_guesses_cannot_bypass_the_rate_limit(h):
    from concurrent.futures import ThreadPoolExecutor

    h.user("admin")
    client = h.anonymous()

    def guess(_):
        return client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"}).status_code

    with ThreadPoolExecutor(20) as pool:
        codes = list(pool.map(guess, range(40)))
    assert codes.count(401) == 5
    assert codes.count(429) == 35


def test_ids_beyond_sqlite_range_and_empty_update(h):
    admin = h.user("admin")
    for path in (f"/documents/{2**70}", f"/documents/{2**63}/file"):
        assert admin.get(f"/api/v1{path}").status_code == 400
    assert admin.patch(f"/api/v1/users/{2**70}", json={}).status_code == 400
    assert admin.patch(f"/api/v1/users/{h.user_id('admin')}", json={}).status_code == 200
    with sqlite3.connect(h.container.settings.db_path) as db:
        assert db.execute("SELECT count(*) FROM audit_log WHERE action='USER_UPDATED'").fetchone() == (0,)
