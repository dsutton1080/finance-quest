"""Live tests against the real Plaid sandbox. Run with: pytest -m live
Requires real sandbox credentials in the environment (PLAID_CLIENT_ID,
PLAID_SECRET_SANDBOX with PLAID_ENV=sandbox); auto-skips otherwise."""
import asyncio
import os

import httpx
import pytest

from src import db

pytestmark = pytest.mark.live

_sandbox_secret = (
    os.environ.get("PLAID_SECRET_SANDBOX") or os.environ.get("PLAID_SECRET") or ""
).strip()
_HAS_CREDS = (
    os.environ.get("PLAID_ENV") == "sandbox"
    and os.environ.get("PLAID_CLIENT_ID", "").strip() not in ("", "test-client-id")
    and _sandbox_secret not in ("", "test-secret")
)

skip_reason = "real Plaid sandbox credentials not configured"


@pytest.fixture
async def app_client(tmp_db, monkeypatch):
    from src import config
    monkeypatch.setattr(config.get_settings(), "db_path", tmp_db)
    from src.main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=120) as c:
        yield c


@pytest.mark.skipif(not _HAS_CREDS, reason=skip_reason)
async def test_full_sandbox_flow(app_client, tmp_db):
    from src.config import get_settings
    from src.plaid_client import PlaidClient

    settings = get_settings()
    async with PlaidClient(settings.plaid_base_url, settings.plaid_client_id,
                           settings.active_secret) as pc:
        pub = await pc.sandbox_public_token()

    # Exchange through the app's own endpoint (exercises item+accounts+initial sync)
    r = await app_client.post("/link/exchange", json={"public_token": pub["public_token"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["accounts"] > 0

    items = db.get_items(tmp_db)
    assert len(items) == 1
    item_id = items[0]["item_id"]

    # Sandbox (like a freshly-linked real bank) generates transactions
    # asynchronously, so poll the cursor-based /sync until data lands.
    n = 0
    for _ in range(15):
        r = await app_client.post("/sync")
        assert r.status_code == 200
        assert r.json()["results"][0]["status"] == "ok"
        with db.connect(tmp_db) as conn:
            n = conn.execute("SELECT COUNT(*) c FROM transactions").fetchone()["c"]
        if n > 0:
            break
        await asyncio.sleep(2)
    assert n > 0, "no transactions after polling /sync — sandbox never produced data"

    # Snapshot writes one row per account
    r = await app_client.post("/snapshot")
    assert r.status_code == 200
    assert r.json()["accounts"] > 0

    # Force re-auth and confirm the item flips to login_required on next sync
    async with PlaidClient(settings.plaid_base_url, settings.plaid_client_id,
                           settings.active_secret) as pc:
        await pc.sandbox_reset_login(items[0]["access_token"])
    r = await app_client.post("/sync")
    assert r.json()["results"][0]["status"] == "error:ITEM_LOGIN_REQUIRED"
    assert db.get_item(tmp_db, item_id)["status"] == "login_required"

    # Update-mode link token is allowed for the broken item
    r = await app_client.post("/link/token", json={"item_id": item_id})
    assert r.status_code == 200
    assert r.json()["update_mode"] is True
