"""Both agent front ends share business defaults, classification, and P&L."""
import inspect
from datetime import datetime, timezone

import pytest
from finance_mcp import data
from src import db
from test_people import tools  # existing temporary DB/config fixture
from test_data import t, CFG


@pytest.fixture
def business_tools(tools):
    path=str(tools.CFG.db_path)
    db.upsert_account(path,'i-d',{'account_id':'business','name':'Business checking','type':'depository','subtype':'checking','balances':{'current':2000}})
    with db.connect(path) as c:
        c.execute("UPDATE accounts SET is_business=1 WHERE account_id='business'")
        c.executemany("INSERT INTO transactions (transaction_id,account_id,amount,date,name,merchant_name,pfc_primary,business_override,updated_at) VALUES (?,?,?,'2026-09-10',?,?,?,?, 'x')", [
            ('biz-income','business',-1000,'Customer','Customer','INCOME',None),
            ('biz-expense','business',100,'Materials','Materials','GENERAL_MERCHANDISE',None),
            ('biz-refund','business',-20,'Materials','Materials','GENERAL_MERCHANDISE',None),
            ('on-card','a-c',30,'Software','Software','GENERAL_SERVICES',1),
            ('draw-out','business',200,'Draw','Draw','TRANSFER_OUT',None),
            ('draw-in','a-c',-200,'Draw','Draw','TRANSFER_IN',None),
            ('con-out','a-d',50,'Contribution','Contribution','TRANSFER_OUT',None),
            ('con-in','business',-50,'Contribution','Contribution','TRANSFER_IN',None),
        ])
        c.execute("INSERT INTO recurring_streams (stream_id,source,account_id,merchant_name,frequency,last_amount,next_due_date,updated_at) VALUES ('b','plaid','business','Materials','MONTHLY',100,'2099-01-01','x'),('c','plaid','a-c','Software','MONTHLY',30,'2099-01-01','x')")
        c.commit()
    return tools


def test_every_tool_declares_books_and_person(business_tools):
    for fn in business_tools.TOOLS:
        params=inspect.signature(fn).parameters
        assert 'books' in params and 'person' in params
        assert params['books'].default == ('business' if fn.__name__=='business_profit_and_loss' else 'personal')


def test_personal_defaults_exclude_business_and_owner_legs(business_tools):
    tools=business_tools
    rows=tools.search_transactions()['transactions']
    assert {r['merchant'] for r in rows}=={'Transfer to User 2','Transfer from User 1','Grocer'}
    assert tools.financial_snapshot()['totals']['checking_available']==1500
    assert tools.spending_by_category('2026-09-01','2026-09-30')['total_spending']==80
    assert tools.recurring_bills()['bills']==[]
    assert tools.budget_status('2026-09')['budgets'][0]['spent']==80
    assert all(a['account']!='Business checking' for a in tools.financial_snapshot(person='User 2')['accounts'])


def test_business_shared_ignores_person_and_pnl_agrees(business_tools):
    tools=business_tools
    for person in (None,'User 1','User 2'):
        snapshot=tools.financial_snapshot(person=person,books='business')
        assert snapshot['totals']['checking_available']==2000
        assert snapshot['person']=='Shared business'
        txns=tools.search_transactions(person=person,books='business')['transactions']
        assert len(txns)==6 and {r['owner'] for r in txns}=={'User 1','User 2'}
        assert tools.spending_by_category('2026-09-01','2026-09-30',person=person,books='business')['total_spending']==110
        assert tools.recurring_bills(person=person,books='business')['monthly_total']==130
    p=tools.business_profit_and_loss('2026-09-01','2026-09-30')
    assert (p['income'],p['expenses'],p['net_profit'],p['owner_draws'],p['owner_contributions'])==(1000,110,890,200,50)
    assert tools.budget_status('2026-09',books='business')['budgets']==[]
    assert tools.investing_and_saving(books='business')['by_person']=={}
    assert tools.recent_activity(books='business')['rows']==[]
    assert tools.affordability_check(100,books='business')['books']=='business'
    assert tools.cashflow(books='business')['books']=='business'
    with pytest.raises(ValueError): tools.financial_snapshot(books='all')


