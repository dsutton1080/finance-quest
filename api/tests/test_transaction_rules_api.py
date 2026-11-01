import pytest
from test_changes import client
from src import db

async def test_rule_crud_undo_and_preview(client, tmp_db):
    draft = {'merchant_normalized':'Starbucks', 'category':'FOOD_AND_DRINK', 'priority': 4}
    preview = (await client.post('/rules/preview', json=draft)).json()
    assert preview['match_count'] == 1 and preview['changes']['category'] == 1
    created = (await client.post('/rules', json=draft)).json()
    rid, batch = created['id'], created['batch_id']
    assert (await client.get('/transactions')).json()['transactions'][0]['category_rule_id'] == rid
    assert (await client.get('/rules')).json()['rules'][0]['match_count'] == 1
    changed = (await client.put(f'/rules/{rid}', json={**draft, 'category':'ENTERTAINMENT'})).json()
    assert (await client.post(f'/changes/{batch}/undo')).status_code == 409
    assert (await client.post(f"/changes/{changed['batch_id']}/undo")).status_code == 200
    with db.connect(tmp_db) as conn:
        row = dict(conn.execute('select * from transaction_rules').fetchone())
        assert row == {k:v for k,v in created.items() if k != 'batch_id'}
    deleted = (await client.delete(f'/rules/{rid}')).json()
    assert (await client.post(f"/changes/{deleted['batch_id']}/undo")).status_code == 200
    assert (await client.post(f'/changes/{batch}/undo')).status_code == 200
    assert (await client.get('/transactions')).json()['transactions'][0]['category_rule_id'] is None
    assert (await client.post('/transactions/t/rule-draft')).json()['amount_min'] == 5.25
    draft = (await client.post('/transactions/t/rule-draft')).json()
    assert draft['flow'] is None and draft['is_business'] is None
    assert (await client.post('/transactions/no/rule-draft')).status_code == 404

@pytest.mark.parametrize('patch', [ {'category':'bad'}, {'flow':'bad'}, {'flow':'income','direction':'out'}, {'amount_min':-1}, {'amount_max':-1}, {'amount_min':2,'amount_max':1}, {'review':'bad'}, {'account_id':'missing'}, {'direction':'bad'}, {'category':None} ])
async def test_rule_validation(client, patch):
    assert (await client.post('/rules', json={'merchant_normalized':'Starbucks','category':'FOOD_AND_DRINK', **patch})).status_code == 422

async def test_preview_overrides_sign_and_edit(client, tmp_db):
    with db.connect(tmp_db) as conn:
        conn.execute("UPDATE transactions SET category_override='ENTERTAINMENT' WHERE transaction_id='t'")
        conn.execute("INSERT INTO transactions(transaction_id,account_id,amount,date,name,merchant_name,updated_at) VALUES ('in','a',-10,'2026-06-04','Starbucks','Starbucks','x')")
        conn.commit()
    draft = {'merchant_normalized':'starbucks', 'category':'FOOD_AND_DRINK', 'flow':'income'}
    preview = (await client.post('/rules/preview', json=draft)).json()
    assert preview['match_count'] == 2 and preview['total_abs'] == 15.25
    assert preview['overridden_count'] == 1
    assert preview['sample'][0]['transaction_id'] == 'in'
    assert preview['sample'][1]['before']['flow'] == preview['sample'][1]['after']['flow']
    created = (await client.post('/rules', json=draft)).json()
    edited = (await client.post('/rules/preview', json={**draft, 'id':created['id'], 'category':'GENERAL_MERCHANDISE'})).json()
    assert edited['changes']['category'] == 1
    with db.connect(tmp_db) as conn:
        log = conn.execute('SELECT * FROM change_log WHERE batch_id=?', (created['batch_id'],)).fetchone()
        assert log['entity_type'] == 'transaction_rule' and log['old_value'] is None
        assert 'created_at' in log['new_value'] and log['actor'] == 'user' and log['source'] == 'web'


async def test_rule_ids_are_never_reused_so_undo_delete_still_works(client):
    body = {'merchant_normalized': 'id reuse check', 'category': 'TRAVEL'}
    first = (await client.post('/rules', json=body)).json()
    deleted = (await client.delete(f"/rules/{first['id']}")).json()
    second = (await client.post('/rules', json=body)).json()
    assert second['id'] != first['id']
    assert (await client.post(f"/changes/{deleted['batch_id']}/undo")).status_code == 200
    ids = {r['id'] for r in (await client.get('/rules')).json()['rules']}
    assert {first['id'], second['id']} <= ids
