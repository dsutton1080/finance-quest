"""Business books: migrations, edits, filtering, equity movements and reports."""
import csv
import io
import sqlite3
from datetime import date

import httpx
import pytest
from src import db
from src.books import effective_business
from src.merchants import display_name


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
    for aid, pid, business, balance in [("personal", 1, 0, 100), ("partner", 2, 0, 200), ("business", 1, 1, 500)]:
        db.upsert_account(tmp_db, "i", {"account_id": aid, "name": aid, "mask": "1234", "type": "depository", "subtype": "checking", "balances": {"current": balance}})
        with db.connect(tmp_db) as c:
            c.execute("UPDATE accounts SET person_id=?, is_business=? WHERE account_id=?", (pid, business, aid))
            c.commit()
    rows = [
        ("personal-buy", "personal", 40, "Grocer", "FOOD_AND_DRINK", None),
        ("partner-buy", "partner", 60, "Grocer", "FOOD_AND_DRINK", None),
        ("income", "business", -1000, "Client", "INCOME", None),
        ("expense", "business", 100, "Supplies", "GENERAL_MERCHANDISE", None),
        ("refund", "business", -20, "Supplies", "GENERAL_MERCHANDISE", None),
        ("on-card", "partner", 30, "Software", "GENERAL_SERVICES", 1),
        ("not-business", "business", 10, "Personal purchase", "FOOD_AND_DRINK", 0),
        ("draw-out", "business", 200, "Owner draw", "TRANSFER_OUT", None),
        ("draw-in", "partner", -200, "Owner draw", "TRANSFER_IN", None),
        ("contribution-out", "personal", 50, "Contribution", "TRANSFER_OUT", None),
        ("contribution-in", "business", -50, "Contribution", "TRANSFER_IN", None),
    ]
    with db.connect(tmp_db) as c:
        c.executemany("INSERT INTO transactions (transaction_id, account_id, amount, name, merchant_name, date, pfc_primary, business_override, updated_at) VALUES (?, ?, ?, ?, ?, '2026-06-10', ?, ?, 'x')", [(tid, a, amt, n, n, cat, over) for tid,a,amt,n,cat,over in rows])
        c.execute("INSERT INTO transactions (transaction_id, account_id, amount, name, date, pfc_primary, pending, updated_at) VALUES ('pending', 'business', 900, 'Pending', '2026-06-10', 'GENERAL_SERVICES', 1, 'x')")
        c.execute("INSERT INTO budgets VALUES (1, 'FOOD_AND_DRINK', 300, 'x', 'x')")
        c.execute("INSERT INTO recurring_streams (stream_id, source, account_id, merchant_name, frequency, updated_at) VALUES ('personal-stream', 'plaid', 'personal', 'Grocer', 'MONTHLY', 'x'), ('business-stream', 'plaid', 'business', 'Supplies', 'MONTHLY', 'x'), ('override-stream', 'plaid', 'partner', 'Software', 'MONTHLY', 'x')")
        c.commit()
    db.save_sync_result(tmp_db, "i", cursor="x", status="ok")
    return tmp_db


def legacy_v2(path):
    with db.connect(path) as c:
        c.executescript(db.SCHEMA)
        c.commit()
        # Build exactly the pre-feature schema using the same atomic migrator.
        migrations = db.MIGRATIONS
        try:
            db.MIGRATIONS = {k:v for k,v in migrations.items() if k < 3}
            db.migrate(c)
        finally:
            db.MIGRATIONS = migrations
    db.insert_item(path, item_id="i", access_token="secret", institution_id=None, institution_name="Acme Bank", environment="sandbox")
    for aid,name,mask in [("b1","ACME BUS CHECKING","1111"),("b2","ACME BUS TOTAL SAV","2222"),("card","CREDIT CARD","4242"),("wrong","ACME BUS CHECKING","9999")]:
        db.upsert_account(path,"i",{"account_id":aid,"name":name,"mask":mask,"type":"depository"})


