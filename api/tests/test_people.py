"""Household profiles: migration, per-person scoping, owner reassignment."""
import sqlite3

import httpx
import pytest

from src import db


@pytest.fixture
async def client(tmp_db, monkeypatch):
    from src import config
    monkeypatch.setattr(config.get_settings(), "db_path", tmp_db)
    from src.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


def _seed_two(tmp_db):
    """User 1 (1) and User 2 (2) each get a bank, an account and a June purchase."""
    for pid, item, acct, amt in ((1, "item-d", "acct-d", 25.0), (2, "item-c", "acct-c", 40.0)):
        db.insert_item(tmp_db, item_id=item, access_token="tok", institution_id=None,
                       institution_name=f"Bank {pid}", environment="sandbox", person_id=pid)
        db.upsert_account(tmp_db, item, {"account_id": acct, "name": "Checking", "type": "depository",
                                         "subtype": "checking", "balances": {"current": 100.0 * pid}})
        with db.connect(tmp_db) as conn:
            conn.execute(
                """INSERT INTO transactions (transaction_id, account_id, amount, date, name, pending,
                   pfc_primary, updated_at) VALUES (?, ?, ?, '2026-06-10', 'Grocer', 0, 'FOOD_AND_DRINK', ?)""",
                (f"t-{acct}", acct, amt, db.utcnow()))
            conn.commit()


def test_migration_moves_legacy_data_to_person_1(tmp_path):
    path = str(tmp_path / "legacy.db")
    with db.connect(path) as conn:  # a pre-profiles database
        conn.executescript(db.SCHEMA)
        conn.execute("INSERT INTO items (item_id, access_token, environment, created_at, updated_at) "
                     "VALUES ('i', 't', 'production', 'x', 'x')")
        conn.execute("INSERT INTO accounts (account_id, item_id, name, type) VALUES ('a', 'i', 'C', 'depository')")
        conn.execute("INSERT INTO budgets VALUES ('MEDICAL', 300, 'x', 'x')")
        conn.commit()
    db.init_db(path)
    db.init_db(path)  # idempotent
    with db.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == max(db.MIGRATIONS)
        assert [tuple(r) for r in conn.execute("SELECT id, name FROM people ORDER BY id")] == [(1, "User 1"), (2, "User 2")]
        assert conn.execute("SELECT person_id FROM items").fetchone()[0] == 1
        assert conn.execute("SELECT person_id FROM accounts").fetchone()[0] == 1
        assert tuple(conn.execute("SELECT person_id, category, monthly_limit FROM budgets").fetchone()) == (1, "MEDICAL", 300)


async def test_people_rename_and_conflict(client):
    r = await client.get("/people")
    assert [p["name"] for p in r.json()["people"]] == ["User 1", "User 2"]
    assert (await client.put("/people/2", json={"name": " Sam ", "color": "#123456"})).json()["name"] == "Sam"
    assert (await client.put("/people/2", json={"name": "user 1", "color": "#123456"})).status_code == 409
    assert (await client.put("/people/9", json={"name": "X", "color": "#123456"})).status_code == 404


async def test_reads_are_scoped_by_person(client, tmp_db):
    _seed_two(tmp_db)
    assert len((await client.get("/accounts")).json()["accounts"]) == 2
    accts = (await client.get("/accounts", params={"person": 2})).json()["accounts"]
    assert [(a["account_id"], a["person_id"]) for a in accts] == [("acct-c", 2)]
    txns = (await client.get("/transactions", params={"person": 1})).json()["transactions"]
    assert [t["transaction_id"] for t in txns] == ["t-acct-d"]
    assert (await client.get("/transactions", params={"person": 7})).status_code == 404
    net = (await client.get("/networth", params={"person": 2})).json()["series"]
    assert net[-1]["assets"] == 200.0
    assert (await client.get("/networth")).json()["series"][-1]["assets"] == 300.0


async def test_budgets_per_person_and_together(client, tmp_db):
    _seed_two(tmp_db)
    await client.put("/budgets/FOOD_AND_DRINK", params={"person": 1}, json={"monthly_limit": 100})
    await client.put("/budgets/FOOD_AND_DRINK", params={"person": 2}, json={"monthly_limit": 50})
    user2 = (await client.get("/budgets", params={"month": "2026-06", "person": 2})).json()["budgets"][0]
    assert (user2["monthly_limit"], user2["spent"]) == (50, 40.0)
    both = (await client.get("/budgets", params={"month": "2026-06"})).json()["budgets"][0]
    assert (both["monthly_limit"], both["spent"]) == (150, 65.0)
    assert {b["person_id"] for b in both["by_person"]} == {1, 2}


async def test_reassign_item_and_account(client, tmp_db):
    _seed_two(tmp_db)
    assert (await client.patch("/items/item-c/owner", json={"person_id": 1})).status_code == 200
    assert len((await client.get("/accounts", params={"person": 1})).json()["accounts"]) == 2
    items = {i["item_id"]: i["person_id"] for i in (await client.get("/items")).json()["items"]}
    assert items["item-c"] == 1
    # a single (e.g. joint) account can move on its own; re-syncs don't move it back
    await client.patch("/accounts/acct-c/owner", json={"person_id": 2})
    db.upsert_account(tmp_db, "item-c", {"account_id": "acct-c", "name": "Checking", "type": "depository",
                                         "balances": {"current": 1.0}})
    assert [a["account_id"] for a in (await client.get("/accounts", params={"person": 2})).json()["accounts"]] == ["acct-c"]
    assert (await client.patch("/accounts/nope/owner", json={"person_id": 1})).status_code == 404
    assert (await client.patch("/items/item-c/owner", json={"person_id": 5})).status_code == 404


async def test_recurring_scoped(client, tmp_db):
    _seed_two(tmp_db)
    with db.connect(tmp_db) as conn:
        conn.execute("""INSERT INTO recurring_streams (stream_id, source, account_id, merchant_name, frequency, updated_at)
                        VALUES ('s1', 'plaid', 'acct-c', 'Netflix', 'MONTHLY', 'x')""")
        conn.commit()
    assert [s["stream_id"] for s in (await client.get("/recurring", params={"person": 2})).json()["streams"]] == ["s1"]
    assert (await client.get("/recurring", params={"person": 1})).json()["streams"] == []
