"""Website API: accounts, band linking (demo + mocked Sensor Bio), profile, dashboard."""
import base64
import json
import time
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db, sensorbio
from app import config as cfg
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DB_PATH", tmp_path / "web.db")
    monkeypatch.setattr(db, "DB_PATH", cfg.DB_PATH)
    db.reset(cfg.DB_PATH)
    return TestClient(app, base_url="http://testserver")


def signup(c, email="ana@example.com", name="Ana Diaz"):
    r = c.post("/api/auth/signup", json={"name": name, "email": email, "password": "correct horse"})
    assert r.status_code == 201, r.text
    return r.json()


def test_signup_login_logout(client):
    me = signup(client)
    assert me["name"] == "Ana Diaz" and not me["onboarded"] and me["band"] is None
    assert client.get("/api/me").status_code == 200
    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/login", json={"email": "ANA@example.com", "password": "wrong pass"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ANA@example.com", "password": "correct horse"}).status_code == 200
    assert client.get("/api/me").json()["email"] == "ana@example.com"


def test_duplicate_email_and_weak_password(client):
    signup(client)
    assert client.post("/api/auth/signup", json={"name": "X", "email": "ana@example.com", "password": "12345678"}).status_code == 409
    assert client.post("/api/auth/signup", json={"name": "X", "email": "b@example.com", "password": "short"}).status_code == 422


def test_password_and_session_not_stored_in_clear(client):
    signup(client)
    acct = db.q1("SELECT password_hash FROM accounts")
    assert "correct horse" not in acct["password_hash"]
    token = client.cookies.get(cfg.SESSION_COOKIE)
    assert not db.q1("SELECT 1 FROM sessions WHERE token_hash=?", token)


def test_header_auth_disabled_without_demo_mode(client, monkeypatch):
    monkeypatch.setenv("CARECIRCLE_DEMO", "0")
    uid = signup(client)["id"]
    fresh = TestClient(app)
    assert fresh.get("/api/me", headers={"X-User-Id": str(uid)}).status_code == 401
    assert fresh.post("/sim/reset").status_code == 404


def test_cross_site_write_blocked(client):
    r = client.post("/api/auth/signup", headers={"Origin": "https://evil.example"},
                    json={"name": "A", "email": "a@example.com", "password": "12345678"})
    assert r.status_code == 403


def test_onboarding_with_demo_band(client):
    signup(client)
    assert client.get("/api/dashboard").json() == {"linked": False}
    assert client.post("/api/band/demo").json()["link"]["provider"] == "demo"
    p = client.put("/api/profile", json={"birth_date": "1990-04-02", "sex": "female", "height_cm": 168,
                                         "weight_kg": 61.5, "conditions": [" asthma ", ""], "goal_steps": 9000})
    assert p.status_code == 200 and p.json()["conditions"] == ["asthma"]
    assert client.post("/api/onboarding/complete").json()["onboarded"]

    d = client.get("/api/dashboard").json()
    assert d["linked"] and d["source"] == "demo"
    assert d["goals"]["steps"] == 9000
    assert len(d["days"]) >= 7 and d["sleep"]["asleep_min"] > 0
    assert d["overall"]["state"] in ("steady", "off", "rough")


def test_profile_validation(client):
    signup(client)
    future = str(date.today() + timedelta(days=3))
    assert client.put("/api/profile", json={"birth_date": future}).status_code == 422
    assert client.put("/api/profile", json={"height_cm": 5}).status_code == 422


def test_dashboard_requires_link(client):
    signup(client)
    assert client.get("/api/dashboard").json() == {"linked": False}


def test_site_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Tethered" in r.text
    assert client.get("/static/app.js").status_code == 200


# ------------------------------------------------------------------ Sensor Bio (mocked)
def _jwt(exp):
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"h.{body}.s"


LIVE: dict = {}   # extra live endpoints a test can fill: path -> data rows


