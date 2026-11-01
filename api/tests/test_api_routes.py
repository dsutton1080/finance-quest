"""Route-level tests via httpx ASGITransport against the FastAPI app."""
from datetime import date, timedelta

import httpx
import pytest
import respx
from httpx import Response

from src import db

BASE = "https://sandbox.plaid.com"


@pytest.fixture
async def client(tmp_db, monkeypatch):
    from src import config
    monkeypatch.setattr(config.get_settings(), "db_path", tmp_db)
    from src.main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def _seed_data(tmp_db):
    db.insert_item(tmp_db, item_id="item-1", access_token="tok",
                   institution_id="ins_1", institution_name="Test Bank", environment="sandbox")
    db.upsert_account(tmp_db, "item-1", {
        "account_id": "acct-1", "name": "Checking", "type": "depository",
        "subtype": "checking", "balances": {"current": 500.0, "available": 480.0},
    })
    now = db.utcnow()
    with db.connect(tmp_db) as conn:
        conn.execute(
            """INSERT INTO transactions
               (transaction_id, account_id, amount, date, name, merchant_name,
                pending, pfc_primary, pfc_detailed, updated_at)
               VALUES ('t1', 'acct-1', 25.0, '2026-06-10', 'SQ *COFFEE SHOP #12',
                       'SQ *COFFEE SHOP #12', 0, 'FOOD_AND_DRINK', NULL, ?)""",
            (now,),
        )
        conn.commit()


async def test_health_empty(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_transactions_effective_category_and_override(client, tmp_db):
    _seed_data(tmp_db)
    r = await client.get("/transactions")
    txn = r.json()["transactions"][0]
    assert txn["effective_category"] == "FOOD_AND_DRINK"
    assert txn["category_provenance"] == "plaid"

    # per-transaction override + merchant rule
    r = await client.patch("/transactions/t1/category",
                           json={"category": "ENTERTAINMENT", "apply_to_merchant": True})
    assert r.status_code == 200

    r = await client.get("/transactions")
    txn = r.json()["transactions"][0]
    assert txn["effective_category"] == "ENTERTAINMENT"
    assert txn["category_provenance"] == "override"

    # clearing the txn override leaves the merchant rule in effect
    r = await client.patch("/transactions/t1/category",
                           json={"category": None, "apply_to_merchant": False})
    r = await client.get("/transactions")
    txn = r.json()["transactions"][0]
    assert txn["effective_category"] == "ENTERTAINMENT"
    assert txn["category_provenance"] == "rule"


async def test_category_filter_honors_overrides(client, tmp_db):
    _seed_data(tmp_db)
    r = await client.get("/transactions", params={"category": "FOOD_AND_DRINK"})
    assert len(r.json()["transactions"]) == 1
    r = await client.get("/transactions", params={"category": "TRAVEL"})
    assert len(r.json()["transactions"]) == 0


async def test_invalid_category_rejected(client, tmp_db):
    _seed_data(tmp_db)
    r = await client.patch("/transactions/t1/category",
                           json={"category": "PIZZA_MONEY", "apply_to_merchant": False})
    assert r.status_code == 422


async def test_budgets_crud_and_spend(client, tmp_db):
    _seed_data(tmp_db)
    r = await client.put("/budgets/FOOD_AND_DRINK", json={"monthly_limit": 200.0})
    assert r.status_code == 422  # budgets belong to a person
    r = await client.put("/budgets/FOOD_AND_DRINK", params={"person": 1}, json={"monthly_limit": 200.0})
    assert r.status_code == 200

    r = await client.get("/budgets", params={"month": "2026-06"})
    body = r.json()
    b = body["budgets"][0]
    assert b["spent"] == 25.0
    assert b["remaining"] == 175.0
    assert body["unbudgeted_spend"] == 0.0

    r = await client.delete("/budgets/FOOD_AND_DRINK", params={"person": 1})
    assert r.status_code == 200
    r = await client.delete("/budgets/FOOD_AND_DRINK", params={"person": 1})
    assert r.status_code == 404


async def test_unbudgeted_spend(client, tmp_db):
    _seed_data(tmp_db)
    r = await client.get("/budgets", params={"month": "2026-06"})
    assert r.json()["unbudgeted_spend"] == 25.0


async def test_networth_series_with_snapshots(client, tmp_db):
    _seed_data(tmp_db)
    # relative date: a fixed one ages out of the 30-day window
    snap_day = (db.local_today() - timedelta(days=5)).isoformat()
    db.upsert_snapshot(tmp_db, account_id="acct-1", snapshot_date=snap_day,
                       current_balance=450.0, available_balance=450.0, credit_limit=None)
    r = await client.get("/networth", params={"days": 30})
    series = r.json()["series"]
    assert series[0] == {"date": snap_day, "assets": 450.0, "liabilities": 0.0, "net": 450.0}
    # live balances appended as today's point
    assert series[-1]["assets"] == 500.0


async def test_items_listing(client, tmp_db):
    _seed_data(tmp_db)
    r = await client.get("/items")
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["accounts"] == 1
    assert items[0]["institution_name"] == "Test Bank"


@respx.mock
async def test_link_token_sandbox_allowed(client):
    respx.post(f"{BASE}/link/token/create").mock(
        return_value=Response(200, json={"link_token": "lt-1"})
    )
    r = await client.post("/link/token", json={})
    assert r.status_code == 200
    assert r.json() == {"link_token": "lt-1", "update_mode": False}


async def test_conditional_category_consistent_across_views(client, tmp_db, monkeypatch):
    _seed_data(tmp_db)
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 15))
    from src.categorize import normalize_merchant
    from src.main import _finance_data
    with db.connect(tmp_db) as conn:
        conn.execute("INSERT INTO transaction_rules (merchant_normalized, category, created_at, updated_at) VALUES (?, 'TRAVEL', '2026-01-01', '2026-01-01')", (normalize_merchant('SQ *COFFEE SHOP #12'),))
        conn.commit()
        data, cfg = _finance_data()
        classified = data.load_classified(conn, cfg, '2026-06-01', '2026-06-30')
    assert classified[0]['category'] == 'TRAVEL'
    transactions = (await client.get('/transactions')).json()['transactions']
    assert transactions[0]['effective_category'] == 'TRAVEL'
    categories = (await client.get('/categories')).json()['categories']
    assert next(c for c in categories if c['code'] == 'TRAVEL')['month_spend'] == 25
    flow = (await client.get('/flow', params={'start': '2026-06-01', 'end': '2026-06-30'})).json()
    assert any(n['id'] == 'category:TRAVEL' and n['amount'] == 25 for n in flow['nodes'])
