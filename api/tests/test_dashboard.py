"""Dashboard reports must agree with their source pages, never invent accounting."""
from datetime import date
import pytest
from src import db
from src.merchants import display_name
from test_business import client, seeded


@pytest.fixture(scope='module', autouse=True)
def load_modules_before_clock_patches():
    from src.elevate import modules
    modules()


@pytest.mark.parametrize('raw,expected', [
    ('Zelle Hard Post Zelle Db Pat Lee Zelle Debit', 'Zelle · Pat Lee'),
    ('ZELLE HARD POST - ZELLE DB PAT LEE ZELLE DB PAT LEE ZELLE DEBIT', 'Zelle · Pat Lee'),
    ('ZELLE HARD POST ZELLE CR PAT LEE ZELLE CREDIT', 'Zelle · Pat Lee'),
    ('Zelle Zelle Db Jane Doe Zelle Debit', 'Zelle · Jane Doe'),
    ('  ACME   Auto Parts ', 'ACME Auto Parts'),
    ('PAYMENT-THANK YOU', 'PAYMENT-THANK YOU'),
    ('Zelle Cafe', 'Zelle Cafe'),
    ('Cafe www store', 'Cafe www store'),
    ('zelle hard post zelle db pat lee zelle db pat lee zelle debit', 'Zelle · Pat Lee'),
    ('aaa insurance payment www aaa com', 'aaa insurance payment'),
    (None, 'Unknown merchant'),
])
def test_merchant_labels(raw, expected):
    assert display_name(raw) == expected


@pytest.mark.parametrize('scope', [{}, {'person':1}, {'person':2}, {'books':'business'}, {'books':'business','person':2}])
async def test_dashboard_source_agreement(client, seeded, monkeypatch, scope):
    monkeypatch.setattr(db, 'local_today', lambda:date(2026,6,26))
    result = (await client.get('/dashboard',params=scope)).json()
    assert not result['errors']
    data = result['sections']
    assert data['month']['current'] == (await client.get('/flow', params={**scope,'start':'2026-06-01','end':'2026-06-26'})).json()
    assert data['month']['prior'] == (await client.get('/flow',params={**scope,'start':'2026-05-01','end':'2026-05-26'})).json()
    net = (await client.get('/networth',params={**scope,'days':25})).json()
    assert data['hero']['net_worth'] == net['series'][-1]['net']
    assert data['hero']['comparable_change'] == net['comparable_change']
    assert data['hero']['comparable_series'] == net['comparable_series']
    accounts = (await client.get('/accounts',params=scope)).json()['accounts']
    assert data['accounts']['accounts'] == accounts
    assert data['hero']['cash_balance'] == sum(a['current_balance'] for a in accounts)
    assert all(bool(a['is_business']) == (scope.get('books') == 'business') for a in accounts)
    assert data['recent'] == (await client.get('/transactions',params={**scope,'limit':5})).json()
    assert data['goals'] == (await client.get('/goals',params=scope)).json()
    assert data['budgets'] == (await client.get('/budgets',params={**scope,'month':'2026-06'})).json()
    if scope.get('books') == 'business':
        assert data['hero']['profit'] == (await client.get('/business/profit-and-loss?start=2026-06-01&end=2026-06-26')).json()['net_profit']


async def test_upcoming_active_window_unknown_amounts_and_clean_names(client, seeded, monkeypatch):
    monkeypatch.setattr(db,'local_today',lambda:date(2026,6,26))
    with db.connect(seeded) as c:
        c.execute("UPDATE sync_state SET last_sync_at='2026-06-26T12:00:00+00:00'")
        c.execute("UPDATE recurring_streams SET is_active=1,last_date='2026-06-01',next_due_date='2026-06-27',last_amount=20,average_amount=20 WHERE stream_id='personal-stream'")
        c.execute("UPDATE recurring_streams SET merchant_name='Zelle Hard Post Zelle Db Pat Lee Zelle Debit' WHERE stream_id='personal-stream'")
        for identity, due, user, active, amount in [('last','2026-07-02','detected',1,30),('outside','2026-07-03','detected',1,40),('past','2026-06-25','detected',1,50),('ignored','2026-06-27','ignored',1,60),('inactive','2026-06-27','detected',0,70),('unknown','2026-06-28','detected',1,None)]:
            c.execute("INSERT INTO recurring_streams(stream_id,source,account_id,merchant_name,frequency,last_date,next_due_date,last_amount,user_status,is_active,updated_at) VALUES (?,'plaid','personal',?,'MONTHLY','2026-06-01',?,?,?,?, 'x')",(identity,identity,due,amount,user,active))
        c.commit()
    result = (await client.get('/dashboard?sections=upcoming&person=1')).json()
    assert not result['errors']
    upcoming = result['sections']['upcoming']
    streams = (await client.get('/recurring?person=1')).json()['streams']
    expected = [s for s in streams if s['is_active'] and s['status'] != 'possibly_cancelled' and s['user_status'] != 'ignored' and not (s.get('flow') or '').startswith('owner_') and '2026-06-26' <= (s['next_due_date'] or '') <= '2026-07-02']
    assert {s['stream_id'] for s in upcoming['streams']} == {s['stream_id'] for s in expected}
    assert {s['stream_id'] for s in upcoming['streams']} == {'personal-stream','last','unknown'}
    assert upcoming['total'] == 50 and upcoming['unestimated_count'] == 1
    assert upcoming['streams'][0]['display_name'] == 'Zelle · Pat Lee'
    # Original identity is retained for matching, editing and investigation.
    assert upcoming['streams'][0]['merchant_name'].startswith('Zelle Hard Post')


