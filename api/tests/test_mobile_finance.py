"""Recurring signals/estimates and honest net-worth history windows."""
from dataclasses import replace
from datetime import date, timedelta

import httpx
import pytest
from src import db, networth, recurring
from test_recurring import _seed_account, _txn, TODAY


@pytest.mark.parametrize("amounts,primary,detailed,frequency,expected", [
    ([15.49, 15.49, 17.99], "ENTERTAINMENT", None, "MONTHLY", True),
    ([61.20, 57, 60], "TRANSFER_OUT", "TRANSFER_OUT_ACCOUNT_TRANSFER", "WEEKLY", False),
    ([23.40, 47, 1.42, 69], "PERSONAL_CARE", None, "UNKNOWN", False),
    ([118.40, 97.65, 131.2], "RENT_AND_UTILITIES", "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY", "MONTHLY", False),
    ([9.87, 9.87, 13.40], "BANK_FEES", "BANK_FEES_INTEREST_CHARGE", "MONTHLY", False),
    ([198.4, 198.4, 203.75], "TRANSFER_OUT", None, "MONTHLY", False),
    ([15.49, 15.49, 15.8], "ENTERTAINMENT", None, "MONTHLY", False),
    ([10, 12, 14], "ENTERTAINMENT", None, "MONTHLY", False),
    ([10, 10, -12], "ENTERTAINMENT", None, "MONTHLY", False),
    ([0, 0, 12], "ENTERTAINMENT", None, "MONTHLY", False),
    ([10, 12], "ENTERTAINMENT", None, "MONTHLY", False),
])
def test_price_claim_requires_stable_settled_baseline(amounts, primary, detailed, frequency, expected):
    flag, pct = recurring._price_flags(amounts[-1], amounts[-2], amounts, primary, detailed, frequency)
    assert flag is expected
    assert (pct is not None) is expected


@pytest.mark.parametrize("frequency,amount,expected", [
    ("WEEKLY", 12, 52), ("BIWEEKLY", 12, 26), ("SEMI_MONTHLY", 12, 24),
    ("MONTHLY", 12, 12), ("QUARTERLY", 12, 4), ("SEMI_ANNUALLY", 12, 2),
    ("ANNUALLY", 12, 1), ("UNKNOWN", 12, None), ("MONTHLY", -12, None),
    ("MONTHLY", 0, None),
])
def test_monthly_equivalents(frequency, amount, expected):
    assert recurring.monthly_equivalent({"frequency": frequency, "last_amount": amount}) == expected


def test_monthly_fallback_and_owner_exclusion():
    assert recurring.monthly_equivalent({"frequency": "ANNUALLY", "last_amount": None, "average_amount": 120}) == 10
    assert recurring.monthly_equivalent({"frequency": "MONTHLY", "last_amount": 120, "flow": "owner_draw"}) is None


def _charges(path, amounts, pending=()):
    with db.connect(path) as c:
        c.executemany("""INSERT INTO transactions (transaction_id, account_id, amount,
            name, merchant_name, date, pending, updated_at) VALUES (?, 'acct-1', ?,
            'Netflix', 'Netflix', ?, ?, 'test')""", [
                (str(i), a, f"2026-{i+3:02d}-05", int(i in pending)) for i, a in enumerate(amounts)])
        c.commit()


def _stream():
    return recurring.detect_streams([_txn("2026-03-05", 15.49), _txn("2026-04-05", 15.49), _txn("2026-05-05", 17.99)], TODAY)[0]


def test_price_reads_repair_old_flags_without_writes(tmp_db):
    _seed_account(tmp_db)
    _charges(tmp_db, [15.49, 15.49, 17.99, -17.99], pending=(3,))
    recurring.upsert_streams(tmp_db, [_stream()])
    with db.connect(tmp_db) as c:
        c.execute("UPDATE recurring_streams SET price_increased=0, price_increase_pct=NULL")
        c.commit()
        row = dict(c.execute("SELECT * FROM recurring_streams").fetchone())
        assert recurring.price_state(c, row) == {"price_increased": 1, "price_increase_pct": 16.1, "previous_amount": 15.49}
        assert c.execute("SELECT price_increased FROM recurring_streams").fetchone()[0] == 0
        row["last_date"] = "2026-06-05"  # a pending/refund cannot corroborate a price
        assert recurring.price_state(c, row)["price_increased"] == 0


def test_plaid_previous_skips_refund_and_pending(tmp_db):
    _seed_account(tmp_db)
    _charges(tmp_db, [15.49, 15.49, -15.49, 17.99, 99], pending=(4,))
    response = {"outflow_streams": [{"stream_id": "p", "merchant_name": "Netflix", "frequency": "MONTHLY",
        "last_amount": {"amount": 17.99}, "transaction_ids": [str(i) for i in range(5)]}]}
    stream = recurring.plaid_streams(response, tmp_db)[0]
    assert stream.previous_amount == 15.49
    assert stream.charge_amounts == [15.49, 15.49, 17.99]
    response["outflow_streams"][0]["last_amount"]["amount"] = 99
    assert recurring.plaid_streams(response, tmp_db)[0].previous_amount is None


