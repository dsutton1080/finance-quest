"""Two-person household: person resolution, scoping, cross-person transfers."""
import importlib
import json
from pathlib import Path

import pytest

from finance_mcp import data
from src import db  # the API's db module (data.py puts api/ on sys.path)


def _seed(path: str) -> None:
    db.init_db(path)
    for pid, item, acct, bal in ((1, "i-d", "a-d", 1000.0), (2, "i-c", "a-c", 500.0)):
        db.insert_item(path, item_id=item, access_token="secret", institution_id=None,
                       institution_name=f"Bank{pid}", environment="sandbox", person_id=pid)
        db.upsert_account(path, item, {"account_id": acct, "name": "Checking", "mask": str(pid) * 4,
                                       "type": "depository", "subtype": "checking",
                                       "balances": {"current": bal, "available": bal}})
        db.save_sync_result(path, item, cursor="c", status="ok")
    rows = [  # User 1 sends User 2 $200 (an own-account style transfer), each buys groceries
        ("t1", "a-d", 200.0, "2026-09-05", "Transfer to User 2", "TRANSFER_OUT", "TRANSFER_OUT_ACCOUNT_TRANSFER"),
        ("t2", "a-c", -200.0, "2026-09-05", "Transfer from User 1", "TRANSFER_IN", "TRANSFER_IN_ACCOUNT_TRANSFER"),
        ("t3", "a-d", 50.0, "2026-09-07", "Grocer", "FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES"),
        ("t4", "a-c", 30.0, "2026-09-08", "Grocer", "FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES"),
    ]
    with db.connect(path) as conn:
        conn.executemany(
            """INSERT INTO transactions (transaction_id, account_id, amount, date, name, merchant_name,
               pending, pfc_primary, pfc_detailed, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, 'x')""",
            [(t, a, amt, d, n, n, p, det) for t, a, amt, d, n, p, det in rows])
        conn.execute("INSERT INTO budgets VALUES (1, 'FOOD_AND_DRINK', 100, 'x', 'x')")
        conn.execute("INSERT INTO budgets VALUES (2, 'FOOD_AND_DRINK', 60, 'x', 'x')")
        conn.commit()


@pytest.fixture
def tools(tmp_path, monkeypatch):
    path = str(tmp_path / "f.db")
    _seed(path)
    cfg = {"db_path": path, "ledger_path": str(tmp_path / "none.jsonl"), "ledger_owner_id": 1,
           "people": {"1": {"name": "User 1", "gross_annual_salary": 100000, "payroll_contributions":
                                [{"name": "401k", "paid_by": "you", "per_paycheck": 100}]}}}
    (tmp_path / "config.json").write_text(json.dumps(cfg))
    monkeypatch.setenv("FINANCE_MCP_CONFIG", str(tmp_path / "config.json"))
    from finance_mcp import tools as t
    return importlib.reload(t)


def test_resolve_person(tools):
    conn = data.connect(tools.CFG.db_path)
    assert data.resolve_person(conn, "user 2") == (2, "User 2")
    assert data.resolve_person(conn, "User 2's") == (2, "User 2")
    assert data.resolve_person(conn, None)[0] is None
    assert data.resolve_person(conn, "together")[0] is None
    with pytest.raises(ValueError, match="User 1, User 2"):
        data.resolve_person(conn, "Bob")


def test_diagnostics_and_search(tools):
    explanation = tools.explain_transaction("t1")
    assert explanation["flow_reason"]["code"] == "matched_transfer"
    assert explanation["flow_reason"]["detail"][0]["transaction_id"] == "t2"
    assert explanation["category"]["plaid_primary"] == "TRANSFER_OUT"
    assert "error" in tools.explain_transaction("missing")
    profile = tools.merchant_profile("GROCER")
    assert profile["count"] == 2 and profile["total"] == 80
    assert profile["categories"]["FOOD_AND_DRINK"]["count"] == 2
    assert tools.merchant_profile("missing")["note"]
    audit = tools.accuracy_audit("2026-09-01", "2026-09-30")
    assert audit["summary"]["large_unreviewed"]["count"] == 2  # rows under LARGE_UNREVIEWED are not flagged
    hits = tools.search_transactions(merchant="grocer", flow="spending", unreviewed_only=True)
    assert hits["match_count"] == 2
    assert {"transaction_id", "category_source", "business_source", "raw_name", "reviewed", "pfc_detailed"} <= hits["transactions"][0].keys()


def test_snapshot_scoped_with_owners(tools):
    both = tools.financial_snapshot()
    assert both["totals"]["checking_available"] == 1500.0
    assert set(both["totals_by_person"]) == {"User 1", "User 2"}
    user2 = tools.financial_snapshot(person="User 2")
    assert user2["person"] == "User 2" and user2["totals"]["checking_available"] == 500.0
    assert [a["owner"] for a in user2["accounts"]] == ["User 2"] and user2["totals_by_person"] is None


def test_cross_person_transfer_internal_only_together(tools):
    flows = {t["merchant"]: t["flow"] for t in tools.search_transactions(person="User 1")["transactions"]}
    assert flows["Transfer to User 2"] == "external_transfer_out"
    both = {t["merchant"]: t["flow"] for t in tools.search_transactions()["transactions"]}
    assert both["Transfer to User 2"] == both["Transfer from User 1"] == "internal"


def test_spending_budgets_and_split(tools):
    s = tools.spending_by_category("2026-09-01", "2026-09-30")
    assert s["total_spending"] == 80.0 and s["total_by_person"] == {"User 2": 30.0, "User 1": 50.0}
    assert tools.spending_by_category("2026-09-01", "2026-09-30", person="User 2")["total_spending"] == 30.0
    b = tools.budget_status("2026-09", person="User 2")["budgets"][0]
    assert (b["monthly_limit"], b["spent"]) == (60, 30.0)
    b = tools.budget_status("2026-09")["budgets"][0]
    assert (b["monthly_limit"], b["spent"]) == (160, 80.0)


def test_investing_never_borrows_partner_payroll(tools):
    assert tools.investing_and_saving(person="User 1")["payroll_totals"]["all_per_month"] == 200.0
    assert tools.investing_and_saving(person="User 2")["payroll_contributions"] == []
    assert set(tools.investing_and_saving()["by_person"]) == {"User 1", "User 2"}


def test_ledger_only_for_its_owner(tools):
    assert "only covers User 1" in tools.recent_activity(person="User 2")["note"]
    assert tools.recent_activity(person="User 1")["ledger_owner"] == "User 1"


def test_rename_keeps_payroll_and_ledger(tools):
    with db.connect(tools.CFG.db_path) as conn:
        conn.execute("UPDATE people SET name = 'Primary' WHERE id = 1")
        conn.commit()
    assert tools.investing_and_saving(person="Primary")["payroll_totals"]["all_per_month"] == 200.0
    assert tools.recent_activity(person="Primary")["ledger_owner"] == "Primary"
    assert "only covers Primary" in tools.recent_activity(person="User 2")["note"]
