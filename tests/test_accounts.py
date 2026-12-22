import json

import httpx
import pytest
from fastapi.testclient import TestClient

from stocklens import accounts, feeds
from stocklens.api import app

CREDS = {"email": "example@example.org", "password": "dummy-test-password"}
WRITE = {"X-StockLens": "1"}


@pytest.fixture
def auth(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://test-project.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_dummy")
    calls = []
    queue = []

    def handle(req):
        assert req.url.host == "test-project.supabase.co"
        assert req.headers["apikey"] == "sb_publishable_dummy"
        calls.append(req)
        return queue.pop(0)

    with httpx.Client(transport=httpx.MockTransport(handle)) as upstream:
        monkeypatch.setattr(accounts, "HTTP", upstream)
        yield TestClient(app, base_url="https://testserver"), queue, calls


def test_disabled_without_config_or_with_privileged_key(auth, monkeypatch):
    client, _q, calls = auth
    for value in ["", "sb_secret_dummy", "legacy.jwt.key"]:
        monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", value)
        assert not client.get("/api/account").json()["enabled"]
        assert (
            client.post("/api/account/login", json=CREDS, headers=WRITE).status_code
            == 503
        )
    assert not calls


def test_account_isolation_and_csrf(auth):
    client, _q, calls = auth
    assert client.get("/api/watchlist").status_code == 401
    assert client.get("/personal/api/watchlist").status_code == 404
    for path, method in [
        ("/api/account/login", "POST"),
        ("/api/account", "DELETE"),
        ("/api/watchlist/MSFT", "PUT"),
        ("/api/watchlist/MSFT", "DELETE"),
    ]:
        assert client.request(method, path, json=CREDS).status_code == 403
    assert not calls


def test_signup_confirm_login_watchlist_logout(auth):
    client, q, calls = auth
    q.extend(
        [
            httpx.Response(200, json={"id": "pending"}),
            httpx.Response(
                200,
                json={
                    "access_token": "user.test.token",
                    "refresh_token": "never-expose",
                    "expires_in": 3600,
                },
            ),
            httpx.Response(200, json={"email": CREDS["email"]}),
            httpx.Response(201),
            httpx.Response(409, json={"code": "23505"}),
            httpx.Response(200, json=[{"symbol": "BRK-B"}]),
            httpx.Response(204),
            httpx.Response(204),
        ]
    )
    res = client.post("/api/account/signup", headers=WRITE, json=CREDS)
    assert res.json() == {"confirmation": True} and not res.cookies
    res = client.post("/api/account/login", headers=WRITE, json=CREDS)
    assert res.json() == {"confirmation": False}
    assert all(
        attr in res.headers["set-cookie"]
        for attr in ["HttpOnly", "Secure", "SameSite=lax", "Path=/"]
    )
    assert calls[1].url.params["grant_type"] == "password"
    assert client.get("/api/account").json()["email"] == CREDS["email"]
    assert client.put("/api/watchlist/INVALID!", headers=WRITE).status_code == 422
    for _ in range(2):
        assert client.put(
            "/api/watchlist/brk.b?user_id=another", headers=WRITE
        ).json() == {"symbol": "BRK-B"}
        assert json.loads(calls[-1].content) == {"symbol": "BRK-B"}
    rows = client.get("/api/watchlist")
    assert rows.headers["cache-control"] == "private, no-store"
    assert rows.json() == [{"symbol": "BRK-B"}]
    assert client.delete("/api/watchlist/BRK-B", headers=WRITE).is_success
    assert calls[-1].url.params["symbol"] == "eq.BRK-B"
    assert client.delete("/api/account", headers=WRITE).json()["revoked"]
    assert client.get("/api/watchlist").status_code == 401
    assert all(
        c.headers["authorization"] == "Bearer user.test.token" for c in calls[2:]
    )
    assert not q


def test_expired_and_failed_upstream(auth):
    client, q, _calls = auth
    client.cookies.set(accounts.COOKIE, "expired")
    q.extend(
        [
            httpx.Response(401),
            httpx.Response(401),
            httpx.Response(502, text="upstream-secret"),
        ]
    )
    assert client.get("/api/account").json() == {"enabled": True, "email": None}
    assert client.get("/api/watchlist").status_code == 401
    res = client.get("/api/watchlist")
    assert res.status_code == 503 and "upstream-secret" not in res.text


def test_private_feed_requires_verified_server_identity(auth, monkeypatch):
    from stocklens import alpaca, public_data, yahoo

    client, queue, calls = auth
    monkeypatch.setenv("STOCKLENS_ALPACA_USER_ID", "owner-id")
    monkeypatch.setattr(public_data, "search", lambda q: [{"symbol": "OWNER"}])
    monkeypatch.setattr(feeds, "search", lambda q: [])
    monkeypatch.setattr(
        alpaca,
        "market",
        lambda s: (_ for _ in ()).throw(yahoo.ProviderError("Alpaca offline")),
    )
    monkeypatch.setattr(
        feeds, "market", lambda s: pytest.fail("Unexpected public price request")
    )
    path = "/api/search?q=test&user_id=owner-id"
    assert client.get(path).json() == []
    client.cookies.set(accounts.COOKIE, "token")
    for uid, verified, expected in [
        ("other", True, []),
        ("owner-id", False, []),
        ("owner-id", True, [{"symbol": "OWNER"}]),
    ]:
        profile = {"id": uid, "email_confirmed_at": "2026-01-01" if verified else None}
        queue.append(httpx.Response(200, json=profile))
        res = client.get(path)
        assert res.json() == expected
        assert res.headers["cache-control"] == "private, no-store"
        assert calls[-1].headers["authorization"] == "Bearer token"
    for route in ["quote", "research"]:
        queue.append(httpx.Response(200, json=profile))
        assert client.get(f"/api/{route}/MSFT").json()["detail"] == "Alpaca offline"
    queue.append(httpx.Response(401))
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("code", [400, 401, 403, 422])
def test_login_never_sends_email_or_reveals_account(auth, code):
    client, queue, calls = auth
    queue.append(httpx.Response(code, json={"error_code": "invalid_credentials"}))
    res = client.post("/api/account/login", headers=WRITE, json=CREDS)
    assert res.status_code == 401
    assert "Incorrect email or password" in res.json()["detail"]
    assert "Create account" in res.json()["detail"]
    assert not res.cookies
    assert len(calls) == 1 and calls[0].url.path == "/auth/v1/token"
    assert calls[0].url.params["grant_type"] == "password"


def test_live_owner_only(auth, monkeypatch):
    from stocklens import alpaca

    client, queue, _calls = auth
    monkeypatch.setenv("STOCKLENS_ALPACA_USER_ID", "owner")
    monkeypatch.setattr(alpaca, "live", lambda symbols: {"symbols": symbols})
    path = "/api/live?symbols=msft,brk.b"
    assert client.get(path).status_code == 403
    client.cookies.set(accounts.COOKIE, "user.test")
    for uid, status in [("other", 403), ("owner", 200)]:
        queue.append(
            httpx.Response(200, json={"id": uid, "email_confirmed_at": "verified"})
        )
        res = client.get(path)
        assert res.status_code == status
    assert res.json() == {"symbols": ["MSFT", "BRK-B"]}
    assert res.headers["cache-control"] == "private, no-store"
