"""Security tests for Phase 2 Batch 1: Auth, JWT, Admin RBAC, CORS, Docs, Body-size & Rate Limits."""

import importlib
import os
import shutil
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "BACKEND"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import Settings, DEFAULT_INSECURE_SECRET, settings  # noqa: E402
from app.main import app  # noqa: E402
from app.middleware.security_middleware import reset_rate_limits_for_tests  # noqa: E402
from app.security import (  # noqa: E402
    create_access_token,
    create_admin_token,
    create_refresh_token,
    get_password_hash,
    reset_security_state_for_tests,
    verify_password,
)


@pytest.fixture
def sec_client(tmp_path, monkeypatch):
    reset_security_state_for_tests()
    reset_rate_limits_for_tests()
    src_db = REPO_ROOT / "database" / "vigbot.db"
    dst_db = tmp_path / "vigbot.db"
    shutil.copy2(src_db, dst_db)

    monkeypatch.setattr(settings, "USE_IN_MEMORY_DB", True)
    monkeypatch.setattr(settings, "DATABASE_URL", "")

    orig_connect = sqlite3.connect

    def _redirect(path, *args, **kwargs):
        if os.path.basename(str(path)) == "vigbot.db":
            path = str(dst_db)
        return orig_connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", _redirect)
    with TestClient(app) as client:
        yield client, dst_db
    reset_security_state_for_tests()
    reset_rate_limits_for_tests()


def test_production_config_rejects_default_secret_and_wildcard_cors():
    with pytest.raises(RuntimeError):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY=DEFAULT_INSECURE_SECRET,
            FRONTEND_ORIGINS=["https://vigbot.vercel.app"],
        ).validate_production_security()

    with pytest.raises(RuntimeError):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="too-short-secret",
            FRONTEND_ORIGINS=["https://vigbot.vercel.app"],
        ).validate_production_security()

    with pytest.raises(RuntimeError):
        Settings(
            ENVIRONMENT="production",
            SECRET_KEY="a" * 48,
            FRONTEND_ORIGINS=["*"],
        ).validate_production_security()

    # Valid production config passes cleanly
    Settings(
        ENVIRONMENT="production",
        SECRET_KEY="A_very_strong_random_production_secret_key_over_32_bytes!",
        FRONTEND_ORIGINS=["https://vigbot-app.vercel.app"],
    ).validate_production_security()


def test_production_disables_demo_passwords_and_accepts_bcrypt(sec_client, monkeypatch):
    client, dst_db = sec_client
    bcrypt_hash = get_password_hash("StrongStudentPass!99")

    # Seed bcrypt hash for Asha Reddy in isolated test DB
    conn = sqlite3.connect(dst_db)
    conn.execute("UPDATE students SET password_hash = ? WHERE roll_no = '24CSE001'", (bcrypt_hash,))
    conn.commit()
    conn.close()

    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    # Rejects student123, firstname@rollno, mock bypasses
    assert verify_password("student123", "24CSE001") is False
    assert verify_password("any", "mock:any") is False
    assert verify_password("24CSE001", "24CSE001") is False

    for bad_pw in ("student123", "asha@24cse001", "24CSE001"):
        r = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": bad_pw})
        assert r.status_code == 401
        assert "asha" not in r.text.lower()
        assert "firstname@" not in r.text.lower()

    # Valid bcrypt password succeeds cleanly even in production mode
    reset_security_state_for_tests()
    ok = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "StrongStudentPass!99"})
    assert ok.status_code == 200
    assert ok.json()["roll_no"] == "24CSE001"

    # Admin default admin123 must fail in production
    adm_fail = client.post("/api/v1/admin/login", json={"username": "admin", "password": "admin123"})
    assert adm_fail.status_code == 401


def test_login_no_username_hint_and_lockout(sec_client, monkeypatch):
    client, _ = sec_client
    monkeypatch.setattr(settings, "AUTH_MAX_FAILED_ATTEMPTS", 3)
    monkeypatch.setattr(settings, "AUTH_LOCKOUT_SECONDS", 60)

    for _ in range(3):
        r = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "wrong-password"})
        assert r.status_code == 401
        assert "asha" not in r.json()["detail"].lower()
        assert "24cse001" not in r.json()["detail"].lower()

    locked = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"})
    assert locked.status_code == 429
    assert "Retry-After" in locked.headers


