from datetime import date

from src import db
from src.recurring import Stream, detect_streams, local_stream_id, upsert_streams

TODAY = date(2026, 6, 12)


def _seed_account(path):
    db.insert_item(path, item_id="item-1", access_token="tok",
                   institution_id="ins_1", institution_name="Test Bank", environment="sandbox")
    db.upsert_account(path, "item-1", {
        "account_id": "acct-1", "name": "Checking", "type": "depository",
        "subtype": "checking", "balances": {"current": 100.0},
    })


def _txn(d: str, amount: float, merchant: str = "Netflix", account: str = "acct-1", pending: int = 0):
    return {
        "account_id": account,
        "amount": amount,
        "date": d,
        "name": merchant,
        "merchant_name": merchant,
        "pending": pending,
        "pfc_primary": "ENTERTAINMENT",
        "pfc_detailed": "ENTERTAINMENT_STREAMING",
    }


def test_monthly_stream_detected():
    txns = [_txn("2026-03-05", 15.49), _txn("2026-04-05", 15.49), _txn("2026-05-05", 15.49)]
    streams = detect_streams(txns, TODAY)
    assert len(streams) == 1
    s = streams[0]
    assert s.frequency == "MONTHLY"
    assert s.next_due_date == "2026-06-04"  # last + round(median gap 30.5) = 30d
    assert s.is_active
    assert s.stream_id.startswith("local:")


def test_cadence_boundary_weekly_vs_unclassified():
    # 8-day gaps -> WEEKLY; 10-day gaps -> no cadence bucket
    weekly = [_txn("2026-05-01", 5.0), _txn("2026-05-09", 5.0), _txn("2026-05-17", 5.0)]
    assert detect_streams(weekly, TODAY)[0].frequency == "WEEKLY"
    odd = [_txn("2026-05-01", 5.0), _txn("2026-05-11", 5.0), _txn("2026-05-21", 5.0)]
    assert detect_streams(odd, TODAY) == []


def test_min_occurrences():
    two_monthly = [_txn("2026-04-05", 15.49), _txn("2026-05-05", 15.49)]
    assert detect_streams(two_monthly, TODAY) == []
    # annual accepts 2 occurrences
    annual = [_txn("2025-06-01", 99.0), _txn("2026-06-01", 99.0)]
    assert detect_streams(annual, TODAY)[0].frequency == "ANNUALLY"


def test_amount_tolerance_rejection():
    txns = [_txn("2026-03-05", 15.0), _txn("2026-04-05", 45.0), _txn("2026-05-05", 15.0)]
    assert detect_streams(txns, TODAY) == []


def test_small_amount_gets_3_dollar_floor():
    txns = [_txn("2026-03-05", 4.99), _txn("2026-04-05", 6.99), _txn("2026-05-05", 4.99)]
    # $2 swing is within the $3.00 floor even though it's >20% of median
    assert len(detect_streams(txns, TODAY)) == 1


def test_price_increase_flagged_after_upsert(tmp_db):
    _seed_account(tmp_db)
    txns = [_txn("2026-03-05", 15.49), _txn("2026-04-05", 15.49), _txn("2026-05-05", 17.99)]
    streams = detect_streams(txns, TODAY)
    assert len(streams) == 1
    assert streams[0].last_amount == 17.99
    assert streams[0].previous_amount == 15.49

    upsert_streams(tmp_db, streams)
    with db.connect(tmp_db) as conn:
        row = conn.execute("SELECT * FROM recurring_streams").fetchone()
    assert row["price_increased"] == 1
    assert row["price_increase_pct"] == 16.1


def test_inactive_when_stale():
    txns = [_txn("2025-11-05", 15.49), _txn("2025-12-05", 15.49), _txn("2026-01-05", 15.49)]
    s = detect_streams(txns, TODAY)[0]
    assert not s.is_active  # >2x median gap since last charge


def test_pending_and_inflows_excluded():
    txns = [
        _txn("2026-03-05", 15.49), _txn("2026-04-05", 15.49),
        _txn("2026-05-05", 15.49, pending=1),  # pending excluded -> only 2 left
    ]
    assert detect_streams(txns, TODAY) == []
    refunds = [_txn("2026-03-05", -15.49), _txn("2026-04-05", -15.49), _txn("2026-05-05", -15.49)]
    assert detect_streams(refunds, TODAY) == []


def test_skip_keys_dedupe_against_plaid_streams():
    txns = [_txn("2026-03-05", 15.49), _txn("2026-04-05", 15.49), _txn("2026-05-05", 15.49)]
    assert detect_streams(txns, TODAY, skip_keys={("acct-1", "netflix")}) == []


def test_outlier_gap_dropped_with_5_occurrences():
    # gaps 31, 28, 31, 45 — the single 45d outlier is dropped (>=4 occurrences)
    txns = [
        _txn("2026-01-05", 15.49), _txn("2026-02-05", 15.49),
        _txn("2026-03-05", 15.49), _txn("2026-04-05", 15.49),
        _txn("2026-05-20", 15.49),
    ]
    streams = detect_streams(txns, TODAY)
    assert len(streams) == 1
    assert streams[0].frequency == "MONTHLY"


def test_user_status_preserved_across_upserts(tmp_db):
    _seed_account(tmp_db)
    sid = local_stream_id("acct-1", "netflix", "MONTHLY")
    base = Stream(
        stream_id=sid, source="heuristic", account_id="acct-1", merchant_name="netflix",
        description="Netflix", pfc_primary="ENTERTAINMENT", pfc_detailed=None,
        frequency="MONTHLY", average_amount=15.49, last_amount=15.49, previous_amount=15.49,
        first_date="2026-03-05", last_date="2026-05-05", next_due_date="2026-06-05",
        is_active=True,
    )
    upsert_streams(tmp_db, [base])
    with db.connect(tmp_db) as conn:
        conn.execute("UPDATE recurring_streams SET user_status = 'ignored'")
        conn.commit()
    upsert_streams(tmp_db, [base])  # re-detection must not resurrect it
    with db.connect(tmp_db) as conn:
        row = conn.execute("SELECT user_status FROM recurring_streams").fetchone()
    assert row["user_status"] == "ignored"
