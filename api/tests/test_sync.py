import pytest
import respx
from httpx import Response

from src import db
from src.plaid_client import PlaidClient
from src.sync import sync_item

BASE = "https://sandbox.plaid.com"


def _seed(tmp_db):
    db.insert_item(
        tmp_db, item_id="item-1", access_token="tok",
        institution_id="ins_1", institution_name="Test Bank", environment="sandbox",
    )
    db.upsert_account(tmp_db, "item-1", {
        "account_id": "acct-1", "name": "Checking", "type": "depository",
        "subtype": "checking", "balances": {"current": 100.0},
    })
    return dict(db.get_item(tmp_db, "item-1"))


def _txn(tid: str, amount: float = 10.0, pending: bool = False, pending_id: str | None = None):
    return {
        "transaction_id": tid,
        "account_id": "acct-1",
        "amount": amount,
        "iso_currency_code": "USD",
        "date": "2026-06-10",
        "name": f"Merchant {tid}",
        "merchant_name": f"Merchant {tid}",
        "pending": pending,
        "pending_transaction_id": pending_id,
        "payment_channel": "online",
        "personal_finance_category": {"primary": "FOOD_AND_DRINK", "detailed": "FOOD_AND_DRINK_FAST_FOOD"},
    }


def _sync_page(added=(), modified=(), removed=(), cursor="c-end", has_more=False):
    return {
        "added": list(added), "modified": list(modified), "removed": list(removed),
        "next_cursor": cursor, "has_more": has_more,
    }


def _no_recurring():
    return respx.post(f"{BASE}/transactions/recurring/get").mock(
        return_value=Response(400, json={
            "error_type": "INVALID_REQUEST", "error_code": "PRODUCTS_NOT_SUPPORTED",
            "error_message": "not enabled",
        })
    )


@respx.mock
async def test_multi_page_cursor_loop(tmp_db):
    item = _seed(tmp_db)
    pages = [
        Response(200, json=_sync_page(added=[_txn("t1"), _txn("t2")], cursor="c1", has_more=True)),
        Response(200, json=_sync_page(added=[_txn("t3")], cursor="c2", has_more=False)),
    ]
    respx.post(f"{BASE}/transactions/sync").mock(side_effect=pages)
    _no_recurring()

    async with PlaidClient(BASE, "cid", "sec") as pc:
        result = await sync_item(pc, tmp_db, item)

    assert result["status"] == "ok"
    assert result["added"] == 3
    assert db.get_cursor(tmp_db, "item-1") == "c2"
    with db.connect(tmp_db) as conn:
        assert conn.execute("SELECT COUNT(*) c FROM transactions").fetchone()["c"] == 3


@respx.mock
async def test_pending_promoted_to_posted(tmp_db):
    item = _seed(tmp_db)
    respx.post(f"{BASE}/transactions/sync").mock(side_effect=[
        Response(200, json=_sync_page(added=[_txn("pend-1", pending=True)], cursor="c1")),
        Response(200, json=_sync_page(added=[_txn("post-1", pending_id="pend-1")], cursor="c2")),
    ])
    _no_recurring()

    async with PlaidClient(BASE, "cid", "sec") as pc:
        await sync_item(pc, tmp_db, item)
        await sync_item(pc, tmp_db, dict(db.get_item(tmp_db, "item-1")))

    with db.connect(tmp_db) as conn:
        rows = conn.execute("SELECT transaction_id, pending FROM transactions").fetchall()
    assert len(rows) == 1
    assert rows[0]["transaction_id"] == "post-1"
    assert rows[0]["pending"] == 0


@respx.mock
async def test_removed_transactions_deleted(tmp_db):
    item = _seed(tmp_db)
    respx.post(f"{BASE}/transactions/sync").mock(side_effect=[
        Response(200, json=_sync_page(added=[_txn("t1"), _txn("t2")], cursor="c1")),
        Response(200, json=_sync_page(removed=[{"transaction_id": "t1"}], cursor="c2")),
    ])
    _no_recurring()

    async with PlaidClient(BASE, "cid", "sec") as pc:
        await sync_item(pc, tmp_db, item)
        await sync_item(pc, tmp_db, dict(db.get_item(tmp_db, "item-1")))

    with db.connect(tmp_db) as conn:
        rows = conn.execute("SELECT transaction_id FROM transactions").fetchall()
    assert [r["transaction_id"] for r in rows] == ["t2"]


@respx.mock
async def test_mid_pagination_failure_keeps_old_cursor(tmp_db):
    item = _seed(tmp_db)
    db.save_sync_result(tmp_db, "item-1", cursor="c-old", status="ok")
    respx.post(f"{BASE}/transactions/sync").mock(side_effect=[
        Response(200, json=_sync_page(added=[_txn("t1")], cursor="c1", has_more=True)),
        Response(400, json={"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED",
                            "error_message": "relink"}),
    ])

    async with PlaidClient(BASE, "cid", "sec") as pc:
        result = await sync_item(pc, tmp_db, item)

    assert result["status"] == "error:ITEM_LOGIN_REQUIRED"
    assert db.get_cursor(tmp_db, "item-1") == "c-old"  # not advanced
    assert db.get_item(tmp_db, "item-1")["status"] == "login_required"
    with db.connect(tmp_db) as conn:
        # no partial writes from the failed loop
        assert conn.execute("SELECT COUNT(*) c FROM transactions").fetchone()["c"] == 0


@respx.mock
async def test_recurring_endpoint_used_when_available(tmp_db):
    item = _seed(tmp_db)
    respx.post(f"{BASE}/transactions/sync").mock(
        return_value=Response(200, json=_sync_page(added=[_txn("t1", 15.49)]))
    )
    respx.post(f"{BASE}/transactions/recurring/get").mock(
        return_value=Response(200, json={
            "inflow_streams": [],
            "outflow_streams": [{
                "stream_id": "plaid-stream-1",
                "account_id": "acct-1",
                "merchant_name": "Netflix",
                "description": "NETFLIX.COM",
                "frequency": "MONTHLY",
                "average_amount": {"amount": 15.49},
                "last_amount": {"amount": 15.49},
                "first_date": "2026-01-05",
                "last_date": "2026-06-05",
                "predicted_next_date": "2026-07-05",
                "is_active": True,
                "transaction_ids": ["t1"],
                "personal_finance_category": {"primary": "ENTERTAINMENT", "detailed": None},
            }],
        })
    )

    async with PlaidClient(BASE, "cid", "sec") as pc:
        result = await sync_item(pc, tmp_db, item)

    assert result["streams"] == 1
    with db.connect(tmp_db) as conn:
        row = conn.execute("SELECT * FROM recurring_streams").fetchone()
    assert row["stream_id"] == "plaid-stream-1"
    assert row["source"] == "plaid"
    assert row["next_due_date"] == "2026-07-05"
