"""Cross-origin write protection and snapshot freshness regressions."""
from datetime import date, datetime, timezone

import httpx
import pytest

from src import db


@pytest.fixture
async def client(tmp_db, monkeypatch):
    from src import config
    monkeypatch.setattr(config.get_settings(), "db_path", tmp_db)
    from src.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://house") as c:
        yield c


async def test_same_host_origin_can_post(client):
    response = await client.post("/sync", headers={"Origin": "http://house:8440"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://house:8440"


async def test_foreign_origin_cannot_post(client):
    response = await client.post("/sync", headers={"Origin": "https://elsewhere.example"})
    assert response.status_code == 403


async def test_no_origin_post_remains_available_for_cron(client):
    assert (await client.post("/sync")).status_code == 200


async def test_allowed_origins_override(client, monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://dashboard.example, https://other.example")
    response = await client.post("/sync", headers={"Origin": "https://dashboard.example"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://dashboard.example"


async def test_foreign_preflight_has_no_cors_allow_origin(client):
    response = await client.options("/sync", headers={
        "Origin": "https://elsewhere.example",
        "Access-Control-Request-Method": "POST",
    })
    assert "access-control-allow-origin" not in response.headers


async def test_snapshot_skips_accounts_from_failed_refresh(client, tmp_db, monkeypatch):
    for item_id in ("fresh", "stale"):
        db.insert_item(tmp_db, item_id=item_id, access_token=item_id, institution_id=None,
                       institution_name=item_id, environment="sandbox")
        db.upsert_account(tmp_db, item_id, {"account_id": f"{item_id}-acct", "name": item_id,
                                             "type": "depository", "balances": {"current": 10}})
    from src import main

    async def refresh():
        return {"results": [{"item_id": "fresh", "status": "ok", "accounts": 1},
                            {"item_id": "stale", "status": "error:ITEM_LOGIN_REQUIRED"}]}

    monkeypatch.setattr(main, "refresh_balances", refresh)
    monkeypatch.setattr(db, "local_today", lambda: date(2026, 10, 31))
    response = await client.post("/snapshot")
    assert response.status_code == 200
    assert response.json()["skipped_item_ids"] == ["stale"]
    assert response.json()["skipped_items"] == 1
    with db.connect(tmp_db) as conn:
        assert [row["account_id"] for row in conn.execute("SELECT account_id FROM balance_snapshots")] == ["fresh-acct"]


async def test_default_month_uses_household_day(client, monkeypatch):
    from src import db as db_module
    actual_local_today = db_module.local_today
    # It is already November in UTC but still October for the household.
    monkeypatch.setattr(db_module, "local_today", lambda: actual_local_today(datetime(2026, 11, 1, 2, 10, tzinfo=timezone.utc)))
    assert (await client.get("/budgets")).json()["month"] == "2026-10"