def test_migration_three_preserves_data_and_is_idempotent(tmp_path):
    path=str(tmp_path/'legacy.db'); legacy_v2(path)
    with db.connect(path) as c:
        before=[c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ('items','accounts','transactions')]
    db.init_db(path); db.init_db(path)
    with db.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == max(db.MIGRATIONS)
        assert before == [c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ('items','accounts','transactions')]
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        assert dict(c.execute('SELECT account_id,is_business FROM accounts')) == {'b1':1,'b2':1,'card':0,'wrong':0}
        assert c.execute("SELECT value FROM app_settings WHERE key='business_label'").fetchone()[0] == 'Business'


def test_migration_three_rolls_back_entire_step(tmp_path,monkeypatch):
    path=str(tmp_path/'legacy.db'); legacy_v2(path)
    monkeypatch.setitem(db.MIGRATIONS,3,db.MIGRATIONS[3]+'; INVALID SQL;')
    with db.connect(path) as c:
        with pytest.raises(sqlite3.OperationalError): db.migrate(c)
        assert c.execute('PRAGMA user_version').fetchone()[0] == 2
        assert 'is_business' not in [r['name'] for r in c.execute('PRAGMA table_info(accounts)')]
        assert not c.execute("SELECT name FROM sqlite_master WHERE name='business_rules'").fetchall()


@pytest.mark.parametrize('override,rule,account,result,source',[(None,None,0,False,'account'),(None,None,1,True,'account'),(None,0,1,False,'rule'),(None,1,0,True,'rule'),(0,1,1,False,'override'),(1,0,0,True,'override')])
def test_precedence(override,rule,account,result,source):
    assert effective_business(override,rule,account)==(result,source)


async def test_personal_exclusion_and_shared_business(client,seeded):
    ids=lambda r:{t['transaction_id'] for t in r.json()['transactions']}
    assert ids(await client.get('/transactions')) == {'personal-buy','partner-buy'}
    assert ids(await client.get('/transactions?person=1')) == {'personal-buy'}
    assert ids(await client.get('/transactions?person=2')) == {'partner-buy'}
    business=ids(await client.get('/transactions?books=business'))
    assert {'on-card','draw-out','contribution-in','income','expense','refund','pending'} == business
    assert ids(await client.get('/transactions?books=business&person=2')) == business
    assert {a['account_id'] for a in (await client.get('/accounts')).json()['accounts']}=={'personal','partner'}
    assert len((await client.get('/accounts?include_all=true')).json()['accounts'])==3
    assert [a['account_id'] for a in (await client.get('/accounts?books=business&person=2')).json()['accounts']]==['business']
    assert (await client.get('/networth')).json()['series'][-1]['net']==300
    assert (await client.get('/networth?books=business')).json()['series'][-1]['net']==500
    assert (await client.get('/budgets?month=2026-06')).json()['budgets'][0]['spent']==100
    assert (await client.get('/budgets?month=2026-06&books=business')).json()['budgets']==[]
    assert {r['stream_id'] for r in (await client.get('/recurring')).json()['streams']}=={'personal-stream'}
    assert {r['stream_id'] for r in (await client.get('/recurring?books=business')).json()['streams']}=={'business-stream','override-stream'}


async def test_category_spending_excludes_business(client,seeded):
    with db.connect(seeded) as c:
        c.execute('UPDATE transactions SET date=?',(db.local_today().isoformat(),)); c.commit()
    cats={r['code']:r['month_spend'] for r in (await client.get('/categories')).json()['categories']}
    assert cats['FOOD_AND_DRINK']==100 and cats['GENERAL_SERVICES']==0
    cats={r['code']:r['month_spend'] for r in (await client.get('/categories?books=business')).json()['categories']}
    assert cats['GENERAL_MERCHANDISE']==80 and cats['GENERAL_SERVICES']==30


async def test_pnl_and_csv_agree_including_refunds_and_owner_movements(client,seeded):
    p=(await client.get('/business/profit-and-loss?start=2026-06-01&end=2026-06-30')).json()
    assert (p['income'],p['expenses'],p['net_profit'],p['owner_draws'],p['owner_contributions'])==(1000,110,890,200,50)
    assert {r['category']:r['amount'] for r in p['expenses_by_category']}=={'GENERAL_MERCHANDISE':80,'GENERAL_SERVICES':30}
    assert 'transactions_synced_through' in p['data_freshness']
    r=await client.get('/business/tax-report.csv?start=2026-06-01&end=2026-06-30')
    assert r.status_code==200 and 'attachment' in r.headers['content-disposition']
    rows=list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows)==3 and sum(float(r['amount']) for r in rows)==110
    assert {r['owner/whose card'] for r in rows}=={'User 1','User 2'}
    assert {r['merchant'] for r in rows}=={'Supplies','Software'}