def test_owner_match_padded_date_range_and_person_exclusion(business_tools):
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET date='2026-10-02' WHERE transaction_id='draw-in'")
        c.execute("UPDATE transactions SET date='2026-09-30' WHERE transaction_id='draw-out'")
        c.commit()
    p=tools.business_profit_and_loss('2026-09-30','2026-09-30')
    assert p['owner_draws']==200 and p['expenses']==p['income']==0
    assert tools.search_transactions(start='2026-10-01',end='2026-10-03',person='User 2')['transactions']==[]


def test_freshness_scoped_to_relevant_book(business_tools):
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE accounts SET balance_updated_at='2020-01-01T00:00:00+00:00' WHERE is_business=1")
        c.commit()
    with data.connect(tools.CFG.db_path) as c:
        now=datetime.now(timezone.utc)
        assert not data.freshness(c,now)['balances_stale']
        assert data.freshness(c,now,books='business')['balances_stale']


def test_split_card_owner_movements_only_cross_book_amount():
    # One personal checking payment split across one business card.
    txns=[t('out','2026-09-01',500,'LOAN_PAYMENTS',data.CARD_PAYMENT,acct='personal-check'),
          t('one','2026-09-01',-300,'LOAN_PAYMENTS',data.CARD_PAYMENT,kind='credit',acct='biz-card'),
          t('two','2026-09-01',-200,'LOAN_PAYMENTS',data.CARD_PAYMENT,kind='credit',acct='biz-card')]
    for x in txns: x['is_business']=x['account_id']=='biz-card'
    data.classify(txns,CFG)
    assert all(x['flow']=='owner_contribution' for x in txns)
    assert sum(x['owner_amount'] for x in txns if x['is_business'])==500


def test_merchant_rules_filter_recurring_and_preserve_override(business_tools):
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("INSERT INTO business_rules VALUES ('grocer',1,'x')")
        c.execute("UPDATE transactions SET business_override=0 WHERE transaction_id='t4'")
        c.commit()
    assert tools.spending_by_category('2026-09-01','2026-09-30')['total_spending']==30
    assert tools.spending_by_category('2026-09-01','2026-09-30',books='business')['total_spending']==160


def test_business_freshness_includes_personal_card_sync(business_tools):
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE sync_state SET last_sync_at='2020-01-01T00:00:00+00:00' WHERE item_id='i-c'")
        c.commit()
    p=tools.business_profit_and_loss('2026-09-01','2026-09-30')
    assert p['data_freshness']['transactions_synced_through']=='2020-01-01'
    assert any('Bank2' in w for w in p['data_freshness']['warnings'])


def test_email_ledger_withholds_business_and_unconfirmed_rows(business_tools):
    import json
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("INSERT INTO business_rules VALUES ('grocer',1,'x')")
        c.execute("UPDATE transactions SET business_override=0 WHERE transaction_id='t3'")
        c.commit()
    tools.CFG.ledger_path.write_text("\n".join(json.dumps(r) for r in [
        {"occurred_at":"2026-09-07T12:00:00+00:00","merchant_or_symbol":"Grocer","amount":50,"type":"purchase","issuer":"test"},
        {"occurred_at":"2026-09-10T12:00:00+00:00","merchant_or_symbol":"Materials","amount":100,"type":"purchase","issuer":"test"},
        {"occurred_at":"2026-09-10T12:00:00+00:00","merchant_or_symbol":"Unknown","amount":12,"type":"purchase","issuer":"test"},
        {"occurred_at":"2026-09-10T12:00:00+00:00","merchant_or_symbol":"Contribution","amount":50,"type":"transfer","issuer":"test"},
    ]))
    r=tools.recent_activity(days=365,include_rows=True)
    assert [x['merchant'] for x in r['rows']]==['Grocer']
    assert r['unverified_rows_withheld']==3
    assert 'bank-confirmed' in r['business_filter_note']


