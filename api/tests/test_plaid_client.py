import json

import pytest
import respx
from httpx import Response

from src.plaid_client import PlaidClient, PlaidError

BASE = "https://sandbox.plaid.com"


def _client() -> PlaidClient:
    return PlaidClient(BASE, "cid", "sec")


@respx.mock
async def test_credentials_injected_into_body():
    route = respx.post(f"{BASE}/accounts/get").mock(
        return_value=Response(200, json={"accounts": [], "item": {}})
    )
    async with _client() as pc:
        await pc.get_accounts("tok")
    body = json.loads(route.calls.last.request.content)
    assert body["client_id"] == "cid"
    assert body["secret"] == "sec"
    assert body["access_token"] == "tok"


@respx.mock
async def test_link_token_new_vs_update_mode():
    route = respx.post(f"{BASE}/link/token/create").mock(
        return_value=Response(200, json={"link_token": "lt-1"})
    )
    async with _client() as pc:
        await pc.create_link_token()
        new_body = json.loads(route.calls[0].request.content)
        await pc.create_link_token(access_token="tok")
        upd_body = json.loads(route.calls[1].request.content)

    assert new_body["products"] == ["transactions"]
    assert "access_token" not in new_body
    assert upd_body["access_token"] == "tok"
    assert "products" not in upd_body


@respx.mock
async def test_sync_cursor_omitted_when_none():
    route = respx.post(f"{BASE}/transactions/sync").mock(
        return_value=Response(200, json={"added": [], "modified": [], "removed": [],
                                         "next_cursor": "c1", "has_more": False})
    )
    async with _client() as pc:
        await pc.transactions_sync("tok", None)
        first = json.loads(route.calls[0].request.content)
        await pc.transactions_sync("tok", "c1")
        second = json.loads(route.calls[1].request.content)

    assert "cursor" not in first
    assert second["cursor"] == "c1"


@respx.mock
async def test_plaid_error_mapped():
    respx.post(f"{BASE}/transactions/sync").mock(
        return_value=Response(400, json={
            "error_type": "ITEM_ERROR",
            "error_code": "ITEM_LOGIN_REQUIRED",
            "error_message": "the login details of this item have changed",
        })
    )
    async with _client() as pc:
        with pytest.raises(PlaidError) as exc:
            await pc.transactions_sync("tok", None)
    assert exc.value.error_code == "ITEM_LOGIN_REQUIRED"
    assert exc.value.status == 400


@respx.mock
async def test_non_json_error_body():
    respx.post(f"{BASE}/item/get").mock(return_value=Response(502, text="bad gateway"))
    async with _client() as pc:
        with pytest.raises(PlaidError) as exc:
            await pc.get_item("tok")
    assert exc.value.error_code == "UNKNOWN"
    assert exc.value.status == 502