async def test_rule_override_and_clearing(client,seeded):
    assert (await client.patch('/transactions/personal-buy/business',json={'is_business':True,'apply_to_merchant':True})).status_code==200
    assert (await client.get('/transactions')).json()['transactions']==[]
    await client.patch('/transactions/partner-buy/business',json={'is_business':False})
    assert [t['transaction_id'] for t in (await client.get('/transactions')).json()['transactions']]==['partner-buy']
    await client.patch('/transactions/personal-buy/business',json={'is_business':None,'apply_to_merchant':True})
    assert len((await client.get('/transactions')).json()['transactions'])==2
    await client.patch('/accounts/personal/business',json={'is_business':True})
    db.upsert_account(seeded,'i',{'account_id':'personal','name':'personal','type':'depository'})
    with db.connect(seeded) as c:
        assert c.execute("SELECT is_business FROM accounts WHERE account_id='personal'").fetchone()[0]==1
        assert c.execute("SELECT business_override FROM transactions WHERE transaction_id='partner-buy'").fetchone()[0]==0


async def test_filter_before_pagination_and_category(client,seeded):
    rows=(await client.get('/transactions?books=business&category=GENERAL_MERCHANDISE&limit=1&offset=1')).json()['transactions']
    assert len(rows)==1 and rows[0]['effective_category']=='GENERAL_MERCHANDISE'
    assert (await client.get('/transactions?books=business&category=GENERAL_MERCHANDISE&limit=1&offset=2')).json()['transactions']==[]


async def test_shared_label_and_validation(client,seeded):
    assert (await client.put('/settings/business',json={'business_label':' Quest LLC '})).json()=={'business_label':'Quest LLC'}
    assert (await client.get('/settings')).json()['business_label']=='Quest LLC'
    assert (await client.put('/settings/business',json={'business_label':'   '})).status_code==422
    assert (await client.patch('/accounts/missing/business',json={'is_business':True})).status_code==404
    assert (await client.patch('/transactions/missing/business',json={'is_business':False})).status_code==404
    for path in ['/transactions?books=all','/business/profit-and-loss?start=bad&end=2026-06-30','/business/profit-and-loss?start=&end=2026-06-30','/business/tax-report.csv?start=20260601&end=2026-06-30','/business/tax-report.csv?start=2026-07-01&end=2026-06-30']:
        assert (await client.get(path)).status_code==422


async def test_csv_escapes_spreadsheet_formulas(client,seeded):
    with db.connect(seeded) as c:
        c.execute("UPDATE transactions SET merchant_name='=HYPERLINK(1)' WHERE transaction_id='expense'"); c.commit()
    r=await client.get('/business/tax-report.csv?start=2026-06-01&end=2026-06-30')
    rows=list(csv.DictReader(io.StringIO(r.text)))
    assert next(r['merchant'] for r in rows if r['amount']=='100.00').startswith("'=")


def test_sync_preserves_business_override_when_pending_posts(seeded):
    from src.sync import _apply_changes
    with db.connect(seeded) as c:
        c.execute("UPDATE transactions SET business_override=0 WHERE transaction_id='pending'"); c.commit()
    posted={'transaction_id':'posted','account_id':'business','amount':900,'date':'2026-06-11','name':'Settled','pending_transaction_id':'pending'}
    _apply_changes(seeded,[posted],[],[])
    _apply_changes(seeded,[],[posted],[])
    with db.connect(seeded) as c:
        assert c.execute("SELECT business_override FROM transactions WHERE transaction_id='posted'").fetchone()[0]==0
        assert c.execute("SELECT 1 FROM transactions WHERE transaction_id='pending'").fetchone() is None


async def test_recurring_owner_movements_are_business_only(client,seeded):
    with db.connect(seeded) as c:
        c.execute("INSERT INTO recurring_streams (stream_id,source,account_id,merchant_name,frequency,updated_at) VALUES ('draw-personal','heuristic','partner','Owner draw','MONTHLY','x'),('draw-business','heuristic','business','Owner draw','MONTHLY','x')")
        c.commit()
    personal={r['stream_id'] for r in (await client.get('/recurring')).json()['streams']}
    business={r['stream_id'] for r in (await client.get('/recurring?books=business')).json()['streams']}
    assert 'draw-personal' not in personal and 'draw-business' not in personal
    assert 'draw-business' in business and 'draw-personal' not in business