@pytest.fixture
def fake_sensorbio(monkeypatch):
    LIVE.clear()
    monkeypatch.setattr(cfg, "SENSORBIO_CLIENT_ID", "cid")
    monkeypatch.setattr(cfg, "SENSORBIO_CLIENT_SECRET", "secret")
    monkeypatch.setattr(sensorbio, "SENSORBIO_CLIENT_ID", "cid")
    monkeypatch.setattr(sensorbio, "SENSORBIO_CLIENT_SECRET", "secret")
    calls = []
    today = date.today()

    def handler(req: httpx.Request):
        calls.append(req)
        p = req.url.path
        if p == "/token":
            form = dict(x.split("=") for x in req.content.decode().split("&"))
            assert form["client_secret"] == "secret"
            return httpx.Response(200, json={"access_token": _jwt(int(time.time()) + 21600),
                                             "refresh_token": "r1", "expires_in": 3600})
        auth = req.headers["authorization"]
        if p == "/v1/organizations/users":
            assert auth == "APIKey org-key"
            return httpx.Response(200, json={"users": [{"id": "sb-77", "email": "pat@example.com", "name": "Pat"}],
                                             "pagination": {"page": 1, "total_pages": 1}})
        assert auth.startswith("Bearer ") or (auth == "APIKey org-key" and req.url.params.get("user_id"))
        if p == "/v1/user":
            return httpx.Response(200, json={"data": {"id": "sb-42", "name": "Ana", "gender": "Female",
                                                      "height": 168, "weight": 60, "goals": {"steps": 10000}}})
        if p == "/v1/scores":
            return httpx.Response(200, json={"data": {"sleep": {"value": 81}, "recovery": {"value": 64}, "activity": 70}})
        if p == "/v1/sleep":
            d = date.fromisoformat(req.url.params["date"])
            end = int(time.mktime((d.year, d.month, d.day, 7, 0, 0, 0, 0, -1)) * 1000)
            return httpx.Response(200, json={"data": [{
                "start_timestamp": end - 8 * 3600_000, "end_timestamp": end, "tz_offset": -360,
                "deep_sleep_mins": 90, "light_sleep_mins": 250, "rem_sleep_mins": 100, "awake_time_mins": 30,
                "score": {"value": 81}, "biometrics": {"resting_bpm": 52, "resting_hrv": 70, "spo2": 97, "brpm": 14}}]})
        if p == "/v1/step/details":
            return httpx.Response(200, json={"daily_steps_goal": 10000, "metrics": [{"name": "steps", "timeseries": [
                {"date": str(today - timedelta(days=i)), "value": 7000 + i} for i in range(7)]}]})
        if p == "/v1/device-info":
            return httpx.Response(200, json={"devices": [{"type": "Sensor Bio Band", "battery_percentage": 77,
                                                          "last_data_uploaded_at_ts": int(time.time() * 1000)}]})
        if p == "/v1/biometrics":
            return httpx.Response(200, json={"data": [{"bpm": 66, "timestamp": int(time.time() * 1000)}]})
        if p in LIVE:
            return httpx.Response(200, json={"data": LIVE[p]})
        return httpx.Response(204)

    real = httpx.Client
    monkeypatch.setattr(sensorbio.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler),
                                                                      **{k: v for k, v in kw.items() if k != "http2"}))
    return calls