def test_recurring_owner_movements_do_not_become_personal_bills(business_tools):
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("INSERT INTO recurring_streams (stream_id,source,account_id,merchant_name,frequency,last_amount,next_due_date,updated_at) VALUES ('dp','heuristic','a-c','Draw','MONTHLY',-200,'2099-01-01','x'),('db','heuristic','business','Draw','MONTHLY',200,'2099-01-01','x')")
        c.commit()
    assert tools.recurring_bills()['bills']==[]
    report=tools.recurring_bills(books='business')
    assert report['monthly_total']==130
    rows=report['owner_movements']
    assert len([r for r in rows if r['merchant']=='Draw'])==1
    assert next(r['flow'] for r in rows if r['merchant']=='Draw')=='owner_draw'


@pytest.mark.parametrize('business_payer,business_card,flow', [(True, False, 'owner_draw'), (False, True, 'owner_contribution'), (False, False, 'internal'), (True, True, 'internal')])
def test_inconsistent_card_credit_category_on_both_legs(business_payer, business_card, flow):
    rows=[t('out','2026-10-01',1532.18,'LOAN_PAYMENTS',data.CARD_PAYMENT,
            name='Payment to Acme Bank card ending in 4343 10/01',acct='checking'),
          t('in','2026-10-01',-1532.18,'LOAN_DISBURSEMENTS','LOAN_DISBURSEMENTS_OTHER_DISBURSEMENT',
            kind='credit',name='Payment Thank You-Mobile',acct='card')]
    rows[0]['is_business']=business_payer
    rows[1].update(is_business=business_card,mask='4343')
    data.classify(rows,CFG)
    assert [r['flow'] for r in rows]==[flow,flow]
    if flow != 'internal':
        assert [r['owner_amount'] for r in rows]==[1532.18,1532.18]
    else:
        assert all('owner_flow' not in r for r in rows)


@pytest.mark.parametrize('change', ['refund','wrong-account','wrong-amount','outside-window','peer','not-card'])
def test_card_credit_requires_corroboration(change):
    rows=[t('out','2026-10-01',1532.18,'LOAN_PAYMENTS',data.CARD_PAYMENT,
            name='Payment to Acme Bank card ending in 4343 10/01',acct='checking'),
          t('in','2026-10-01',-1532.18,'LOAN_DISBURSEMENTS','LOAN_DISBURSEMENTS_OTHER_DISBURSEMENT',
            kind='credit',name='Payment Thank You-Mobile',acct='card')]
    rows[1]['mask']='4343'
    if change=='refund':
        rows[0]['name']='Card payment'
        rows[1]['name']='Merchant refund'
    elif change=='wrong-account': rows[1]['mask']='9999'
    elif change=='wrong-amount': rows[1]['amount']=-2000
    elif change=='outside-window': rows[1]['date']='2026-10-09'
    elif change=='peer': rows[1]['name']='Venmo Payment'
    elif change=='not-card': rows[1]['acct_kind']='depository'
    data.classify(rows,CFG)
    assert rows[0]['flow']=='card_payment_unlinked'
    # A real card payment stays internal even when no linked debit can pair.
    assert rows[1]['flow']==('spending' if change in ('refund','peer','not-card') else 'internal')


def test_miscategorized_split_card_credits():
    rows=[t('out','2026-10-01',500,'LOAN_PAYMENTS',data.CARD_PAYMENT,acct='business'),
          t('in1','2026-10-01',-300,'LOAN_DISBURSEMENTS',kind='credit',name='Payment received',acct='card'),
          t('in2','2026-10-02',-200,'LOAN_DISBURSEMENTS',kind='credit',name='Payment received',acct='card')]
    for r in rows: r['is_business']=r['account_id']=='business'
    data.classify(rows,CFG)
    assert all(r['flow']=='owner_draw' for r in rows)
    assert rows[0]['owner_amount']==500