@pytest.mark.parametrize('business_payer,flow', [(True, 'owner_draw'), (False, 'owner_contribution')])
async def test_miscategorized_linked_card_payment(client, seeded, business_payer, flow):
    """The exact 1111→4343 Plaid category combination must not enter tax CSV."""
    debit, credit = ('business', 'partner') if business_payer else ('personal', 'business')
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET type='credit', mask='4343' WHERE account_id=?", (credit,))
        c.executemany("INSERT INTO transactions (transaction_id,account_id,amount,date,name,pfc_primary,pfc_detailed,updated_at) VALUES (?,?,?,'2026-10-01',?,?,?,'x')", [
            ('card-out', debit, 1532.18, 'Payment to Acme Bank card ending in 4343 10/01', 'LOAN_PAYMENTS', 'LOAN_PAYMENTS_CREDIT_CARD_PAYMENT'),
            ('card-in', credit, -1532.18, 'Payment Thank You-Mobile', 'LOAN_DISBURSEMENTS', 'LOAN_DISBURSEMENTS_OTHER_DISBURSEMENT'),
        ])
        c.commit()
    p=(await client.get('/business/profit-and-loss?start=2026-10-01&end=2026-10-31')).json()
    assert (p['income'], p['expenses'], p['net_profit']) == (0,0,0)
    assert p['owner_draws'] == (1532.18 if business_payer else 0)
    assert p['owner_contributions'] == (0 if business_payer else 1532.18)
    csv_response=await client.get('/business/tax-report.csv?start=2026-10-01&end=2026-10-31')
    assert list(csv.DictReader(io.StringIO(csv_response.text))) == []
    assert (await client.get('/transactions?start=2026-10-01&end=2026-10-31')).json()['transactions'] == []
    rows=(await client.get('/transactions?books=business&start=2026-10-01&end=2026-10-31')).json()['transactions']
    assert len(rows)==1 and rows[0]['flow']==flow


async def test_competing_card_payment_matches_are_range_independent(client, seeded):
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET type='credit' WHERE account_id='partner'")
        c.executemany("INSERT INTO transactions (transaction_id,account_id,amount,date,name,pfc_primary,pfc_detailed,updated_at) VALUES (?,?,?,?,'Payment','LOAN_PAYMENTS','LOAN_PAYMENTS_CREDIT_CARD_PAYMENT','x')", [
            ('dec-payment', 'personal', 100, '2025-12-27'),
            ('jan-credit', 'partner', -100, '2026-01-02'),
            ('jan-payment', 'business', 100, '2026-01-08'),
        ])
        c.commit()
    for start,end in [('2026-01-01','2026-12-31'),('2026-01-08','2026-01-08'),('2025-12-01','2026-01-31')]:
        p=(await client.get(f'/business/profit-and-loss?start={start}&end={end}')).json()
        # Other seeded June business activity is present only in the full-year query.
        assert p['expenses'] == (210 if end=='2026-12-31' else 100)
        assert p['owner_draws'] == (200 if end=='2026-12-31' else 0)
        response=await client.get(f'/business/tax-report.csv?start={start}&end={end}')
        rows=list(csv.DictReader(io.StringIO(response.text)))
        assert sum(float(r['amount']) for r in rows)==p['expenses']
        payment=next(r for r in rows if r['date']=='2026-01-08')
        assert float(payment['amount'])==100


async def test_recurring_designation_uses_latest_settled_charge_not_refund(client, seeded):
    with db.connect(seeded) as c:
        c.executemany("INSERT INTO transactions (transaction_id,account_id,amount,date,name,merchant_name,business_override,pending,updated_at) VALUES (?,'partner',?,?,'Software','Software',?,?,'x')", [
            ('later-refund', -30, '2026-06-12', None, 0),
            ('later-zero', 0, '2026-06-13', 0, 0),
            ('pending-charge', 30, '2026-06-14', 0, 1),
        ])
        c.commit()
    personal=(await client.get('/recurring')).json()['streams']
    business=(await client.get('/recurring?books=business')).json()['streams']
    assert 'override-stream' not in {r['stream_id'] for r in personal}
    stream=next(r for r in business if r['stream_id']=='override-stream')
    assert stream['business_provenance']=='override' and stream['effective_business']