@pytest.fixture
async def client(tmp_db, monkeypatch):
    from src.config import get_settings
    monkeypatch.setattr(get_settings(), "db_path", tmp_db)
    from src.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def test_recurring_summary_dedupe_status_actions_and_flags(client, tmp_db):
    _seed_account(tmp_db)
    _charges(tmp_db, [15.49, 15.49, 17.99])
    base = replace(_stream(), source="plaid", stream_id="plaid")
    recurring.upsert_streams(tmp_db, [base, _stream(),
        replace(base, stream_id="annual", merchant_name="Annual", frequency="ANNUALLY", last_amount=120),
        replace(base, stream_id="weekly", merchant_name="Weekly", frequency="WEEKLY", last_amount=12),
        replace(base, stream_id="unknown", merchant_name="Unknown", frequency="UNKNOWN", last_amount=50),
        replace(base, stream_id="inactive", merchant_name="Inactive", is_active=False, last_amount=1000)])
    result = (await client.get('/recurring')).json()
    assert len(result['streams']) == 5  # suppress old heuristic copy
    assert result['summary'] == {"monthly_equivalent": 79.99, "active_count": 4, "unestimated_count": 1}
    assert next(r for r in result['streams'] if r['stream_id'] == 'plaid')['price_increased'] == 1
    assert (await client.post('/recurring/plaid/confirm')).json()['user_status'] == 'confirmed'
    await client.post('/recurring/plaid/ignore')
    ignored = (await client.get('/recurring')).json()
    assert all(r['stream_id'] not in {'plaid', _stream().stream_id} for r in ignored['streams'])
    assert ignored['summary']['monthly_equivalent'] == 62
    assert len((await client.get('/recurring?include_ignored=true')).json()['streams']) == 5
    await client.post('/recurring/plaid/confirm')
    assert (await client.get('/recurring')).json()['summary']['monthly_equivalent'] == 79.99


def _snapshot(path, account, day, amount):
    with db.connect(path) as c:
        c.execute("INSERT INTO balance_snapshots(account_id,snapshot_date,current_balance,taken_at) VALUES (?,?,?,'test')", (account, day.isoformat(), amount))
        c.commit()


async def test_networth_windows_coverage_scoping_and_zero_live_balance(client, tmp_db):
    _seed_account(tmp_db)
    today = db.local_today()
    for days in [10, 60, 200, 500, -1]:
        _snapshot(tmp_db, 'acct-1', today - timedelta(days=days), 100 + days)
    for window, included in [(30, [10]), (90, [10, 60]), (365, [10, 60, 200])]:
        response = (await client.get(f'/networth?days={window}&person=1')).json()
        assert {r['date'] for r in response['series']} == {today.isoformat(), *((today-timedelta(days=d)).isoformat() for d in included)}
        assert response['history_start'] == (today-timedelta(days=500)).isoformat()
        assert response['window_start'] == (today-timedelta(days=window)).isoformat()
        assert response['as_of'] == today.isoformat()
    empty = (await client.get('/networth?books=business&person=1')).json()
    assert empty['series'] == [] and empty['history_start'] is None
    with db.connect(tmp_db) as c:
        c.execute("UPDATE accounts SET current_balance=0")
        c.commit()
    assert networth.series(tmp_db, 30)[-1] == {"date": today.isoformat(), "assets": 0, "liabilities": 0, "net": 0}
    with db.connect(tmp_db) as c:
        c.execute("UPDATE accounts SET hidden=1")
        c.commit()
    assert networth.coverage(tmp_db, 30)['history_start'] is None
    assert networth.series(tmp_db, 30) == []


def test_networth_range_boundary_and_business_coverage(tmp_db):
    _seed_account(tmp_db)
    today = db.local_today()
    _snapshot(tmp_db, 'acct-1', today-timedelta(days=30), 50)
    _snapshot(tmp_db, 'acct-1', today-timedelta(days=31), 45)
    with db.connect(tmp_db) as c:
        c.execute('UPDATE accounts SET is_business=1,person_id=2')
        c.commit()
    assert networth.series(tmp_db, 30, person_id=1) == []
    points = networth.series(tmp_db, 30, person_id=1, books='business')
    assert len(points) == 2 and points[0]['assets'] == 50
    assert networth.coverage(tmp_db, 30, person_id=1, books='business')['history_start'] == (today-timedelta(days=31)).isoformat()


async def test_recurring_descriptor_aliases_are_not_double_counted(client, tmp_db):
    _seed_account(tmp_db)
    base = replace(_stream(), source='plaid', stream_id='bank',
                   merchant_name='acme mortgage ach pmt', description='ACME-MORTGAGE ACH PMT',
                   last_amount=2987.40)
    local = replace(base, source='heuristic', stream_id='local', merchant_name='acme home loan servicing')
    recurring.upsert_streams(tmp_db, [base, local])
    r = (await client.get('/recurring')).json()
    assert [s['stream_id'] for s in r['streams']] == ['bank']
    assert r['summary']['monthly_equivalent'] == 2987.40


async def test_api_and_agent_agree_on_overdue_ignored_and_fractional_bills(client, tmp_db):
    from finance_mcp import data
    _seed_account(tmp_db)
    base = replace(_stream(), source='plaid', stream_id='overdue', next_due_date='2020-01-01')
    recurring.upsert_streams(tmp_db, [base,
        replace(base, stream_id='annual1', merchant_name='one', frequency='ANNUALLY', last_amount=10, next_due_date='2099-01-01'),
        replace(base, stream_id='annual2', merchant_name='two', frequency='ANNUALLY', last_amount=10, next_due_date='2099-01-01')])
    db.save_sync_result(tmp_db, 'item-1', cursor='x', status='ok')
    r = (await client.get('/recurring')).json()
    assert r['summary'] == {'monthly_equivalent': 1.67, 'active_count': 2, 'unestimated_count': 0}
    assert next(s for s in r['streams'] if s['stream_id']=='overdue')['status']=='possibly_cancelled'
    with data.connect(tmp_db) as c:
        rows=data.recurring(c, data.Config(db_path=tmp_db, ledger_path=None))
    assert round(sum(data.recurring_monthly_amount(s) for s in rows if s['status']!='possibly_cancelled'),2)==r['summary']['monthly_equivalent']