def test_agent_competing_payment_matches_do_not_depend_on_range(business_tools):
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE accounts SET type='credit' WHERE account_id='a-c'")
        c.executemany("INSERT INTO transactions (transaction_id,account_id,amount,date,name,pfc_primary,pfc_detailed,updated_at) VALUES (?,?,?,?,'Payment','LOAN_PAYMENTS','LOAN_PAYMENTS_CREDIT_CARD_PAYMENT','x')", [
            ('dec-payment','a-d',100,'2025-12-27'),
            ('jan-credit','a-c',-100,'2026-01-02'),
            ('jan-payment','business',100,'2026-01-08'),
        ])
        c.commit()
    for start,end in [('2026-01-01','2026-01-31'),('2026-01-08','2026-01-08'),('2025-12-01','2026-01-31')]:
        p=tools.business_profit_and_loss(start,end)
        assert p['expenses']==100 and p['owner_draws']==0
        assert tools.spending_by_category(start,end,books='business')['total_spending']==100
        payment=next(t for t in tools.search_transactions(start=start,end=end,books='business')['transactions'] if t['date']=='2026-01-08')
        assert payment['flow']=='card_payment_unlinked'
        with data.connect(tools.CFG.db_path) as c:
            # Personal Together and each owner must also keep stable associations.
            for pid in (None,1,2):
                broad=data.load_classified(c,tools.CFG,'2025-12-01','2026-01-31',person_id=pid)
                narrow=data.load_classified(c,tools.CFG,'2026-01-02','2026-01-02',person_id=pid)
                assert [(r['transaction_id'],r['flow']) for r in narrow]==[(r['transaction_id'],r['flow']) for r in broad if r['date']=='2026-01-02']


def test_agent_recurring_refund_does_not_reset_override(business_tools):
    tools=business_tools
    with db.connect(str(tools.CFG.db_path)) as c:
        c.executemany("INSERT INTO transactions (transaction_id,account_id,amount,date,name,merchant_name,business_override,pending,updated_at) VALUES (?,'a-c',?,?,'Software','Software',?,?,'x')", [
            ('later-refund',-30,'2026-09-12',None,0),
            ('later-zero',0,'2026-09-13',0,0),
            ('pending-charge',30,'2026-09-14',0,1),
        ])
        c.commit()
    assert tools.recurring_bills()['bills']==[]
    assert tools.recurring_bills(books='business')['monthly_total']==130
    assert 'Software' in {r['merchant'] for r in tools.recurring_bills(books='business')['bills']}


@pytest.mark.parametrize('business_card', [False, True])
def test_agent_staging_unmatched_payment_and_refund(business_tools, business_card):
    import json
    from pathlib import Path
    tools = business_tools
    fixtures = json.loads((Path(__file__).parent / 'fixtures/sample_card_credits.json').read_text())
    path = str(tools.CFG.db_path)
    db.upsert_account(path, 'i-c', {'account_id': 'staging-card', 'name': 'Staging card', 'type': 'credit', 'mask': '4242'})
    with db.connect(path) as c:
        c.execute("UPDATE accounts SET is_business=?,person_id=2 WHERE account_id='staging-card'", (business_card,))
        for row in fixtures.values():
            c.execute("INSERT INTO transactions (transaction_id,account_id,date,amount,name,merchant_name,pfc_primary,pfc_detailed,updated_at) VALUES (?,'staging-card',?,?,?,?,?,?,'x')",
                      tuple(row[k] for k in ('transaction_id','date','amount','name','merchant_name','pfc_primary','pfc_detailed')))
        c.commit()
    start, end = '2026-10-01', '2026-10-31'
    report = tools.business_profit_and_loss(start, end)
    expected = -25.99 if business_card else 0
    assert (report['income'], report['expenses'], report['net_profit'], report['owner_draws'], report['owner_contributions']) == (0, expected, -expected, 0, 0)
    assert tools.spending_by_category(start, end, books='business')['total_spending'] == expected
    for person in (None, 'User 2'):
        assert tools.spending_by_category(start, end, person=person)['total_spending'] == (0 if business_card else -25.99)