@pytest.mark.parametrize('business_card', [False, True])
async def test_staging_unmatched_payment_and_refund_in_reports(client, seeded, business_card):
    import json
    from pathlib import Path
    fixtures = json.loads((Path(__file__).resolve().parents[2] / 'mcp/tests/fixtures/sample_card_credits.json').read_text())
    db.upsert_account(seeded, 'i', {'account_id': 'staging-card', 'name': 'Staging card',
                                   'type': 'credit', 'mask': '4242'})
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET is_business=?,person_id=2 WHERE account_id='staging-card'", (business_card,))
        for row in fixtures.values():
            c.execute("INSERT INTO transactions (transaction_id,account_id,date,amount,name,merchant_name,pfc_primary,pfc_detailed,updated_at) VALUES (?,'staging-card',?,?,?,?,?,?,'x')",
                      tuple(row[k] for k in ('transaction_id','date','amount','name','merchant_name','pfc_primary','pfc_detailed')))
        c.commit()
    query = '?start=2026-10-01&end=2026-10-31'
    report = (await client.get('/business/profit-and-loss' + query)).json()
    expected = -25.99 if business_card else 0
    assert (report['income'], report['expenses'], report['net_profit'], report['owner_draws'], report['owner_contributions']) == (0, expected, -expected, 0, 0)
    csv_rows = list(csv.DictReader(io.StringIO((await client.get('/business/tax-report.csv' + query)).text)))
    assert round(sum(float(row['amount']) for row in csv_rows), 2) == expected
    assert all(row['merchant'] == 'Walmart' for row in csv_rows)
    for person in ('', '&person=2'):
        budgets = (await client.get('/budgets?month=2026-10' + person)).json()
        total = sum(row['spent'] for row in budgets['budgets']) + budgets['unbudgeted_spend']
        assert round(total, 2) == (0 if business_card else -25.99)

async def test_local_month_defaults(client, monkeypatch):
    from datetime import datetime, timezone
    from finance_mcp import health
    moment = datetime(2026, 11, 1, 0, 30, tzinfo=timezone.utc)
    local = db.local_today(moment)
    assert local.isoformat() == '2026-10-31'
    monkeypatch.setattr(db, 'local_today', lambda: local)
    seen = []
    monkeypatch.setattr(health, 'data_health', lambda conn, cfg, month, *args: seen.append(month) or {})
    monkeypatch.setattr(health, 'cleanup_queue', lambda conn, cfg, month, *args: seen.append(month) or [])
    assert (await client.get('/data-health')).status_code == 200
    assert (await client.get('/cleanup-queue')).status_code == 200
    assert seen == ['2026-10', '2026-10']

async def test_other_refund_in_category_totals(client, seeded, monkeypatch):
    from datetime import date
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 30))
    with db.connect(seeded) as c:
        c.execute("INSERT INTO transactions (transaction_id, account_id, amount, name, date, pfc_primary, updated_at) VALUES ('reward', 'personal', -5, 'Reward', '2026-06-10', 'OTHER', 'x')")
        c.commit()
    cats = (await client.get('/categories?person=1')).json()['categories']
    flow = (await client.get('/flow?start=2026-06-01&end=2026-06-30&person=1')).json()
    assert next(x for x in cats if x['code'] == 'OTHER')['month_spend'] == -5
    assert sum(x['month_spend'] for x in cats) == flow['totals']['spending']

async def test_cleanup_queue_items_have_display_names(client, monkeypatch):
    from finance_mcp import health
    raw = 'Zelle Hard Post - Zelle Db Pat Lee Zelle Db Pat Lee Zelle Debit'
    monkeypatch.setattr(health, 'cleanup_queue', lambda *args: [{'merchant': raw, 'amount': 150}])
    items = (await client.get('/cleanup-queue?month=2026-10')).json()['items']
    assert items[0]['merchant'] == raw
    assert items[0]['display_name'] == display_name(raw)
    assert 'Hard Post' not in items[0]['display_name']
