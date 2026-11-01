from test_people import tools
from src import db
import pytest


def test_flow_proposal_validation_and_impact(tools):
    assert 'error' in tools.propose_flow()
    assert 'error' in tools.propose_flow(transaction_ids=['t4'], merchant='Grocer')
    assert 'error' in tools.propose_flow(transaction_ids=['t4'], flow='bogus')
    assert 't4' in tools.propose_flow(transaction_ids=['t4'], flow='income')['error']
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET flow_override='internal' WHERE transaction_id='t3'")
        c.execute("UPDATE transactions SET amount=-30 WHERE transaction_id='t4'")
        c.execute("INSERT INTO transactions (transaction_id,account_id,amount,date,name,merchant_name,pfc_primary,updated_at) VALUES ('t5','a-d',20,'2026-09-08','Grocer','Grocer','FOOD_AND_DRINK','x')")
        c.commit()
    proposal = tools.propose_flow(merchant='Grocer', flow='external_transfer_out')['proposal']
    assert proposal['impact']['count'] == 1
    assert proposal['impact']['flows_before'] == {'spending': 1}
    assert proposal['impact']['flow_after'] == 'external_transfer_out'
    assert proposal['before'][0]['value'] is None
    selected = tools.propose_flow(transaction_ids=['t3'], flow='spending')['proposal']
    assert selected['before'][0]['value'] == 'internal'
    assert selected['impact']['flows_before'] == {'internal': 1}


def test_flow_explanation_and_audit(tools):
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET amount=25, name='Zelle Jane', merchant_name='Zelle Jane', pfc_primary='TRANSFER_OUT', pfc_detailed='TRANSFER_OUT_ACCOUNT_TRANSFER' WHERE transaction_id='t1'")
        c.commit()
    audit = tools.accuracy_audit('2026-09-01', '2026-09-30')
    assert any(i['transaction_id'] == 't1' and i['reason'] in ('external_transfer_out', 'peer_payment') for i in audit['items'])
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET flow_override='spending' WHERE transaction_id='t1'")
        c.commit()
    explanation = tools.explain_transaction('t1')
    assert (explanation['flow_source'], explanation['flow_override'], explanation['flow_rule']) == ('override', 'spending', None)
    assert not any(i['transaction_id'] == 't1' for i in tools.accuracy_audit('2026-09-01', '2026-09-30')['items'])
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET flow_override=NULL WHERE transaction_id='t1'")
        c.execute("INSERT INTO flow_rules VALUES ('zelle jane','spending','x')")
        c.commit()
    explanation = tools.explain_transaction('t1')
    assert (explanation['flow_source'], explanation['flow_override'], explanation['flow_rule']) == ('rule', None, 'spending')
    assert not any(i['transaction_id'] == 't1' for i in tools.accuracy_audit('2026-09-01', '2026-09-30')['items'])


@pytest.mark.parametrize('amount,name,primary,detailed,reason', [
    (-25, 'Refund', 'TRANSFER_IN', 'TRANSFER_IN_ACCOUNT_TRANSFER', 'other_inflow'),
    (25, 'Zelle Jane', 'FOOD_AND_DRINK', 'FOOD_AND_DRINK_OTHER_FOOD_AND_DRINK', 'peer_payment'),
])
def test_audit_respects_flow_decisions(tools, amount, name, primary, detailed, reason):
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET amount=?, name=?, merchant_name=?, pfc_primary=?, pfc_detailed=? WHERE transaction_id='t1'", (amount, name, name, primary, detailed))
        c.commit()
    def reasons():
        return [i['reason'] for i in tools.accuracy_audit('2026-09-01', '2026-09-30')['items'] if i['transaction_id'] == 't1']
    assert reason in reasons()
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET flow_override='internal' WHERE transaction_id='t1'")
        c.commit()
    assert reason not in reasons()
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET flow_override=NULL WHERE transaction_id='t1'")
        c.execute("INSERT INTO flow_rules VALUES (?, 'internal', 'x')", (name.lower(),))
        c.commit()
    assert reason not in reasons()