def test_jwt_algorithm_pinning_refresh_logout_and_type_separation(sec_client):
    client, _ = sec_client

    r = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"})
    assert r.status_code == 200
    tok = r.json()
    access = tok["access_token"]
    refresh = tok["refresh_token"]
    assert access and refresh

    # Unsigned alg=none token rejected
    forged_none = jwt.encode({"sub": "u1", "student_id": "24CSE001", "exp": 9999999999}, key="", algorithm=None)
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged_none}"}).status_code == 401

    # Expired token rejected
    expired = create_access_token({"sub": "u1", "student_id": "24CSE001"}, expires_delta=timedelta(seconds=-10))
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    # Refresh token cannot be used directly as access token
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {refresh}"}).status_code == 401

    # /auth/refresh rotates and issues new tokens
    ref_resp = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert ref_resp.status_code == 200
    new_access = ref_resp.json()["access_token"]
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"}).status_code == 200
    # Reusing rotated refresh token fails
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh}).status_code == 401

    # /auth/logout revokes access token
    assert client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {new_access}"}).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"}).status_code == 401


def test_admin_routes_and_students_dump_require_admin_jwt(sec_client):
    client, _ = sec_client
    student_token = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"}).json()["access_token"]

    protected_gets = ["/api/v1/students", "/api/v1/admin/overview", "/api/v1/admin/remediations", "/api/v1/admin/gemini/status"]
    for ep in protected_gets:
        assert client.get(ep).status_code in (401, 403), f"{ep} should reject unauthenticated access"
        assert client.get(ep, headers={"Authorization": "Bearer nodal-token-ADM001"}).status_code == 401
        assert client.get(ep, headers={"Authorization": f"Bearer {student_token}"}).status_code in (401, 403)

    assert client.delete("/api/v1/admin/remediations/nonexistent").status_code in (401, 403)
    assert client.post("/api/v1/admin/gemini/ping").status_code in (401, 403)

    # Admin login issues valid admin JWT
    adm_resp = client.post("/api/v1/admin/login", json={"username": "admin", "password": "admin123"})
    assert adm_resp.status_code == 200
    adm_tok = adm_resp.json()["token"]
    assert adm_tok != "nodal-token-ADM001"
    for ep in protected_gets:
        ok = client.get(ep, headers={"Authorization": f"Bearer {adm_tok}"})
        assert ok.status_code == 200, f"{ep} failed with valid admin JWT: {ok.text}"


def test_cors_exact_origin_only_and_body_size_and_rate_limits(sec_client, monkeypatch):
    client, _ = sec_client

    # Disallowed Vercel/Render arbitrary domain must NOT get Access-Control-Allow-Origin
    evil_preflight = client.options(
        "/api/v1/health",
        headers={"Origin": "https://evil-phish.vercel.app", "Access-Control-Request-Method": "GET"},
    )
    assert evil_preflight.headers.get("access-control-allow-origin") is None

    # Exact allowed origin gets Access-Control-Allow-Origin
    good_preflight = client.options(
        "/api/v1/health",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert good_preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"

    # Security headers present
    h = client.get("/health")
    assert h.headers.get("x-content-type-options") == "nosniff"
    assert h.headers.get("x-frame-options") == "DENY"

    # Oversized body rejected with 413
    monkeypatch.setattr(settings, "MAX_CHAT_BODY_BYTES", 200)
    big_resp = client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "x" * 500})
    assert big_resp.status_code == 413

    # Rate limit triggers 429
    reset_rate_limits_for_tests()
    monkeypatch.setattr(settings, "MAX_CHAT_BODY_BYTES", 65536)
    monkeypatch.setattr(settings, "AUTH_RATE_LIMIT_PER_MIN", 2)
    assert client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "24cse001", "password": "student123"}).status_code == 429


def test_docs_disabled_when_environment_is_production():
    from app.main import create_app

    prod_cfg = Settings(
        ENVIRONMENT="production",
        SECRET_KEY="Production_Strong_Secret_Key_For_Tests_1234567890",
        FRONTEND_ORIGINS=["https://vigbot.vercel.app"],
        USE_IN_MEMORY_DB=True,
    )
    prod_app = create_app(prod_cfg)
    assert prod_app.docs_url is None
    assert prod_app.redoc_url is None
    assert prod_app.openapi_url is None
    with TestClient(prod_app) as prod_client:
        assert prod_client.get("/docs").status_code == 404
        assert prod_client.get("/redoc").status_code == 404
        assert prod_client.get("/api/v1/openapi.json").status_code == 404
