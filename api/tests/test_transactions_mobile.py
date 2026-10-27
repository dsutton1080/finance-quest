"""The mobile feed must agree with Flow independently of filters and pages."""
import json

import pytest
from src import db
from test_business import client, seeded


@pytest.mark.parametrize('scope', [{}, {'person':1}, {'person':2}, {'books':'business'}, {'books':'business','person':2}])
async def test_summary_matches_flow_over_whole_set(client, seeded, scope):
    query={'start':'2026-06-01','end':'2026-06-30',**scope}
    flow=(await client.get('/flow',params=query)).json()
    feed=(await client.get('/transactions',params={**query,'limit':1})).json()
    assert feed['summary']['spent']==flow['totals']['spending']
    assert feed['summary']['income']==flow['totals']['income']
    assert feed['summary']['count']>=len(feed['transactions'])
    assert feed['has_more']==(feed['summary']['count']>1)
    assert bool(feed['next_cursor'])==feed['has_more']
    if scope.get('books')=='business':
        assert feed['summary']['pending_count']==1
        assert feed['summary']['spent']==110  # excludes pending 900 and equity


async def test_card_label_and_flow_stable_across_ranges_and_pages(client, seeded):
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET type='credit' WHERE account_id='partner'")
        c.execute("INSERT INTO transactions(transaction_id,account_id,amount,name,date,pfc_primary,pfc_detailed,updated_at) VALUES ('debit','personal',588.30,'Card payment','2026-05-31','LOAN_PAYMENTS','LOAN_PAYMENTS_CREDIT_CARD_PAYMENT','x'),('credit','partner',-588.30,'PAYMENT-THANK YOU','2026-06-03','LOAN_DISBURSEMENTS',NULL,'x')")
        c.commit()
    full=(await client.get('/transactions',params={'limit':500})).json()
    credit=next(t for t in full['transactions'] if t['transaction_id']=='credit')
    assert credit['flow']=='internal' and credit['display_label']=='Card payment'
    small=(await client.get('/transactions',params={'start':'2026-06-03','end':'2026-06-03','limit':1})).json()
    assert small['transactions'][0]['flow']==credit['flow']
    assert small['summary']['income']==small['summary']['spent']==0
    assert (await client.get('/transactions',params={'flows':'income','search':'PAYMENT'})).json()['summary']['count']==0


async def test_combinable_filters_resolve_categories_and_ignore_pending_totals(client, seeded):
    with db.connect(seeded) as c:
        c.execute("UPDATE transactions SET category_override='TRAVEL' WHERE transaction_id='personal-buy'")
        c.execute("INSERT INTO transactions(transaction_id,account_id,amount,name,date,pending,updated_at) VALUES ('unknown','personal',12.34,'Unknown','2026-06-11',1,'x'),('salary','personal',-100,'Payroll','2026-06-12',0,'x'),('refund','personal',-5.12,'Grocer refund','2026-06-12',0,'x')".replace("('refund'", "('refund-new'"))
        c.execute("UPDATE transactions SET pfc_primary='INCOME' WHERE transaction_id='salary'")
        c.execute("UPDATE transactions SET pfc_primary='FOOD_AND_DRINK' WHERE transaction_id='refund-new'")
        c.commit()
    q={'person':1,'account_id':'personal','start':'2026-06-01','end':'2026-06-30'}
    filtered=(await client.get('/transactions',params={**q,'search':'Grocer','category':'TRAVEL'})).json()
    assert filtered['summary']=={'count':1,'spent':40,'income':0,'pending_count':0}
    assert filtered['transactions'][0]['display_label']=='Travel'
    pending=(await client.get('/transactions',params={**q,'pending':'true','uncategorized':'true'})).json()
    assert pending['summary']=={'count':1,'spent':0,'income':0,'pending_count':1}
    assert pending['transactions'][0]['flow']=='spending'
    assert pending['days']=={'2026-06-11':0}
    inc=(await client.get('/transactions',params={**q,'flows':'income'})).json()
    assert inc['summary']['income']==100 and inc['summary']['count']==1
    total=(await client.get('/transactions',params=q)).json()
    assert total['summary']['spent']==34.88
    assert total['days']['2026-06-12']==105.12


async def test_cursor_has_stable_ties_and_new_rows_do_not_shift_pages(client, seeded):
    for scope in ({},{'person':1},{'books':'business'}):
        first=(await client.get('/transactions',params={**scope,'limit':1})).json()
        expected=(await client.get('/transactions',params={**scope,'limit':500})).json()['transactions']
        cursor=first['next_cursor']; rows=first['transactions'][:]
        # A newer sync between page loads cannot duplicate the previous tail.
        with db.connect(seeded) as c:
            c.execute("INSERT OR IGNORE INTO transactions(transaction_id,account_id,amount,name,date,pfc_primary,updated_at) VALUES ('newer','personal',1,'Newer','2026-07-01','FOOD_AND_DRINK','x')")
            c.commit()
        while cursor:
            page=(await client.get('/transactions',params={**scope,'limit':1,'cursor':cursor})).json()
            rows+=page['transactions'];cursor=page['next_cursor']
        assert [r['transaction_id'] for r in rows]==[r['transaction_id'] for r in expected]
        assert len(rows)==len({r['transaction_id'] for r in rows})
        with db.connect(seeded) as c:
            c.execute("DELETE FROM transactions WHERE transaction_id='newer'");c.commit()


@pytest.mark.parametrize('cursor',['bad','null','[]','[1,2]','["bad","id"]'])
async def test_invalid_cursor(client, seeded, cursor):
    assert (await client.get('/transactions',params={'cursor':cursor})).status_code==422


async def test_hidden_accounts_and_owner_labels(client, seeded):
    business=(await client.get('/transactions',params={'books':'business'})).json()
    rows={t['transaction_id']:t for t in business['transactions']}
    assert rows['draw-out']['display_label']=='Owner draw'
    assert rows['contribution-in']['display_label']=='Owner contribution'
    assert rows['on-card']['is_business']==0 and rows['on-card']['effective_business']
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET hidden=1 WHERE account_id='personal'");c.commit()
    assert not (await client.get('/transactions',params={'person':1})).json()['transactions']


async def test_month_income_and_pending_are_intersections(client, seeded, monkeypatch):
    from datetime import date
    monkeypatch.setattr(db, 'local_today', lambda:date(2026,6,26))
    with db.connect(seeded) as c:
        c.execute("INSERT INTO transactions(transaction_id,account_id,amount,name,date,pfc_primary,pending,updated_at) VALUES ('pending-pay','personal',-30,'Payroll','2026-06-20','INCOME',1,'x')")
        c.commit()
    query={'person':1,'income':'true','pending':'true','this_month':'true'}
    result=(await client.get('/transactions',params=query)).json()
    assert result['summary']=={'count':1,'income':0,'spent':0,'pending_count':1}
    assert result['transactions'][0]['flow']=='income'
    assert result['transactions'][0]['display_label']=='Income'
    # A contradictory custom range or flow produces an empty set, not a 422
    # and not a quick filter silently replacing an existing filter.
    for conflict in ({'start':'2026-05-01','end':'2026-05-31'},{'flows':'spending'}):
        response=await client.get('/transactions',params={**query,**conflict})
        assert response.status_code==200
        assert response.json()['summary']['count']==0