async def test_isolated_failure_retry_validation_and_business_person(client, seeded, monkeypatch):
    from src import main
    async def broken(*args, **kw): raise RuntimeError('private database details')
    monkeypatch.setattr(main, 'recurring_list', broken)
    result = (await client.get('/dashboard')).json()
    assert set(result['errors']) == {'upcoming'}
    assert 'private' not in result['errors']['upcoming']
    assert 'hero' in result['sections']
    assert (await client.get('/dashboard?sections=hero')).json()['errors'] == {}
    assert (await client.get('/dashboard?sections=bad')).status_code == 422
    assert (await client.get('/dashboard?sections=')).status_code == 422
    assert (await client.get('/dashboard?person=999')).status_code == 404
    # Business is shared and ignores person, just like its source reports.
    assert (await client.get('/dashboard?sections=accounts&person=999&books=business')).json()['errors'] == {}


async def test_hero_unknown_available_and_consistent_account_growth(client, seeded, monkeypatch):
    monkeypatch.setattr(db, 'local_today', lambda:date(2026,6,26))
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET available_balance=75 WHERE account_id='personal'")
        c.execute("INSERT INTO balance_snapshots(account_id,snapshot_date,current_balance,taken_at) VALUES ('personal','2026-06-01',80,'x'),('personal','2026-06-10',90,'x'),('partner','2026-06-10',200,'x')")
        c.commit()
    hero = (await client.get('/dashboard?sections=hero')).json()['sections']['hero']
    assert hero['net_worth'] == 300 and hero['comparable_change'] == 20
    assert hero['cash_balance'] == 300 and hero['cash_fallback_count'] == 0
    assert hero['comparable_account_count'] == 1 and hero['current_account_count'] == 2
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET current_balance=NULL,available_balance=NULL WHERE account_id='personal'")
        c.commit()
    hero = (await client.get('/dashboard?sections=hero&person=1')).json()['sections']['hero']
    assert hero['net_worth'] is None  # never present a historical snapshot as today's current balance
    assert hero['cash_balance'] is None and hero['missing_balance_count'] == 1


async def test_safe_to_spend_uses_classified_biweekly_income(client, seeded, monkeypatch):
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 15))
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET current_balance=500, available_balance=450 WHERE account_id='personal'")
        c.execute("UPDATE budgets SET monthly_limit=100 WHERE person_id=1")
        c.execute("UPDATE recurring_streams SET is_active=1,user_status='detected',next_due_date='2026-06-20',last_amount=25 WHERE account_id='personal'")
        c.executemany(
            """INSERT INTO transactions(transaction_id,account_id,amount,date,name,pfc_primary,pending,updated_at)
               VALUES (?,?,?,?,?,?,0,'x')""",
            [
                ('pay1', 'personal', -1000, '2026-06-12', 'Paycheck', 'INCOME'),
                ('pay2', 'personal', -1000, '2026-05-29', 'Paycheck', 'INCOME'),
                ('pay3', 'personal', -1000, '2026-05-15', 'Paycheck', 'INCOME'),
                ('pay4', 'personal', -1000, '2026-05-01', 'Paycheck', 'INCOME'),
                # These inflows must not alter the income cadence.
                ('pay-transfer', 'personal', -500, '2026-06-14', 'Transfer from savings', 'TRANSFER_IN'),
                ('pay-refund', 'personal', -50, '2026-06-13', 'Store refund', 'GENERAL_MERCHANDISE'),
            ],
        )
        c.commit()
    safe = (await client.get('/safe-to-spend?person=1')).json()
    assert safe['cash'] == 450
    assert safe['payday'] == '2026-06-26'
    assert not safe['fallback']
    assert safe['bills_total'] == 25
    budgets = (await client.get('/budgets?person=1&month=2026-06')).json()['budgets']
    assert all('projected_spend' in b and 'projected_exceed_date' in b for b in budgets)


