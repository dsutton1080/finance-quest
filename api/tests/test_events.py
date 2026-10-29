"""Events: CRUD, tagging, totals, transaction filtering and pending→posted carry-over."""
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


@pytest.fixture
def seeded(tmp_db):
    db.insert_item(tmp_db, item_id="i", access_token="secret", institution_id=None,
                   institution_name="Test Bank", environment="sandbox")
    for aid, pid, business in [("mine", 1, 0), ("theirs", 2, 0), ("biz", 1, 1)]:
        db.upsert_account(tmp_db, "i", {"account_id": aid, "name": aid, "mask": "1234", "type": "credit",
                                        "subtype": "credit card", "balances": {"current": 0}})
        with db.connect(tmp_db) as c:
            c.execute("UPDATE accounts SET person_id=?, is_business=? WHERE account_id=?", (pid, business, aid))
            c.commit()
    rows = [
        ("flight", "mine", 400, "Delta", "TRAVEL", 0),
        ("hotel", "theirs", 600, "Marriott", "TRAVEL", 0),
        ("dinner", "mine", 80.55, "Steakhouse", "FOOD_AND_DRINK", 0),
        ("venmo-back", "mine", -150, "Venmo", "TRANSFER_IN", 0),
        ("biz-lunch", "biz", 45, "Cafe", "FOOD_AND_DRINK", 0),
        ("coffee-pending", "theirs", 6.25, "Starbucks", "FOOD_AND_DRINK", 1),
        ("unrelated", "mine", 20, "Grocer", "FOOD_AND_DRINK", 0),
    ]
    with db.connect(tmp_db) as c:
        c.executemany("""INSERT INTO transactions (transaction_id, account_id, amount, name, merchant_name, date,
                         pfc_primary, pending, updated_at) VALUES (?, ?, ?, ?, ?, '2026-09-14', ?, ?, 'x')""",
                      [(tid, a, amt, n, n, cat, p) for tid, a, amt, n, cat, p in rows])
        c.commit()
    return tmp_db


EVENT = {"name": "Denver trip", "emoji": "🏔️", "start_date": "2026-09-12", "end_date": "2026-09-16",
         "target_amount": 2000}


async def _make(client, seeded, tagged=("flight", "hotel", "dinner", "venmo-back", "biz-lunch", "coffee-pending")):
    r = await client.post("/events", json=EVENT)
    assert r.status_code == 201
    eid = r.json()["id"]
    r = await client.post(f"/events/{eid}/transactions", json={"add": list(tagged)})
    assert r.status_code == 200
    return eid


async def test_event_totals_net_reimbursements_and_exclude_pending(client, seeded):
    eid = await _make(client, seeded)
    e = (await client.get(f"/events/{eid}")).json()
    assert e["spent"] == 1125.55          # flight + hotel + dinner + business lunch
    assert e["reimbursed"] == 150
    assert e["net"] == 975.55
    assert e["pending"] == 6.25
    assert e["count"] == 6
    assert e["by_category"][0] == {"category": "TRAVEL", "label": "Travel", "amount": 1000.0}
    assert {p["person_id"]: p["amount"] for p in e["by_person"]} == {1: 375.55, 2: 600.0}
    listed = (await client.get("/events")).json()["events"]
    assert [x["net"] for x in listed] == [975.55]


async def test_settlement_includes_non_payers_by_default_and_can_exclude_them(client, seeded):
    eid = await _make(client, seeded, ("flight",))
    settlement = (await client.get(f"/events/{eid}")).json()["settlement"]
    assert [(p["name"], p["paid"], p["share"], p["included"]) for p in settlement["people"]] == [
        ("User 1", 400.0, 200.0, True),
        ("User 2", 0, 200.0, True),
    ]
    assert settlement["transfers"] == [{"from_person_id": 2, "to_person_id": 1, "amount": 200.0}]

    assert (await client.put(f"/events/{eid}/settlement-people", json={"people": [1]})).status_code == 200
    settlement = (await client.get(f"/events/{eid}")).json()["settlement"]
    assert [(p["name"], p["included"], p["share"]) for p in settlement["people"]] == [
        ("User 1", True, 400.0),
        ("User 2", False, 0),
    ]
    assert settlement["transfers"] == []


async def test_settlement_minimizes_transfers_for_three_people(client, seeded):
    with db.connect(seeded) as c:
        c.execute("INSERT INTO people (id, name, color, created_at) VALUES (3, 'Alex', '#123456', 'x')")
        c.commit()
    eid = await _make(client, seeded, ("flight",))
    settlement = (await client.get(f"/events/{eid}")).json()["settlement"]
    assert [(p["id"], p["share"]) for p in settlement["people"]] == [(1, 133.33), (2, 133.33), (3, 133.33)]
    assert settlement["transfers"] == [
        {"from_person_id": 2, "to_person_id": 1, "amount": 133.33},
        {"from_person_id": 3, "to_person_id": 1, "amount": 133.33},
    ]


