"""The API and both agent front ends share one balanced, scoped breakdown."""
from collections import defaultdict
from pathlib import Path

import pytest
from src import db
from test_business import client, seeded

START, END = '2026-06-01', '2026-06-30'


def balanced(flow):
    ins, outs = defaultdict(int), defaultdict(int)
    ids = {n['id'] for n in flow['nodes']}
    for link in flow['links']:
        assert link['source'] in ids and link['target'] in ids
        assert link['amount'] > 0
        value = round(link['amount'] * 100)
        outs[link['source']] += value
        ins[link['target']] += value
    # Boundary sources/sinks are open; the middle conserves every cent.
    assert ins['income'] == outs['income']
    center = next(n for n in flow['nodes'] if n['side'] == 'middle')
    assert round(center['amount'] * 100) == ins['income'] == round(center['throughput'] * 100)
    for n in flow['nodes']:
        if n['side'] == 'left': assert outs[n['id']] == round(n['amount'] * 100)
        if n['side'] == 'right': assert ins[n['id']] == round(n['amount'] * 100)


@pytest.mark.parametrize('scope,spending', [('', 100), ('&person=1', 40), ('&person=2', 60), ('&books=business', 110), ('&books=business&person=2', 110)])
async def test_scoping_and_balance(client, seeded, scope, spending):
    response = await client.get(f'/flow?start={START}&end={END}{scope}')
    assert response.status_code == 200
    result = response.json()
    assert result['totals']['spending'] == spending
    balanced(result)
    if 'business' in scope:
        assert result['totals']['income'] == 1000
        assert result['totals']['net_profit'] == 890
        assert result['totals']['owner_draws'] == 200
        assert result['totals']['owner_contributions'] == 50
        assert result['totals']['retained'] == 740
        assert {'owner_draw', 'contributions', 'saved'} <= {n['id'] for n in result['nodes']}
    else:
        assert result['totals']['income'] == 0
        assert result['totals']['saved'] == -spending
        assert 'deficit' in {n['id'] for n in result['nodes']}
        assert result['totals']['savings_rate'] is None


@pytest.mark.parametrize('query', ['start=bad&end=2026-06-30', 'start=2026-07-01&end=2026-06-01', 'start=2026-02-30&end=2026-06-01', 'start=2026-06-01', 'start=2026-06-01&end=2026-06-30&books=all'])
async def test_invalid_ranges(client, query):
    assert (await client.get('/flow?' + query)).status_code == 422


async def test_empty_and_unknown_scope(client, seeded):
    assert (await client.get(f'/flow?start={START}&end={END}&person=999')).status_code == 404
    result = (await client.get('/flow?start=1999-01-01&end=1999-01-31')).json()
    balanced(result)
    assert not result['links'] and result['coverage']['partial']


async def test_agent_agreement_and_drilldown(client, seeded, monkeypatch):
    from src.main import _finance_data
    from finance_mcp import tools
    from dataclasses import replace
    _, cfg = _finance_data()
    monkeypatch.setattr(tools, 'CFG', replace(cfg, db_path=Path(seeded)))
    for scope, person, books in [('', None, 'personal'), ('&person=1', 'User 1', 'personal'), ('&person=2', 'User 2', 'personal'), ('&books=business', None, 'business')]:
        api = (await client.get(f'/flow?start={START}&end={END}{scope}')).json()
        tool = tools.money_flow(START, END, person=person, books=books)
        assert api['nodes'] == tool['nodes'] and api['links'] == tool['links'] and api['totals'] == tool['totals']
        spending = tools.spending_by_category(START, END, person=person, books=books)
        month = next(m for m in tools.cashflow(months=24, person=person, books=books)['months'] if m['month'] == '2026-06')
        assert api['totals']['income'] == month['take_home_income']
        assert api['totals']['spending'] == spending['total_spending'] == month['spending']
        assert api['totals']['saved'] == month['net']
        assert api['totals']['invested'] == month['invested']
        for row in api['breakdown']:
            params = {'start': START, 'end': END, 'flows': ','.join(row['flows']), 'categories': ','.join(row['categories']), 'books': books, 'limit': 500}
            if person: params['person'] = 1 if person == 'User 1' else 2
            txns = (await client.get('/transactions', params=params)).json()['transactions']
            assert round(sum(t['amount'] for t in txns), 2) == row['amount']