def test_proposals(tools):
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET category_override='FOOD_AND_DRINK', business_override=0, reviewed_at='y' WHERE transaction_id='t4'")
        c.execute("INSERT INTO category_overrides (merchant_normalized,category,created_at) VALUES ('grocer','GENERAL_MERCHANDISE','x')")
        c.execute("INSERT INTO business_rules VALUES ('grocer',1,'x')")
        c.commit()
    r = tools.propose_recategorize(['t4'], 'general_services', True)['proposal']
    assert r['params']['category'] == 'GENERAL_SERVICES'
    assert r['impact']['txn_count'] == 1
    assert r['before'][0]['value'] == 'FOOD_AND_DRINK'
    assert r['before'][1]['value'] == 'GENERAL_MERCHANDISE'
    assert r['impact']['other_transactions_affected']['count'] >= 1
    r = tools.propose_merchant_rule('Grocer', None)['proposal']
    assert r['before'][0]['value'] == 'GENERAL_MERCHANDISE'
    assert r['impact']['affected']['count'] >= 1
    r = tools.propose_business(transaction_ids=['t4'])['proposal']
    assert r['before'][0]['value'] == 0 and r['impact']['currently_differ'] == 1
    r = tools.propose_business(merchant='Grocer')['proposal']
    assert r['before'][0]['value'] == 1
    r = tools.propose_mark_reviewed(['t4'])['proposal']
    assert r['before'][0]['value'] == 'y' and r['impact']['already_reviewed'] == 1
    for fn in (tools.propose_mark_reviewed, tools.propose_business):
        assert 'error' in fn(transaction_ids=['missing'])
        assert 'error' in fn(transaction_ids=['t4'] * 51)
    assert 'error' in tools.propose_recategorize(['missing'], 'FOOD_AND_DRINK')
    assert 'error' in tools.propose_recategorize(['t4'], 'bad')
    assert 'error' in tools.propose_recategorize(['t4'] * 51, 'FOOD_AND_DRINK')
    assert 'error' in tools.propose_merchant_rule('missing', None)
    assert 'error' in tools.propose_merchant_rule('Grocer', 'bad')
    assert 'error' in tools.propose_business()
    assert 'error' in tools.propose_business(transaction_ids=['t4'], merchant='Grocer')


def test_fact_proposal_and_notes(tools, tmp_path):
    assert 'error' in tools.propose_fact('Salary')
    assert 'error' in tools.propose_fact('', 'shared')
    assert 'error' in tools.propose_fact('Salary', 'nobody')
    proposal = tools.propose_fact('Salary', 'shared')['proposal']
    assert proposal['params']['person_id'] is None
    assert proposal['before'][0]['value'] is None
    notes = tmp_path / 'notes.md'; notes.write_text('## Legacy\n- Old fact')
    tools.CFG.notes_path = notes
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("INSERT INTO household_facts VALUES ('f', NULL, 'Shared fact', 'x', 'x')")
        c.commit()
    combined = tools.CFG.notes()
    assert 'Old fact' in combined and '## Shared\n- Shared fact' in combined


def test_conditional_rule_proposal_and_explanation(tools):
    assert 'error' in tools.propose_rule('Grocer')
    assert 'error' in tools.propose_rule('Grocer', category='bad')
    assert 'error' in tools.propose_rule('Grocer', category='FOOD_AND_DRINK', amount_min=-1)
    result = tools.propose_rule('Grocer', category='FOOD_AND_DRINK', direction='out')['proposal']
    assert result['kind'] == 'rule'
    assert 'Grocer' in result['title']
    assert result['impact']['match_count'] >= 1
    assert result['before'][0]['value'] == []
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("INSERT INTO transaction_rules (merchant_normalized, category, created_at, updated_at) VALUES ('grocer', 'FOOD_AND_DRINK', 'x', 'x')")
        rid = c.execute('SELECT max(id) FROM transaction_rules').fetchone()[0]
        c.commit()
    rows = tools.search_transactions(rule_id=rid)['transactions']
    assert rows and all(t['category_rule_id'] == rid for t in rows)
    assert any(r['id'] == rid and r['field'] == 'category' for r in tools.explain_transaction(rows[0]['transaction_id'])['rules'])
