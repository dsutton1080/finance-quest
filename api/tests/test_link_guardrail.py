"""The production-Link guardrail: new-item link tokens are refused in
production unless ALLOW_PRODUCTION_LINK is set; update mode is always allowed."""
import httpx
import pytest
import respx
from httpx import Response

from src import db

PROD = "https://production.plaid.com"


@pytest.fixture
async def prod_client(tmp_db, monkeypatch):
    from src import config
    s = config.get_settings()
    monkeypatch.setattr(s, "db_path", tmp_db)
    monkeypatch.setattr(s, "plaid_env", "production")
    monkeypatch.setattr(s, "allow_production_link", False)
    from src.main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_new_item_refused_in_production(prod_client):
    r = await prod_client.post("/link/token", json={})
    assert r.status_code == 403
    assert "ALLOW_PRODUCTION_LINK" in r.json()["detail"]


@respx.mock
async def test_update_mode_allowed_in_production(prod_client, tmp_db):
    db.insert_item(tmp_db, item_id="item-1", access_token="tok",
                   institution_id="ins_1", institution_name="Acme CU", environment="production")
    respx.post(f"{PROD}/link/token/create").mock(
        return_value=Response(200, json={"link_token": "lt-update"})
    )
    r = await prod_client.post("/link/token", json={"item_id": "item-1"})
    assert r.status_code == 200
    assert r.json()["update_mode"] is True


@respx.mock
async def test_new_item_allowed_when_flag_set(prod_client, monkeypatch):
    from src import config
    monkeypatch.setattr(config.get_settings(), "allow_production_link", True)
    respx.post(f"{PROD}/link/token/create").mock(
        return_value=Response(200, json={"link_token": "lt-new"})
    )
    r = await prod_client.post("/link/token", json={})
    assert r.status_code == 200
