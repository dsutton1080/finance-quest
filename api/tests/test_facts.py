from src import db, chat
from test_changes import client
from test_proposals import make

async def test_fact_crud_undo_and_prompt(client, tmp_db, monkeypatch):
    monkeypatch.setattr(chat.finance_tools().CFG, "db_path", tmp_db)
    r = await client.post('/facts', json={'person_id': 1, 'text': 'Salary is stable'})
    assert r.status_code == 200, r.text
    fact = r.json()['fact_id']; add = r.json()['batch_id']
    assert 'Salary is stable' in (await client.get('/facts')).text
    assert 'Salary is stable' in chat.system_prompt(None, 'personal')
    r = await client.put('/facts/'+fact, json={'person_id': None, 'text': 'Shared rent'})
    edit = r.json()['batch_id']
    with db.connect(tmp_db) as conn:
        original = dict(conn.execute('SELECT * FROM household_facts WHERE fact_id=?', (fact,)).fetchone())
    r = await client.delete('/facts/'+fact); delete = r.json()['batch_id']
    assert (await client.post(f'/changes/{delete}/undo')).status_code == 200
    with db.connect(tmp_db) as conn:
        assert dict(conn.execute('SELECT * FROM household_facts WHERE fact_id=?', (fact,)).fetchone()) == original
    r = await client.delete('/facts/'+fact); delete = r.json()['batch_id']
    assert (await client.delete('/facts/'+fact)).status_code == 404
    for batch in (delete, edit, add):
        assert (await client.post(f'/changes/{batch}/undo')).status_code == 200
    assert (await client.post('/facts', json={'text':'  '})).status_code == 422
    assert (await client.post('/facts', json={'text':'x'*501})).status_code == 422
    assert 'Removed fact' in (await client.get('/changes')).text

async def test_fact_proposal_apply(client, tmp_db):
    conv = chat.create_conversation(tmp_db, None, 'test')
    params = {'fact_id':'abc', 'person_id':None, 'text':'Shared rent'}
    before = [{'entity_type':'household_fact','entity_id':'abc','field':'fact','value':None}]
    pid = make(tmp_db, conv, 'fact', params, before)
    applied = await client.post(f'/proposals/{pid}/apply')
    assert applied.status_code == 200
    assert 'Shared rent' in (await client.get('/facts')).text
    assert (await client.post('/changes/' + applied.json()['batch_id'] + '/undo')).status_code == 200
    assert 'Shared rent' not in (await client.get('/facts')).text

async def test_fact_edit_undo_and_conflict(client):
    created = (await client.post('/facts', json={'text': 'A'})).json()
    fact = created['fact_id']
    edit = (await client.put('/facts/' + fact, json={'text': 'B'})).json()
    assert (await client.post('/changes/' + edit['batch_id'] + '/undo')).status_code == 200
    edit = (await client.put('/facts/' + fact, json={'text': 'B'})).json()
    await client.put('/facts/' + fact, json={'text': 'C'})
    assert (await client.post('/changes/' + edit['batch_id'] + '/undo')).status_code == 409

def test_migration_facts(tmp_db):
    with db.connect(tmp_db) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] >= 9
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='household_facts'").fetchone()
