"""SDK token minting for the Android app: the SDK key stays server-side, the user id is server-chosen."""
import pytest
from fastapi.testclient import TestClient

from app import db, sensorbio
from app import config as cfg
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "sdk.db")
    monkeypatch.setattr(db, "DB_PATH", cfg.DB_PATH)
    db.reset(cfg.DB_PATH)
    c = TestClient(app, base_url="http://testserver")
    r = c.post("/api/auth/signup", json={"name": "Ana", "email": "ana@example.com", "password": "correct horse"})
    assert r.status_code == 201
    return c


def test_sdk_token_needs_key(client, monkeypatch):
    monkeypatch.setattr(cfg, "SENSORBIO_SDK_KEY", "")
    assert client.get("/api/me").json()["sdk_available"] is False
    assert client.post("/api/band/sdk-token").status_code == 503


def test_sdk_token_minted_server_side(client, monkeypatch):
    monkeypatch.setattr(cfg, "SENSORBIO_SDK_KEY", "sbsk_test")
    monkeypatch.setattr(sensorbio, "mint_sdk_token", lambda: {
        "organization_id": "org_1", "sdk_token": "sbst_abc", "expires_at": None, "expires_in_seconds": 300})
    me = client.get("/api/me").json()
    assert me["sdk_available"] is True
    r = client.post("/api/band/sdk-token")
    assert r.status_code == 200
    body = r.json()
    assert body["sdk_token"] == "sbst_abc" and body["organization_id"] == "org_1"
    assert body["user_id"] == f"tethered-{me['id']}"
    assert "sbsk_test" not in r.text


def test_sdk_token_requires_sign_in(client):
    client.post("/api/auth/logout")
    assert client.post("/api/band/sdk-token").status_code == 401