async def test_refund_investment_unlinked_external_and_coverage(client, seeded):
    with db.connect(seeded) as c:
        c.execute("INSERT INTO transactions (transaction_id,account_id,amount,name,merchant_name,date,pfc_primary,pfc_detailed,updated_at) VALUES ('salary','personal',-100,'Payroll','Employer','2026-06-05','INCOME',NULL,'x'), ('refund-only','personal',-90,'Refund','Refund','2026-06-06','TRAVEL',NULL,'x'), ('invest','personal',25,'Broker','Broker','2026-06-07','TRANSFER_OUT','TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS','x'), ('card','personal',30,'Unlinked card','Unlinked card','2026-06-08','LOAN_PAYMENTS','LOAN_PAYMENTS_CREDIT_CARD_PAYMENT','x'), ('peer','personal',20,'Venmo','Venmo','2026-06-09','TRANSFER_OUT',NULL,'x')")
        c.commit()
    result = (await client.get(f'/flow?start={START}&end={END}')).json()
    balanced(result)
    assert result['totals']['income'] == 100
    assert result['totals']['spending'] == 40
    assert result['totals']['saved'] == 40
    assert result['totals']['invested'] == 25  # investing never double-subtracts saving
    assert {'refund:TRAVEL', 'card_payment_unlinked', 'external_transfer_out', 'saved'} <= {n['id'] for n in result['nodes']}
    assert result['coverage']['partial']  # history begins June 5
    with db.connect(seeded) as c:
        c.execute("UPDATE sync_state SET last_sync_at='2026-06-05T00:00:00+00:00'")
        c.commit()
    result = (await client.get(f'/flow?start={START}&end={END}')).json()
    assert result['coverage']['end'] == '2026-06-05' and result['coverage']['partial']


async def test_effective_category_rules_and_long_tail(client, seeded):
    from src.main import _finance_data
    data, cfg = _finance_data()
    from src.categorize import PFC_PRIMARY
    with db.connect(seeded) as c:
        c.execute("UPDATE transactions SET category_override='TRAVEL' WHERE transaction_id='personal-buy'")
        c.execute("INSERT INTO category_overrides (merchant_normalized,category,created_at) VALUES ('grocer','GENERAL_SERVICES','x')")
        for i, cat in enumerate(PFC_PRIMARY):
            if cat in ('INCOME', 'TRANSFER_IN', 'TRANSFER_OUT'): continue
            c.execute("INSERT INTO transactions (transaction_id,account_id,amount,name,merchant_name,date,pfc_primary,updated_at) VALUES (?, 'personal', 1, ?, ?, '2026-06-10', ?, 'x')", (f'tail{i}', f'Store {i}', f'Store {i}', cat))
        c.commit()
    result = (await client.get(f'/flow?start={START}&end={END}')).json()
    balanced(result)
    by = {r['category']: r['amount'] for r in result['breakdown']}
    assert by['TRAVEL'] == 41 and by['GENERAL_SERVICES'] == 61
    other = next(n for n in result['nodes'] if n['id'] == 'category:other')
    txns = (await client.get('/transactions', params={'start': START, 'end': END, 'categories': ','.join(other['categories']), 'flows': 'spending', 'limit': 500})).json()['transactions']
    assert round(sum(t['amount'] for t in txns), 2) == other['amount']


@pytest.mark.parametrize("income,investment,expected_cash", [(100, 25, -25), (200, 25, 75), (100, 0, 0)])
async def test_investing_separate_from_saving_and_funding(client, seeded, income, investment, expected_cash):
    # Personal fixture spends 100; investment is saved, but still leaves linked cash.
    with db.connect(seeded) as c:
        c.execute("INSERT INTO transactions (transaction_id,account_id,amount,name,date,pfc_primary,updated_at) VALUES ('pay','personal',?,'Pay','2026-06-01','INCOME','x')", (-income,))
        c.execute("INSERT INTO transactions (transaction_id,account_id,amount,name,date,pfc_primary,pfc_detailed,updated_at) VALUES ('investment','personal',?,'Invest','2026-06-30','TRANSFER_OUT','TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS','x')", (investment,))
        c.commit()
    result = (await client.get(f'/flow?start={START}&end={END}')).json()
    balanced(result)
    assert result['totals']['saved'] == income - 100
    assert result['totals']['cash_retained'] == expected_cash
    ns = {n['id']: n for n in result['nodes']}
    if investment: assert ns['investment']['amount'] == investment
    if expected_cash < 0: assert ns['deficit']['amount'] == -expected_cash
    if expected_cash > 0: assert ns['saved']['amount'] == expected_cash
    if expected_cash == 0: assert 'deficit' not in ns and 'saved' not in ns


async def test_drilldown_inclusive_dates_settled_and_override(client, seeded):
    with db.connect(seeded) as c:
        for i, day, pending in [('before','2026-05-31',0), ('first',START,0), ('last',END,0), ('after','2026-07-01',0), ('pending',END,1)]:
            c.execute("INSERT INTO transactions (transaction_id,account_id,amount,name,date,pfc_primary,category_override,pending,updated_at) VALUES (?, 'personal', 7, 'Boundary store', ?, 'FOOD_AND_DRINK','TRAVEL',?,'x')", ('bound-'+i, day, pending))
        c.commit()
    q = {'start':START, 'end':END, 'category':'TRAVEL', 'flows':'spending', 'person':1}
    txns = (await client.get('/transactions', params=q)).json()['transactions']
    assert {t['transaction_id'] for t in txns} == {'bound-first','bound-last'}
    result = (await client.get('/flow', params={'start':START,'end':END,'person':1})).json()
    row = next(r for r in result['breakdown'] if r['category']=='TRAVEL')
    assert row['amount'] == sum(t['amount'] for t in txns) == 14
