"""Tool registration, shared math, scoped transfer behavior and cents."""
from test_people import tools
from test_business import business_tools
from finance_mcp import data
from src import db
import pytest


@pytest.mark.parametrize('person', [None, 'User 1', 'User 2'])
def test_money_flow_matches_cashflow_and_spending(tools, person):
    result = tools.money_flow('2026-09-01', '2026-09-30', person=person)
    cash = tools.cashflow(person=person)['months'][0]
    spend = tools.spending_by_category('2026-09-01', '2026-09-30', person=person)
    assert tools.money_flow in tools.TOOLS
    assert result['totals']['spending'] == spend['total_spending'] == cash['spending']
    assert result['totals']['saved'] == cash['net']
    assert result['totals']['transfers_out'] == (200 if person == 'User 1' else 0)
    assert result['totals']['unclassified_inflows'] == (200 if person == 'User 2' else 0)
    assert sum(l['amount'] for l in result['links'] if l['target']=='income') == sum(l['amount'] for l in result['links'] if l['source']=='income')


def test_business_capital_is_separate_from_income(business_tools):
    result = business_tools.money_flow('2026-09-01', '2026-09-30', books='business', person='ignored')
    pnl = business_tools.business_profit_and_loss('2026-09-01', '2026-09-30')
    assert result['person'] == 'Shared business'
    for a, b in [('income','income'),('spending','expenses'),('net_profit','net_profit'),('owner_draws','owner_draws'),('owner_contributions','owner_contributions')]:
        assert result['totals'][a] == pnl[b]


def test_sources_collapse_without_losing_cents(tools):
    with db.connect(tools.CFG.db_path) as c:
        for i in range(20):
            c.execute("INSERT INTO transactions (transaction_id,account_id,amount,date,name,merchant_name,pfc_primary,updated_at) VALUES (?, 'a-d', ?, '2026-09-10', ?, ?, 'INCOME','x')", (f'inc{i}', -(100 if i == 0 else .01), f'Payer {i}', f'Payer {i}'))
        c.commit()
    result = tools.money_flow('2026-09-01','2026-09-30')
    sources = [n for n in result['nodes'] if n['kind']=='income' and n['side']=='left']
    assert len(sources) == 2 and any(n['label']=='Other income' for n in sources)
    assert round(sum(n['amount'] for n in sources), 2) == result['totals']['income'] == 100.19


@pytest.mark.parametrize('start,end', [('no','2026-09-30'),('2026-10-01','2026-09-01')])
def test_invalid_range(tools,start,end):
    with pytest.raises(ValueError): tools.money_flow(start,end)


def test_scoped_rematch_cannot_invent_owner_movement(tools):
    # Global matching pairs the personal card debit with the other person's card.
    # A later same-amount business credit must not steal that leg in a person view.
    with db.connect(tools.CFG.db_path) as c:
        c.execute("UPDATE accounts SET type='credit', subtype='credit card' WHERE account_id='a-d'")
        c.execute("INSERT INTO accounts (account_id,item_id,name,type,subtype,person_id,is_business) VALUES ('biz','i-c','Business','depository','checking',2,1)")
        c.execute("INSERT INTO transactions (transaction_id,account_id,amount,date,name,pfc_primary,pfc_detailed,updated_at) VALUES ('pay','a-c',250,'2026-09-16','Transfer','TRANSFER_OUT','TRANSFER_OUT_ACCOUNT_TRANSFER','x'), ('credit','a-d',-250,'2026-09-16','Card payment','LOAN_PAYMENTS','LOAN_PAYMENTS_CREDIT_CARD_PAYMENT','x'), ('business-credit','biz',-250,'2026-09-17','Transfer','TRANSFER_IN','TRANSFER_IN_ACCOUNT_TRANSFER','x')")
        c.commit()
    with data.connect(tools.CFG.db_path) as c:
        together = {t['transaction_id']:t for t in data.load_classified(c, tools.CFG)}
        user2 = {t['transaction_id']:t for t in data.load_classified(c, tools.CFG, person_id=2)}
        assert together['pay']['flow']=='internal'
        assert user2['pay']['flow']=='external_transfer_out'
        assert 'owner_flow' not in user2['pay']
    flow = tools.money_flow('2026-09-01','2026-09-30',person='User 2')
    assert flow['totals']['transfers_out']==250
    assert flow['totals']['owner_draws']==flow['totals']['owner_contributions']==0
