import httpx
import pytest
from src import db


@pytest.fixture
async def client(tmp_db, monkeypatch):
    from src import config
    from src.main import app
    monkeypatch.setattr(config.get_settings(), 'db_path', tmp_db)
    db.insert_item(tmp_db, item_id='i', access_token='x', institution_id=None, institution_name='Bank', environment='sandbox')
    db.upsert_account(tmp_db, 'i', {'account_id': 'a', 'name': 'Checking', 'type': 'depository'})
    with db.connect(tmp_db) as conn:
        conn.execute("INSERT INTO transactions(transaction_id,account_id,amount,date,name,merchant_name,updated_at) VALUES ('t','a',5.25,'2026-06-03','Starbucks','Starbucks','x')")
        conn.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as c:
        yield c


async def test_batches_undo_redo_and_conflict(client):
    assert (await client.patch('/transactions/t/category', json={'category':'FOOD_AND_DRINK','apply_to_merchant':True})).status_code == 200
    history = (await client.get('/changes')).json()['batches']
    batch = history[0]
    assert len(batch['items']) == 2
    assert 'Starbucks' in batch['items'][0]['summary']
    assert (await client.patch('/transactions/t/category', json={'category':'FOOD_AND_DRINK','apply_to_merchant':True})).status_code == 200
    assert len((await client.get('/changes')).json()['batches']) == 1
    undo = await client.post('/changes/' + batch['batch_id'] + '/undo')
    assert undo.status_code == 200
    assert (await client.post('/changes/' + batch['batch_id'] + '/undo')).status_code == 409
    redo = await client.post('/changes/' + undo.json()['batch_id'] + '/undo')
    assert redo.status_code == 200
    assert (await client.post('/changes/missing/undo')).status_code == 404
    assert (await client.get('/changes?limit=1')).json()['next_cursor']
    await client.patch('/transactions/t/category', json={'category':'ENTERTAINMENT'})
    conflict = await client.post('/changes/' + redo.json()['batch_id'] + '/undo')
    assert conflict.status_code == 409
    assert conflict.json()['detail']['conflicts']


@pytest.mark.parametrize('path,body', [('/transactions/t/business', {'is_business':True,'apply_to_merchant':True}), ('/transactions/t/reviewed', {'reviewed':True}), ('/accounts/a/business', {'is_business':True})])
async def test_other_writes_undo(client, path, body):
    assert (await client.patch(path, json=body)).status_code == 200
    batch = (await client.get('/changes')).json()['batches'][0]
    assert (await client.post('/changes/' + batch['batch_id'] + '/undo')).status_code == 200


async def test_flow_writes_rules_and_undo(client):
    assert (await client.patch('/transactions/t/flow', json={'flow': 'income'})).status_code == 422
    assert (await client.patch('/transactions/t/flow', json={'flow': 'invalid'})).status_code == 422
    assert (await client.patch('/transactions/t/flow', json={'flow': 'spending', 'apply_to_merchant': True})).status_code == 200
    assert (await client.get('/flow-rules')).json()[0]['flow'] == 'spending'
    batch = (await client.get('/changes')).json()['batches'][0]
    assert len(batch['items']) == 2
    assert {item['summary'] for item in batch['items']} == {
        'Starbucks · Jun 3 · $5.25: counts as Automatic → Spending',
        "Rule for 'starbucks': counts as Automatic → Spending",
    }
    txn = (await client.get('/transactions')).json()['transactions'][0]
    assert (txn['flow'], txn['flow_override'], txn['flow_source'], txn['flow_label']) == ('spending', 'spending', 'override', 'Spending')
    assert (await client.post('/changes/' + batch['batch_id'] + '/undo')).status_code == 200
    assert (await client.get('/flow-rules')).json() == []
    assert (await client.put('/flow-rules/starbucks', json={'flow': 'internal'})).status_code == 200
    assert (await client.delete('/flow-rules/starbucks')).status_code == 200

async def test_health_and_reviewed_batch(client, tmp_db):
    for path, key in [('/data-health?month=2026-06', 'score'), ('/cleanup-queue?month=2026-06', 'items'), ('/rule-suggestions', 'suggestions')]:
        response = await client.get(path)
        assert response.status_code == 200
        assert key in response.json()
    assert (await client.post('/transactions/reviewed-batch', json={'transaction_ids':['t','missing'], 'reviewed':True})).status_code == 404
    assert (await client.post('/transactions/reviewed-batch', json={'transaction_ids':['t'] * 201, 'reviewed':True})).status_code == 422
    response = await client.post('/transactions/reviewed-batch', json={'transaction_ids':['t'], 'reviewed':True})
    assert response.status_code == 200
    batch = (await client.get('/changes')).json()['batches'][0]
    assert batch['batch_id'] == response.json()['batch_id']
    assert (await client.post('/changes/' + batch['batch_id'] + '/undo')).status_code == 200
    with db.connect(tmp_db) as conn:
        assert conn.execute("SELECT reviewed_at FROM transactions WHERE transaction_id='t'").fetchone()[0] is None


async def test_cleanup_answer_is_undoable(client, tmp_db):
    response = await client.post('/transactions/t/cleanup-answer', json={'flow': 'spending'})
    assert response.status_code == 200
    batch_id = response.json()['batch_id']
    with db.connect(tmp_db) as conn:
        row = conn.execute("SELECT flow_override, reviewed_at FROM transactions WHERE transaction_id='t'").fetchone()
        assert row['flow_override'] == 'spending' and row['reviewed_at']
    assert (await client.post(f'/changes/{batch_id}/undo')).status_code == 200
    with db.connect(tmp_db) as conn:
        row = conn.execute("SELECT flow_override, reviewed_at FROM transactions WHERE transaction_id='t'").fetchone()
        assert row['flow_override'] is None and row['reviewed_at'] is None


async def test_reviewed_patch_returns_batch_id(client):
    response = await client.patch('/transactions/t/reviewed', json={'reviewed': True})
    assert response.status_code == 200
    assert response.json()['batch_id']