async def test_transactions_filter_by_event_spans_books(client, seeded):
    eid = await _make(client, seeded)
    r = (await client.get(f"/transactions?event_id={eid}")).json()
    ids = {t["transaction_id"] for t in r["transactions"]}
    assert "biz-lunch" in ids and "unrelated" not in ids
    assert all(t["event_id"] == eid for t in r["transactions"])
    # Tagging candidates can include business charges too.
    personal = (await client.get("/transactions?start=2026-09-12&end=2026-09-16")).json()
    both = (await client.get("/transactions?start=2026-09-12&end=2026-09-16&any_books=true")).json()
    assert "biz-lunch" not in {t["transaction_id"] for t in personal["transactions"]}
    assert "biz-lunch" in {t["transaction_id"] for t in both["transactions"]}


async def test_tagging_moves_between_events_and_remove_only_own(client, seeded):
    first = await _make(client, seeded, ("flight",))
    second = (await client.post("/events", json={**EVENT, "name": "Second"})).json()["id"]
    await client.post(f"/events/{second}/transactions", json={"add": ["flight"]})
    # Removing from the old event must not untag it from the new one.
    await client.post(f"/events/{first}/transactions", json={"remove": ["flight"]})
    with db.connect(seeded) as c:
        assert c.execute("SELECT event_id FROM transactions WHERE transaction_id='flight'").fetchone()[0] == second


async def test_single_transaction_patch_and_delete_untags(client, seeded):
    eid = (await client.post("/events", json=EVENT)).json()["id"]
    assert (await client.patch("/transactions/dinner/event", json={"event_id": eid})).status_code == 200
    assert (await client.patch("/transactions/nope/event", json={"event_id": eid})).status_code == 404
    assert (await client.patch("/transactions/dinner/event", json={"event_id": 999})).status_code == 404
    assert (await client.delete(f"/events/{eid}")).status_code == 200
    with db.connect(seeded) as c:
        assert c.execute("SELECT event_id FROM transactions WHERE transaction_id='dinner'").fetchone()[0] is None


async def test_validation(client, seeded):
    assert (await client.post("/events", json={**EVENT, "end_date": "2026-09-01"})).status_code == 422
    assert (await client.post("/events", json={**EVENT, "name": ""})).status_code == 422
    assert (await client.post("/events", json={**EVENT, "name": "   "})).status_code == 422
    assert (await client.post("/events", json={**EVENT, "target_amount": 0})).status_code == 422
    eid = await _make(client, seeded, ())
    assert (await client.post(f"/events/{eid}/transactions", json={"add": ["ghost"]})).status_code == 404
    assert (await client.post(f"/events/{eid}/transactions",
                              json={"add": ["flight"], "remove": ["flight"]})).status_code == 422
    assert (await client.get("/events/999")).status_code == 404


async def test_update_event(client, seeded):
    eid = (await client.post("/events", json=EVENT)).json()["id"]
    r = await client.put(f"/events/{eid}", json={**EVENT, "name": "Denver!", "target_amount": None})
    assert r.status_code == 200
    e = (await client.get(f"/events/{eid}")).json()
    assert e["name"] == "Denver!" and e["target_amount"] is None


def test_sync_carries_category_and_event_when_pending_posts(seeded):
    from src.sync import _apply_changes
    with db.connect(seeded) as c:
        c.execute("INSERT INTO events (name, start_date, end_date, created_at, updated_at) "
                  "VALUES ('Trip', '2026-09-12', '2026-09-16', 'x', 'x')")
        c.execute("UPDATE transactions SET category_override='TRAVEL', event_id=1 "
                  "WHERE transaction_id='coffee-pending'")
        c.commit()
    posted = {"transaction_id": "coffee-posted", "account_id": "theirs", "amount": 6.25, "date": "2026-09-15",
              "name": "Starbucks", "pending_transaction_id": "coffee-pending"}
    _apply_changes(seeded, [posted], [], [])
    _apply_changes(seeded, [], [posted], [])   # a later modification keeps the edits
    with db.connect(seeded) as c:
        row = c.execute("SELECT category_override, event_id FROM transactions "
                        "WHERE transaction_id='coffee-posted'").fetchone()
        assert (row["category_override"], row["event_id"]) == ("TRAVEL", 1)
        assert c.execute("SELECT 1 FROM transactions WHERE transaction_id='coffee-pending'").fetchone() is None