async def test_safe_to_spend_excludes_savings_and_other_non_transactional_cash(client, seeded, monkeypatch):
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 15))
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET current_balance=500, available_balance=450 WHERE account_id='personal'")
        c.executemany(
            """INSERT INTO accounts(account_id,item_id,name,type,subtype,current_balance,available_balance,person_id,is_business)
               VALUES (?, 'i', ?, 'depository', ?, ?, ?, 1, 0)""",
            [
                ('savings', 'Savings', 'savings', 10000, 10000),
                ('money-market', 'Money market', 'money market', 20000, 20000),
                ('cd', 'CD', 'cd', 30000, 30000),
            ],
        )
        c.commit()
    safe = (await client.get('/safe-to-spend?person=1')).json()
    assert safe['cash'] == 450
    assert safe['spending_account_count'] == 1
    assert safe['has_checking_account']


async def test_safe_to_spend_identifies_a_scope_without_checking(client, seeded, monkeypatch):
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 15))
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET subtype='savings', current_balance=10000, available_balance=10000 WHERE account_id='personal'")
        c.commit()
    safe = (await client.get('/safe-to-spend?person=1')).json()
    assert safe['cash'] == 0
    assert safe['spending_account_count'] == 0
    assert not safe['has_checking_account']


async def test_safe_to_spend_falls_back_without_a_consistent_payday(client, seeded, monkeypatch):
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 15))
    with db.connect(seeded) as c:
        c.executemany(
            """INSERT INTO transactions(transaction_id,account_id,amount,date,name,pfc_primary,pending,updated_at)
               VALUES (?,?,?,?,?,?,0,'x')""",
            [
                ('fallback-income1', 'personal', -1000, '2026-06-10', 'Paycheck', 'INCOME'),
                ('fallback-income2', 'personal', -1000, '2026-05-01', 'Paycheck', 'INCOME'),
                ('fallback-transfer', 'personal', -500, '2026-06-14', 'Transfer from savings', 'TRANSFER_IN'),
                ('fallback-refund', 'personal', -50, '2026-06-13', 'Store refund', 'GENERAL_MERCHANDISE'),
            ],
        )
        c.commit()
    safe = (await client.get('/safe-to-spend?person=1')).json()
    assert safe['payday'] is None
    assert safe['fallback']
    assert safe['through'] == '2026-06-30'


async def test_networth_reports_missing_and_partial_snapshot_days(client, seeded, monkeypatch):
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 10))
    with db.connect(seeded) as c:
        c.execute("INSERT INTO balance_snapshots(account_id,snapshot_date,current_balance,taken_at) VALUES ('personal','2026-06-08',100,'x')")
        c.commit()
    quality = (await client.get('/networth?days=3')).json()['snapshot_quality']
    assert any(q['date'] == '2026-06-08' and q['kind'] == 'partial' for q in quality)
    assert any(q['kind'] == 'missing' for q in quality)


@pytest.mark.parametrize('today', [date(2026,1,1), date(2026,3,1), date(2028,2,29)])
async def test_calendar_month_boundaries(client, seeded, monkeypatch, today):
    monkeypatch.setattr(db, 'local_today', lambda:today)
    result=(await client.get('/dashboard?sections=hero,month')).json()
    assert not result['errors']
    month=result['sections']['month']
    assert month['current']['start'] == today.replace(day=1).isoformat()
    assert month['current']['end'] == today.isoformat()
    assert month['prior']['end'] < month['current']['start']
    if today.day == 1:
        assert result['sections']['hero']['comparable_change'] is None


@pytest.mark.parametrize('today,prior_end', [
    (date(2026, 10, 26), '2026-09-26'),
    (date(2026, 10, 31), '2026-09-30'),
    (date(2026, 3, 31), '2026-02-28'),
    (date(2028, 3, 30), '2028-02-29'),
    (date(2026, 2, 28), '2026-01-28'),
    (date(2026, 1, 1), '2025-12-01'),
])
async def test_month_to_date_clamps_to_prior_month(client, seeded, monkeypatch, today, prior_end):
    monkeypatch.setattr(db, 'local_today', lambda: today)
    data = (await client.get('/dashboard?sections=month')).json()['sections']['month']
    assert data['prior']['start'] == prior_end[:8] + '01'
    assert data['prior']['end'] == prior_end
    assert data['current']['end'] == today.isoformat()