def test_sensorbio_oauth_link_and_dashboard(client, fake_sensorbio):
    signup(client)
    url = client.post("/api/band/connect").json()["url"]
    assert url.startswith(cfg.SENSORBIO_AUTH + "/authorize") and "client_id=cid" in url and "secret" not in url
    state = httpx.URL(url).params["state"]

    bad = client.get("/api/band/callback", params={"code": "abc", "state": "forged"}, follow_redirects=False)
    assert "error=state" in bad.headers["location"]

    r = client.get("/api/band/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    assert r.status_code in (302, 307) and "linked=1" in r.headers["location"]
    link = db.q1("SELECT * FROM band_links")
    assert link["provider"] == "sensorbio" and link["external_id"] == "sb-42"
    # profile prefilled from Sensor Bio
    prof = client.get("/api/profile").json()
    assert prof["sex"] == "female" and prof["goal_steps"] == 10000

    d = client.get("/api/dashboard").json()
    assert d["source"] == "sensorbio" and d["scores"] == {"sleep": 81, "recovery": 64, "activity": 70}
    assert d["device"]["battery"] == 77 and d["vitals"]["heart_rate"] == 66
    assert d["sleep"]["asleep_min"] == 440 and d["days"][-1]["steps"] == 7000

    # second load hits the cache, not the API
    n = len(fake_sensorbio)
    client.get("/api/dashboard")
    assert len(fake_sensorbio) == n


def test_expired_token_refreshes(client, fake_sensorbio):
    uid = signup(client)["id"]
    state = httpx.URL(client.post("/api/band/connect").json()["url"]).params["state"]
    client.get("/api/band/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    db.ex("UPDATE band_links SET token_expires='2000-01-01T00:00:00+00:00' WHERE user_id=?", uid)
    db.ex("DELETE FROM api_cache")
    assert client.get("/api/dashboard").status_code == 200
    assert any(r.url.path == "/token" and b"refresh_token" in r.content for r in fake_sensorbio)


# ------------------------------------------------------------------ organization API key
@pytest.fixture
def org(client, fake_sensorbio, monkeypatch):
    monkeypatch.setattr(cfg, "SENSORBIO_API_KEY", "org-key")
    monkeypatch.setattr(cfg, "ADMIN_EMAILS", {"boss@example.com"})
    return fake_sensorbio


def test_admin_pages_are_admin_only(client, org):
    me = signup(client)
    assert me["is_admin"] is False and me["org_available"] is True
    for path in ("/api/admin/org-users", "/api/admin/link-requests", "/api/admin/accounts"):
        assert client.get(path).status_code == 403
    assert client.post("/api/admin/links", json={"user_id": me["id"], "external_id": "sb-77"}).status_code == 403


def test_org_link_flow(client, org):
    pat = signup(client, "pat@example.com", "Pat Lee")
    assert client.post("/api/band/org-request").status_code == 201
    assert client.get("/api/me").json()["org_request"] is True
    client.post("/api/auth/logout")

    boss = signup(client, "boss@example.com", "Boss")
    assert boss["is_admin"] is True
    users = client.get("/api/admin/org-users").json()["users"]
    assert users == [{"id": "sb-77", "email": "pat@example.com", "name": "Pat", "linked_to": None}]
    reqs = client.get("/api/admin/link-requests").json()["requests"]
    assert [r["user_id"] for r in reqs] == [pat["id"]]

    assert client.post("/api/admin/links", json={"user_id": pat["id"], "external_id": "sb-77"}).status_code == 201
    link = db.q1("SELECT * FROM band_links WHERE user_id=?", pat["id"])
    assert link["auth_mode"] == "org" and link["external_id"] == "sb-77" and link["access_token"] is None
    assert client.get("/api/admin/link-requests").json()["requests"] == []
    assert client.get("/api/admin/org-users").json()["users"][0]["linked_to"]["user_id"] == pat["id"]
    # the same band can't go to a second person
    other = db.ex("INSERT INTO users (name) VALUES ('Other')")
    assert client.post("/api/admin/links", json={"user_id": other, "external_id": "sb-77"}).status_code == 409
    client.post("/api/auth/logout")

    # Pat's data is read with the org key + their Sensor Bio user id, never a bearer token
    client.post("/api/auth/login", json={"email": "pat@example.com", "password": "correct horse"})
    org.clear()
    d = client.get("/api/dashboard").json()
    assert d["source"] == "sensorbio" and d["scores"]["sleep"] == 81
    data_calls = [r for r in org if r.url.path.startswith("/v1/")]
    assert data_calls and all(r.headers["authorization"] == "APIKey org-key" and r.url.params["user_id"] == "sb-77"
                              for r in data_calls)
    assert client.get("/api/me").json()["band"]["auth_mode"] == "org"
    notes = client.get("/api/notifications").json()["items"]
    assert notes[0]["title"] == "Your band is linked"


def test_org_link_unavailable_without_key(client, fake_sensorbio):
    signup(client)
    assert client.post("/api/band/org-request").status_code == 503


# ------------------------------------------------------------------ Android app
def test_app_oauth_hands_code_back_to_app(client, fake_sensorbio):
    signup(client)
    r = client.post("/api/band/connect", json={"app": True}).json()
    assert r["callback_scheme"] == "tethered"
    state = httpx.URL(r["url"]).params["state"]
    assert state.startswith("app.")

    # the sign-in sheet has no cookie: the callback must not link, only hand the code to the app
    anon = TestClient(app, base_url="http://testserver")
    cb = anon.get("/api/band/callback", params={"code": "abc", "state": state}, follow_redirects=False)
    loc = cb.headers["location"]
    assert loc.startswith("tethered://band/callback?") and "code=abc" in loc
    assert db.q1("SELECT * FROM band_links") is None
    denied = anon.get("/api/band/callback", params={"error": "access_denied", "state": state}, follow_redirects=False)
    assert denied.headers["location"] == "tethered://band/callback?error=access_denied"

    # someone else can't use this person's state
    other = TestClient(app, base_url="http://testserver")
    other.post("/api/auth/signup", json={"name": "Eve", "email": "eve@example.com", "password": "correct horse"})
    assert other.post("/api/band/complete", json={"code": "abc", "state": state}).status_code == 400

    me = client.post("/api/band/complete", json={"code": "abc", "state": state})
    assert me.status_code == 200 and me.json()["band"]["provider"] == "sensorbio"
    # single use
    assert client.post("/api/band/complete", json={"code": "abc", "state": state}).status_code == 400


def test_website_states_cant_complete_in_app(client, fake_sensorbio):
    signup(client)
    state = httpx.URL(client.post("/api/band/connect").json()["url"]).params["state"]
    assert client.post("/api/band/complete", json={"code": "abc", "state": state}).status_code == 400


def test_join_link_hands_off_to_app(client, monkeypatch):
    r = client.get("/join/ABCD-2345")
    assert r.status_code == 200 and "tethered://join/ABCD-2345" in r.text
    r = client.get("/join/<script>")
    assert "<script>\"" not in r.text and "tethered://join/script" in r.text
    assert client.get("/.well-known/assetlinks.json").status_code == 404
    import app.main as main
    monkeypatch.setattr(main, "ANDROID_CERT_SHA256", ["AB:CD"])
    links = client.get("/.well-known/assetlinks.json").json()
    assert links[0]["target"] == {"namespace": "android_app", "package_name": "com.tethered.app",
                                  "sha256_cert_fingerprints": ["AB:CD"]}


def test_apple_app_site_association(client, monkeypatch):
    assert client.get("/.well-known/apple-app-site-association").status_code == 404
    import app.main as main
    monkeypatch.setattr(main, "IOS_APP_ID", "TEAM123.com.tethered.app")
    aasa = client.get("/.well-known/apple-app-site-association")
    assert aasa.headers["content-type"].startswith("application/json")
    assert aasa.json()["applinks"]["details"][0] == {"appIDs": ["TEAM123.com.tethered.app"],
                                                     "components": [{"/": "/join/*"}]}


def test_sdk_token_exchange_never_leaks_the_key(client, monkeypatch):
    from app import sensorbio
    assert client.post("/api/band/sdk-token").status_code == 401           # must be signed in to our site
    signup(client)
    assert client.post("/api/band/sdk-token").status_code == 503           # no SDK key configured

    monkeypatch.setattr(cfg, "SENSORBIO_SDK_KEY", "sbsk_secret_value")
    seen = []

    class FakeClient:
        def __init__(self, *a, **kw): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def post(self, url, json=None, headers=None):
            seen.append((url, headers))
            n = len(seen)
            body = {"sdk_token": f"sbst_{n}", "organization_id": "org-1", "expires_in_seconds": 300}
            return type("R", (), {"status_code": 200, "content": b"x", "json": lambda self: body})()

    monkeypatch.setattr(sensorbio.httpx, "Client", FakeClient)
    a, b = client.post("/api/band/sdk-token"), client.post("/api/band/sdk-token")
    uid = db.q1("SELECT id FROM users")["id"]
    assert a.status_code == 200 and a.json() == {"sdk_token": "sbst_1", "organization_id": "org-1", "expires_in_seconds": 300,
                                                 "user_id": f"tethered-{uid}"}
    assert b.json()["sdk_token"] == "sbst_2"                                # fresh token each time, never cached
    assert "sbsk_secret_value" not in a.text and a.headers["cache-control"] == "no-store"
    assert seen[0][0].endswith("/sdk/v1/token") and seen[0][1]["Authorization"] == "SDKKey sbsk_secret_value"
