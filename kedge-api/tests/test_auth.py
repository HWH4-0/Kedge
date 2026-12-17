import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # noqa: E402


@pytest.fixture(autouse=True)
def reset_auth_store():
    with main._auth_lock:
        main._auth_sessions.clear()
        main._revoked_token_hashes.clear()
    yield
    with main._auth_lock:
        main._auth_sessions.clear()
        main._revoked_token_hashes.clear()


def test_login_creates_valid_session_and_rejects_unauthenticated():
    client = TestClient(main.app)

    unauth = client.get("/api/auth/session")
    assert unauth.status_code == 401

    login_res = client.post(
        "/api/auth/login",
        json={"email": "eng@kedge.dev", "workspace": "prod-core"},
    )
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["token"]
    assert body["email"] == "eng@kedge.dev"
    assert body["workspace"] == "prod-core"

    session_res = client.get(
        "/api/auth/session",
        headers={"Authorization": f"Bearer {body['token']}"},
    )
    assert session_res.status_code == 200
    assert session_res.json()["authenticated"] is True
    assert session_res.json()["email"] == "eng@kedge.dev"


def test_sign_out_revokes_session_and_blocks_refresh_or_reuse():
    client = TestClient(main.app)
    login_res = client.post(
        "/api/auth/login",
        json={"email": "eng@kedge.dev", "workspace": "prod-core"},
    )
    token = login_res.json()["token"]

    logout_res = client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout_res.status_code == 200
    assert logout_res.json()["status"] == "logged_out"
    assert logout_res.json()["invalidated"] is True

    # Refresh / direct access with revoked token must be rejected
    after_logout = client.get(
        "/api/auth/session",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert after_logout.status_code == 401
    assert "signed out" in after_logout.json()["detail"].lower()


def test_new_login_works_after_logout():
    client = TestClient(main.app)
    t1 = client.post("/api/auth/login", json={"email": "a@kedge.dev", "workspace": "prod-core"}).json()["token"]
    client.post("/api/auth/logout", headers={"Authorization": f"Bearer {t1}"})

    # Old token stays invalid
    assert client.get("/api/auth/session", headers={"Authorization": f"Bearer {t1}"}).status_code == 401

    # New login issues a fresh active token
    t2 = client.post("/api/auth/login", json={"email": "b@kedge.dev", "workspace": "prod-core"}).json()["token"]
    assert t2 != t1
    s2 = client.get("/api/auth/session", headers={"Authorization": f"Bearer {t2}"})
    assert s2.status_code == 200
    assert s2.json()["email"] == "b@kedge.dev"


def test_logout_handles_expired_or_invalid_sessions_gracefully():
    client = TestClient(main.app)

    # Logout without token
    res_empty = client.post("/api/auth/logout")
    assert res_empty.status_code == 200
    assert res_empty.json()["status"] == "logged_out"
    assert res_empty.json()["invalidated"] is False

    # Logout with unknown/invalid token
    res_bad = client.post("/api/auth/logout", headers={"Authorization": "Bearer non_existent_token"})
    assert res_bad.status_code == 200
    assert res_bad.json()["status"] == "logged_out"

    # Expired session rejects /session and logs out cleanly
    t = client.post("/api/auth/login", json={"email": "exp@kedge.dev", "workspace": "prod-core"}).json()["token"]
    with main._auth_lock:
        main._auth_sessions[main._hash_token(t)]["expires_at"] = time.time() - 10
    assert client.get("/api/auth/session", headers={"Authorization": f"Bearer {t}"}).status_code == 401
    res_exp_logout = client.post("/api/auth/logout", json={"token": t})
    assert res_exp_logout.status_code == 200
    assert res_exp_logout.json()["status"] == "logged_out"