@pytest.mark.parametrize('scope', [{'person': 1}, {'person': 2}, {}, {'books': 'business', 'person': 2}])
async def test_comparison_excludes_later_charges_and_uses_flow_classification(client, seeded, monkeypatch, scope):
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 26))
    with db.connect(seeded) as c:
        # Clone business and personal charges (including owner movements and
        # refunds) into the comparable period and after its cutoff.
        columns = [r['name'] for r in c.execute('PRAGMA table_info(transactions)')]
        expressions = ["transaction_id || '-prior'" if col == 'transaction_id' else
                       "'2026-05-26'" if col == 'date' else col for col in columns]
        c.execute(f"INSERT INTO transactions({','.join(columns)}) SELECT {','.join(expressions)} FROM transactions")
        expressions = ["transaction_id || '-later'" if col == 'transaction_id' else
                       "'2026-05-27'" if col == 'date' else
                       'amount * 10' if col == 'amount' else col for col in columns]
        c.execute(f"INSERT INTO transactions({','.join(columns)}) SELECT {','.join(expressions)} FROM transactions WHERE date='2026-06-10'")
        c.commit()
    month = (await client.get('/dashboard', params={**scope, 'sections': 'month'})).json()['sections']['month']
    prior = (await client.get('/flow', params={**scope, 'start': '2026-05-01', 'end': '2026-05-26'})).json()
    assert month['prior'] == prior
    assert month['prior']['totals'] == month['current']['totals']
    if scope.get('books') == 'business':
        assert prior['totals']['spending'] == 110
        assert prior['totals']['income'] == 1000
        assert prior['totals']['owner_draws'] == 200


async def test_cash_fallback_zero_unknown_and_scope(client, seeded):
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET current_balance=NULL, available_balance=75 WHERE account_id='personal'")
        c.execute("UPDATE accounts SET current_balance=0, available_balance=99 WHERE account_id='partner'")
        c.execute("UPDATE accounts SET current_balance=NULL, available_balance=NULL WHERE account_id='business'")
        c.commit()
    for query, expected in [('person=1', 75), ('person=2', 0), ('', 75), ('books=business&person=2', None)]:
        sections = (await client.get('/dashboard?' + query)).json()['sections']
        accounts = sections['accounts']['accounts']
        balances = [a['current_balance'] if a['current_balance'] is not None else a['available_balance'] for a in accounts if a['type']=='depository']
        assert sections['hero']['cash_balance'] == expected
        assert sections['hero']['cash_balance'] == (sum(b for b in balances if b is not None) if any(b is not None for b in balances) else None)
        assert sections['hero']['cash_fallback_count'] == int(expected == 75)


async def test_bill_labels_match_recurring_and_keep_identity(client, seeded, monkeypatch):
    monkeypatch.setattr(db, 'local_today', lambda: date(2026, 6, 26))
    with db.connect(seeded) as c:
        c.execute("UPDATE sync_state SET last_sync_at='2026-06-26T12:00:00+00:00'")
        c.execute("UPDATE recurring_streams SET is_active=1, merchant_name='amazon prime', description='AMAZON PRIME', first_date='2026-01-01', last_date='2026-06-25', next_due_date='2026-06-27' WHERE stream_id='personal-stream'")
        for tid, account, name, merchant, pending, date_ in [
            ('valid', 'personal', 'AMAZON PRIME', 'Amazon Prime', 0, '2026-06-25'),
            ('other-account', 'partner', 'AMAZON PRIME', 'Wrong account', 0, '2026-06-25'),
            ('pending', 'personal', 'AMAZON PRIME', 'Wrong pending', 1, '2026-06-25'),
            ('newer', 'personal', 'AMAZON PRIME', 'Wrong later', 0, '2026-06-26'),
        ]:
            c.execute("INSERT INTO transactions(transaction_id,account_id,amount,date,name,merchant_name,pending,updated_at) VALUES (?,?,20,?,?,?,?, 'x')", ('label-' + tid,account,date_,name,merchant,pending))
        c.commit()
    recurring = (await client.get('/recurring?person=1')).json()['streams'][0]
    upcoming = (await client.get('/dashboard?person=1&sections=upcoming')).json()['sections']['upcoming']['streams'][0]
    assert recurring['display_name'] == upcoming['display_name'] == 'Amazon Prime'
    assert recurring['merchant_name'] == upcoming['merchant_name'] == 'amazon prime'
