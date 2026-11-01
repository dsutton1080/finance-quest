import json
import pytest
from src import db, chat
from test_changes import client


def make(tmp_db, conv, kind, params, before):
    now = db.utcnow()
    with db.connect(tmp_db) as conn:
        cur = conn.execute("INSERT INTO chat_proposals(conversation_id,kind,params,title,impact,before,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)", (conv, kind, json.dumps(params), 'test', '{}', json.dumps(before), now, now))
        conn.commit()
        return cur.lastrowid


def before(entity, key, field, value=None):
    return {'entity_type': entity, 'entity_id': key, 'field': field, 'value': value}


@pytest.mark.parametrize('kind,params,entries,expected', [
    ('recategorize', {'transaction_ids':['t'], 'category':'FOOD_AND_DRINK', 'apply_to_merchant':True}, [before('transaction','t','category_override'), before('merchant_category_rule','starbucks','category')], 2),
    ('merchant_rule', {'merchant':'starbucks','category':'FOOD_AND_DRINK'}, [before('merchant_category_rule','starbucks','category')], 1),
    ('business', {'transaction_ids':['t'],'is_business':True}, [before('transaction','t','business_override')], 1),
    ('business', {'merchant':'starbucks','is_business':True}, [before('merchant_business_rule','starbucks','is_business')], 1),
    ('mark_reviewed', {'transaction_ids':['t']}, [before('transaction','t','reviewed_at')], 1),
    ('flow', {'transaction_ids':['t'], 'flow':'internal'}, [before('transaction','t','flow_override')], 1),
    ('flow', {'merchant':'starbucks', 'flow':'internal'}, [before('merchant_flow_rule','starbucks','flow')], 1),
])
async def test_apply_kinds(client, tmp_db, kind, params, entries, expected):
    conv = chat.create_conversation(tmp_db, None, 'test')
    pid = make(tmp_db, conv, kind, params, entries)
    result = await client.post(f'/proposals/{pid}/apply')
    assert result.status_code == 200, result.text
    with db.connect(tmp_db) as conn:
        rows = conn.execute('SELECT actor,batch_id FROM change_log').fetchall()
        assert len(rows) == expected
        assert all(tuple(r) == ('agent', result.json()['batch_id']) for r in rows)


async def test_stale_apply_all_and_dismiss(client, tmp_db):
    conv = chat.create_conversation(tmp_db, None, 'test')
    stale = make(tmp_db, conv, 'recategorize', {'transaction_ids':['t'],'category':'FOOD_AND_DRINK'}, [before('transaction','t','category_override')])
    ok = make(tmp_db, conv, 'mark_reviewed', {'transaction_ids':['t']}, [before('transaction','t','reviewed_at')])
    dismissed = make(tmp_db, conv, 'business', {'transaction_ids':['t'],'is_business':True}, [before('transaction','t','business_override')])
    assert (await client.post(f'/proposals/{dismissed}/dismiss')).status_code == 200
    assert (await client.post(f'/proposals/{dismissed}/dismiss')).status_code == 409
    await client.patch('/transactions/t/category', json={'category':'ENTERTAINMENT'})
    results = (await client.post(f'/chat/conversations/{conv}/proposals/apply-all')).json()['results']
    assert [(r['id'],r['status']) for r in results] == [(stale,'stale'),(ok,'applied')]
    assert results[0]['conflicts']
    assert (await client.post(f'/proposals/{stale}/apply')).status_code == 409


async def test_flow_proposal_stale(client, tmp_db):
    conv = chat.create_conversation(tmp_db, None, 'test')
    pid = make(tmp_db, conv, 'flow', {'transaction_ids':['t'], 'flow':'internal'}, [before('transaction','t','flow_override')])
    await client.patch('/transactions/t/flow', json={'flow':'spending'})
    assert (await client.post(f'/proposals/{pid}/apply')).status_code == 409
    rule = make(tmp_db, conv, 'flow', {'merchant':'starbucks', 'flow':'internal'}, [before('merchant_flow_rule','starbucks','flow')])
    await client.put('/flow-rules/starbucks', json={'flow':'spending'})
    assert (await client.post(f'/proposals/{rule}/apply')).status_code == 409


async def test_flow_changes_transaction_totals(client, tmp_db):
    with db.connect(tmp_db) as conn:
        conn.execute("UPDATE transactions SET pfc_primary='TRANSFER_OUT', pfc_detailed='TRANSFER_OUT_ACCOUNT_TRANSFER' WHERE transaction_id='t'")
        conn.commit()
    before_txns = (await client.get('/transactions')).json()
    assert before_txns['transactions'][0]['flow'] == 'external_transfer_out'
    assert before_txns['summary']['spent'] == 0
    await client.patch('/transactions/t/flow', json={'flow':'spending'})
    after = (await client.get('/transactions')).json()
    assert after['transactions'][0]['flow'] == 'spending'
    assert after['summary']['spent'] == 5.25


async def test_conditional_rule_proposal_apply_undo_and_stale(client, tmp_db):
    conv = chat.create_conversation(tmp_db, None, 'test')
    draft = {'merchant_normalized': 'starbucks', 'name': None, 'category': 'FOOD_AND_DRINK', 'is_business': None, 'flow': None, 'review': None, 'amount_min': 5, 'amount_max': 5, 'direction': 'out', 'account_id': None, 'priority': 0}
    snapshot = [before('transaction_rule_set', 'starbucks', 'rules', [])]
    pid = make(tmp_db, conv, 'rule', draft, snapshot)
    stale = make(tmp_db, conv, 'rule', draft, snapshot)
    result = await client.post(f'/proposals/{pid}/apply')
    assert result.status_code == 200, result.text
    with db.connect(tmp_db) as conn:
        assert conn.execute('SELECT count(*) FROM transaction_rules').fetchone()[0] == 1
        assert conn.execute('SELECT actor FROM change_log').fetchone()[0] == 'agent'
    assert (await client.post(f'/proposals/{stale}/apply')).status_code == 409
    assert (await client.post(f"/changes/{result.json()['batch_id']}/undo")).status_code == 200
    with db.connect(tmp_db) as conn:
        assert conn.execute('SELECT count(*) FROM transaction_rules').fetchone()[0] == 0
