"""Planning, recap and notification regressions: synthetic data, no real sends."""
from datetime import date, timedelta
from pathlib import Path
import sqlite3
from unittest.mock import Mock

import pytest
from src import db, networth, alerts
from src.main import _finance_data
from test_business import client, seeded


def test_v4_atomic_idempotent_preserves_tables(tmp_path, monkeypatch):
    path = str(tmp_path/'old.db')
    all_migrations = db.MIGRATIONS
    with monkeypatch.context() as m:
        m.setattr(db, 'MIGRATIONS', {v:s for v,s in all_migrations.items() if v<4})
        db.init_db(path)
    db.insert_item(path,item_id='old',access_token='protected',institution_id=None,institution_name='Bank',environment='sandbox')
    with db.connect(path) as c:
        tables=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        before={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in tables}
    with monkeypatch.context() as m:
        m.setattr(db, 'MIGRATIONS', {**all_migrations,4:all_migrations[4]+'; INVALID SQL;'})
        with pytest.raises(sqlite3.OperationalError): db.init_db(path)
    with db.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==3
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='goals'").fetchone()
    db.init_db(path); db.init_db(path)
    with db.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0]==max(all_migrations)
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        assert before=={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in tables}
        assert c.execute('SELECT count(*) FROM alert_preferences').fetchone()[0]==2


def draft(**kwargs):
    return dict(name='Emergency fund',person_id=1,books='personal',target_amount=1200,target_date='2027-06-01',source='manual',account_ids=[]) | kwargs


async def test_goals_crud_scope_contributions_agent(client, seeded, monkeypatch):
    from finance_mcp import tools
    from dataclasses import replace
    cfg = _finance_data()[1]
    monkeypatch.setattr(tools,'CFG',replace(cfg,db_path=Path(seeded)))
    ids=[]
    for owner,books in [(1,'personal'),(2,'personal'),(None,'personal'),(None,'business')]:
        r=await client.post('/goals',json=draft(person_id=owner,books=books))
        assert r.status_code==201
        ids.append(r.json()['id'])
    assert len((await client.get('/goals')).json()['goals'])==3
    assert len((await client.get('/goals?person=1')).json()['goals'])==1
    assert len((await client.get('/goals?person=2')).json()['goals'])==1
    assert len((await client.get('/goals?books=business&person=1')).json()['goals'])==1
    assert (await client.post(f'/goals/{ids[0]}/contributions',json={'amount':300,'date':db.local_today().isoformat(),'note':'Saved'})).status_code==201
    g=(await client.get('/goals?person=1')).json()['goals'][0]
    assert (g['progress'],g['remaining'],g['pct'])==(300,900,25)
    assert tools.goals_status(person='User 1')['goals'][0]==g
    assert tools.goals_status(books='business',person='User 1')['goals'][0]['id']==ids[3]
    c=g['contributions'][0]['id']
    assert (await client.delete(f'/goals/{ids[0]}/contributions/{c}')).status_code==200
    assert (await client.put(f'/goals/{ids[0]}',json=draft(name='Renamed'))).status_code==200
    assert (await client.delete(f'/goals/{ids[0]}')).status_code==200
    assert (await client.delete(f'/goals/{ids[0]}')).status_code==404
    with db.connect(seeded) as conn:
        assert not conn.execute('PRAGMA foreign_key_check').fetchall()


@pytest.mark.parametrize('change',[{'target_amount':0},{'target_amount':-1},{'name':' '},{'name':'x'*81},{'person_id':999},{'books':'business'}, {'source':'accounts'}, {'source':'accounts','account_ids':['partner']}, {'source':'accounts','account_ids':['business']}, {'source':'accounts','account_ids':['missing']},{'source':'manual','account_ids':['personal']},{'target_date':'2026-02-30'}])
async def test_goal_validation(client,seeded,change):
    assert (await client.post('/goals',json=draft(**change))).status_code==422


async def test_linked_goal_balance_and_owner_changes(client,seeded):
    gid=(await client.post('/goals',json=draft(source='accounts',account_ids=['personal']))).json()['id']
    assert (await client.get('/goals?person=1')).json()['goals'][0]['progress']==100
    assert (await client.post(f'/goals/{gid}/contributions',json={'amount':50})).status_code==422
    with db.connect(seeded) as c:
        c.execute("UPDATE accounts SET person_id=2 WHERE account_id='personal'");c.commit()
    g=(await client.get('/goals?person=1')).json()['goals'][0]
    assert g['progress'] is None and g['coverage_note']


@pytest.mark.parametrize('progress,deadline,status,monthly',[(0,'2026-02-01','Behind schedule',1200),(1200,'2026-02-01','Complete',0),(300,'2026-01-01','Overdue',900),(300,None,'No target date',None)])
def test_goals_schedule_math(tmp_db,progress,deadline,status,monthly):
    from finance_mcp import goals
    with db.connect(tmp_db) as c:
        gid=c.execute("INSERT INTO goals(name,person_id,target_amount,target_date,source,created_at,updated_at) VALUES('Goal',1,1200,?,'manual','2026-01-01','x')",(deadline,)).lastrowid
        if progress:c.execute("INSERT INTO goal_contributions(goal_id,amount,date,created_at) VALUES(?,?,'2026-01-10','x')",(gid,progress))
        r=goals.status(c,1,today=date(2026,1,15))[0]
        assert r['status']==status and r['required_monthly']==monthly


async def test_goal_contribution_dates_and_cascade(client,seeded):
    gid=(await client.post('/goals',json=draft())).json()['id']
    assert (await client.post(f'/goals/{gid}/contributions',json={'amount':0})).status_code==422
    assert (await client.post(f'/goals/{gid}/contributions',json={'amount':10,'date':(db.local_today()+timedelta(days=1)).isoformat()})).status_code==422
    await client.post(f'/goals/{gid}/contributions',json={'amount':10})
    await client.delete(f'/goals/{gid}')
    with db.connect(seeded) as c:
        assert c.execute('SELECT COUNT(*) FROM goal_contributions').fetchone()[0]==0


@pytest.mark.parametrize('scope,pid,books',[('',None,'personal'),('&person=1',1,'personal'),('&person=2',2,'personal'),('&books=business',None,'business')])
async def test_recap_equals_flow_cashflow(client,seeded,scope,pid,books):
    data,cfg=_finance_data()
    r=(await client.get('/recap?month=2026-06'+scope)).json()
    flow=(await client.get('/flow?start=2026-06-01&end=2026-06-30'+scope)).json()
    assert r['totals']==flow['totals']
    with db.connect(seeded) as c:
        txns=data.load_classified(c,cfg,person_id=pid,books=books)
        summary=data.month_summaries(txns,date(2026,6,1),date(2026,6,30))[0]
    assert (r['totals']['income'],r['totals']['spending'],r['totals']['saved'])==(summary['take_home_income'],summary['spending'],summary['net'])
    assert r['deltas']['saved']==r['totals']['saved']-r['prior_totals']['saved']
    assert sum(row['amount'] for row in r['top_merchants'])==r['totals']['spending']


@pytest.mark.parametrize('scope',[ '', '&person=1', '&person=2', '&books=business' ])
@pytest.mark.parametrize('month,days',[('2026-06',30),('2026-02',28),('2026-07',31)])
async def test_recap_calendar_reconciles_and_covers_every_day(client, seeded, scope, month, days):
    r = (await client.get('/recap?month=' + month + scope)).json()
    assert len(r['daily']) == days
    assert [row['date'] for row in r['daily']] == [
        (date.fromisoformat(month + '-01') + timedelta(days=offset)).isoformat()
        for offset in range(days)
    ]
    assert round(sum(row['spent'] for row in r['daily']), 2) == r['totals']['spending']
    assert round(sum(row['total'] for row in r['weekdays']), 2) == r['totals']['spending']
    assert [row['weekday'] for row in r['weekdays']] == list(range(7))
    assert sum(row['days'] for row in r['weekdays']) == days
    assert [row['days'] for row in r['weekdays']] == [
        sum((date.fromisoformat(month + '-01') + timedelta(days=offset)).weekday() == (weekday - 1) % 7
            for offset in range(days))
        for weekday in range(7)
    ]


@pytest.mark.parametrize('month',['2026-13','x','2026-2','2026-00','0000-01'])
async def test_recap_invalid_month(client,month):
    assert (await client.get('/recap?month='+month)).status_code==422


def test_unusual_strict_boundaries_prior_median_and_refunds():
    from finance_mcp.insights import unusual
    def t(tid,day,amount,flow='spending'):
        return dict(transaction_id=tid,date=day,amount=amount,flow=flow,merchant='Shop',person_id=1,owner='User 1')
    rows=[t('a','2026-05-01',10),t('b','2026-05-02',10),t('c','2026-05-03',10),t('same','2026-06-01',30),t('over','2026-06-01',30.01),t('big','2026-06-02',250.01),t('refund','2026-06-02',-999),t('transfer','2026-06-02',1000,'internal')]
    assert {r['transaction_id'] for r in unusual(rows,'2026-06-01','2026-06-30')}=={'over','big'}
    assert not unusual([t('exact','2026-06-01',250)],'2026-06-01','2026-06-30')
    assert not unusual(rows[:2]+[t('few','2026-06-01',100)],'2026-06-01','2026-06-30')


def alert_fixture(path):
    db.insert_item(path,item_id='bank',access_token='never-output',institution_id=None,institution_name='Bank',environment='sandbox')
    for aid,pid,biz in [('a',1,0),('b',2,0),('biz',1,1)]:
        db.upsert_account(path,'bank',{'account_id':aid,'name':aid,'type':'depository','balances':{'current':100}})
        with db.connect(path) as c:
            c.execute('UPDATE accounts SET person_id=?,is_business=? WHERE account_id=?',(pid,biz,aid));c.commit()
    with db.connect(path) as c:
        c.execute("UPDATE alert_preferences SET topic='fq-staging-test-'||person_id")
        c.execute("UPDATE items SET status='login_required',error_code='ITEM_LOGIN_REQUIRED'")
        for sid,aid,due,active,status in [('bill','a','2026-06-17',1,'detected'),('bizbill','biz','2026-06-18',1,'detected'),('old','a','2026-04-01',1,'detected'),('ignored','a','2026-06-16',1,'ignored'),('inactive','a','2026-06-16',0,'detected')]:
            c.execute("INSERT INTO recurring_streams(stream_id,source,account_id,merchant_name,frequency,last_amount,next_due_date,is_active,user_status,updated_at) VALUES(?,'plaid',?,?,'MONTHLY',50,?,?,?,'x')",(sid,aid,sid,due,active,status))
        for tid,aid,amount in [('own','a',300),('partner','b',301),('shared','biz',302)]:
            c.execute("INSERT INTO transactions(transaction_id,account_id,amount,name,merchant_name,date,pfc_primary,updated_at) VALUES(?,?,?,?,?,'2026-06-14','FOOD_AND_DRINK','x')",(tid,aid,amount,tid,tid))
        c.execute("INSERT INTO budgets VALUES(1,'FOOD_AND_DRINK',300,'x','x')")
        c.commit()
    db.save_sync_result(path,'bank',cursor=None,status='error:TEST')
    with db.connect(path) as c:
        c.execute("UPDATE sync_state SET last_sync_at='2026-06-15T00:00:00+00:00'");c.commit()


def test_alert_rules_owner_business_and_dedupe(tmp_db):
    alert_fixture(tmp_db);cfg=_finance_data()[1];today=date(2026,6,15)
    with db.connect(tmp_db) as c:
        a=alerts.candidates(c,cfg,1,today);b=alerts.candidates(c,cfg,2,today)
    assert {e['type'] for e in a}=={'connection','sync_failure','bills','unusual','budgets'}
    assert {e['subject'] for e in a if e['type']=='unusual'}=={'own','shared'}
    assert {e['subject'] for e in b if e['type']=='unusual'}=={'partner','shared'}
    assert len([e for e in a if e['type']=='bills'])==2
    assert len([e for e in b if e['type']=='bills'])==1
    assert len([e for e in a if e['type']=='budgets'])==2
    sent=Mock()
    result=alerts.run(tmp_db,cfg,today,publisher=sent)
    assert sent.call_count==2 and all(r['status']=='sent' for r in result['results'])
    assert 'never-output' not in repr(sent.call_args_list)
    alerts.run(tmp_db,cfg,today,publisher=sent)
    assert sent.call_count==2
    alerts.run(tmp_db,cfg,today+timedelta(days=1),publisher=sent)
    assert sent.call_count==4
    assert all('own: $300' not in str(call) and 'shared: $302' not in str(call) for call in sent.call_args_list[2:])
    with db.connect(tmp_db) as c:
        assert not c.execute('SELECT type,subject,period,person_id,COUNT(*) n FROM sent_alerts GROUP BY 1,2,3,4 HAVING n>1').fetchall()


def test_alert_toggles_blank_and_failure_daily_reservation(tmp_db):
    alert_fixture(tmp_db);cfg=_finance_data()[1];today=date(2026,6,15)
    with db.connect(tmp_db) as c:
        c.execute("UPDATE alert_preferences SET topic='' WHERE person_id=2")
        c.execute('UPDATE alert_preferences SET connection=0,sync_failure=0,bills=0,unusual=0,budgets=0,recap=0 WHERE person_id=1');c.commit()
    sent=Mock();alerts.run(tmp_db,cfg,today,publisher=sent);sent.assert_not_called()
    with db.connect(tmp_db) as c:
        c.execute('UPDATE alert_preferences SET connection=1 WHERE person_id=1');c.commit()
    failed=Mock(side_effect=TimeoutError('uncertain'))
    assert alerts.run(tmp_db,cfg,today,publisher=failed)['results'][0]['status']=='failed'
    alerts.run(tmp_db,cfg,today,publisher=failed);assert failed.call_count==1
    with db.connect(tmp_db) as c:
        assert c.execute('SELECT COUNT(*) FROM sent_alerts').fetchone()[0]==0


def test_monthly_recap_delivery_three_scopes_and_dedupe(tmp_db):
    alert_fixture(tmp_db);cfg=_finance_data()[1]
    with db.connect(tmp_db) as c:
        for pid in (1,2):
            es=[e for e in alerts.candidates(c,cfg,pid,date(2026,7,1)) if e['type']=='recap']
            assert len(es)==3 and {e['period'] for e in es}=={'2026-06'}
            assert not [e for e in alerts.candidates(c,cfg,pid,date(2026,7,2)) if e['type']=='recap']
    sent=Mock();alerts.run(tmp_db,cfg,date(2026,7,1),publisher=sent);alerts.run(tmp_db,cfg,date(2026,7,1),publisher=sent)
    assert sent.call_count==2
    assert all('Together 2026-06:' in str(c) and 'Business 2026-06:' in str(c) for c in sent.call_args_list)


async def test_alert_settings_generate_test_and_staging_guard(client,tmp_db,monkeypatch):
    mock=Mock();monkeypatch.setattr(alerts,'publish',mock)
    assert len((await client.get('/alerts/settings')).json()['preferences'])==2
    topic=(await client.post('/alerts/topic')).json()['topic'];assert topic.startswith('fq-') and len(topic)>20
    assert (await client.put('/alerts/settings/1',json={'topic':'fq-staging-test-unit'})).status_code==200
    assert (await client.post('/alerts/test/1')).status_code==200
    mock.assert_called_once()
    assert mock.call_args.args[0]=='fq-staging-test-unit'
    assert (await client.post('/alerts/test/2')).status_code==422
    assert (await client.put('/alerts/settings/1',json={'topic':'bad/topic'})).status_code==422
    monkeypatch.setenv('FQ_STAGING','1')
    assert (await client.put('/alerts/settings/1',json={'topic':'real-topic'})).status_code==422


def test_default_publisher_never_sends_in_tests():
    with pytest.raises(RuntimeError,match='disabled in tests'):alerts.publish('fq-staging-test-unit','Title','Message')


def test_networth_coverage_change_is_not_growth(seeded):
    today=db.local_today();yesterday=today-timedelta(days=1)
    db.upsert_snapshot(seeded,account_id='personal',snapshot_date=yesterday.isoformat(),current_balance=90,available_balance=None,credit_limit=None)
    db.upsert_snapshot(seeded,account_id='personal',snapshot_date=today.isoformat(),current_balance=100,available_balance=None,credit_limit=None)
    db.upsert_snapshot(seeded,account_id='partner',snapshot_date=today.isoformat(),current_balance=200,available_balance=None,credit_limit=None)
    r=networth.comparison(seeded,30)
    assert networth.series(seeded,30)[-1]['net']==300
    assert r['comparable_change']==10
    assert r['comparable_account_count']==1 and r['current_account_count']==2
    assert any("User 2's accounts added" in e['note'] for e in r['coverage_changes'])
    assert networth.comparison(seeded,30,1)['coverage_changes']==[]
    b=networth.comparison(seeded,30,books='business')
    assert b['comparable_change'] is None and b['current_account_count']==1


def test_historical_recurring_price_rise_survives_later_charges(seeded):
    from finance_mcp import insights
    cfg=_finance_data()[1]
    with db.connect(seeded) as c:
        for tid,day,amount in [('s1','2026-04-10',10),('s2','2026-05-10',10),('s3','2026-06-10',12),('s4','2026-07-10',12)]:
            c.execute("INSERT INTO transactions(transaction_id,account_id,amount,name,merchant_name,date,pfc_primary,updated_at) VALUES(?,'personal',?,'service','service',?,'GENERAL_SERVICES','x')",(tid,amount,day))
        c.execute("INSERT INTO recurring_streams(stream_id,source,account_id,merchant_name,frequency,last_amount,last_date,first_date,is_active,updated_at,pfc_primary) VALUES('service','plaid','personal','service','MONTHLY',12,'2026-07-10','2026-04-10',0,'x','GENERAL_SERVICES')")
        c.commit()
        r=insights.month_recap(c,cfg,'2026-06',1)
        assert len(r['price_increases'])==1 and r['price_increases'][0]['price_increase_pct']==20
        assert not [s for s in r['new_recurring'] if s['stream_id']=='service']
        assert len(insights.month_recap(c,cfg,'2026-04',1)['new_recurring'])==1
        assert not insights.month_recap(c,cfg,'2026-07',1)['price_increases']


def test_networth_missing_point_excludes_account_throughout(seeded):
    today=db.local_today()
    for offset in (3,2,1):
        db.upsert_snapshot(seeded,account_id='personal',snapshot_date=(today-timedelta(days=offset)).isoformat(),current_balance=100,available_balance=None,credit_limit=None)
        if offset!=2:db.upsert_snapshot(seeded,account_id='partner',snapshot_date=(today-timedelta(days=offset)).isoformat(),current_balance=1000,available_balance=None,credit_limit=None)
    r=networth.comparison(seeded,30)
    assert r['comparable_account_count']==1 and r['comparable_change']==0
    assert {e['kind'] for e in r['coverage_changes']}=={'added','missing'}


def test_digest_respects_ntfy_body_size():
    msg=alerts.digest_message([{'message':'💰'*100} for _ in range(100)])
    assert len(msg.encode())<3500 and 'more alerts' in msg


def test_household_day_not_container_utc_month_boundary(monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setenv('FINANCE_TIMEZONE','America/Chicago')
    assert db.local_today(datetime(2026,11,1,2,10,tzinfo=timezone.utc))==date(2026,10,31)
    assert db.local_today(datetime(2026,11,1,12,10,tzinfo=timezone.utc))==date(2026,11,1)


def test_bill_unknown_amount_is_not_fabricated_as_zero(tmp_db):
    alert_fixture(tmp_db)
    with db.connect(tmp_db) as c:
        c.execute("UPDATE recurring_streams SET last_amount=NULL,average_amount=NULL WHERE stream_id='bill'")
        c.commit()
        es=alerts.candidates(c,_finance_data()[1],1,date(2026,6,15))
    assert any('bill: amount unavailable due 2026-06-17' in e['message'] for e in es)


def test_linked_goal_partial_ineligible_balance_is_unknown(seeded):
    from finance_mcp import goals
    with db.connect(seeded) as c:
        gid=c.execute("INSERT INTO goals(name,target_amount,source,created_at,updated_at) VALUES('Shared',500,'accounts','2026-01-01','x')").lastrowid
        c.executemany('INSERT INTO goal_accounts VALUES(?,?)',[(gid,'personal'),(gid,'partner')])
        c.execute("UPDATE accounts SET hidden=1 WHERE account_id='partner'")
        g=goals.status(c)[0]
        assert g['progress'] is None and g['remaining'] is None
        assert g['status']=='Progress unavailable'


def test_goal_creation_and_deadline_use_household_calendar(tmp_db):
    from finance_mcp import goals
    with db.connect(tmp_db) as c:
        c.execute("INSERT INTO goals(name,person_id,target_amount,target_date,source,created_at,updated_at) VALUES('Late evening',1,100,'2026-11-01','manual','2026-11-01T02:00:00+00:00','x')")
        g=goals.status(c,1,today=date(2026,10,31),as_of='2026-10-31')[0]
        assert g['progress']==0 and g['on_track'] is True
        assert g['required_monthly']==100
        assert goals.status(c,1,today=date(2026,11,1))[0]['status']=='Behind schedule'
        assert goals.status(c,1,today=date(2026,11,2))[0]['status']=='Overdue'


def test_digest_only_dedupes_displayed_alerts_and_prioritizes_recap(tmp_db,monkeypatch):
    cfg=_finance_data()[1]
    es=[dict(type='unusual',subject=str(i),period='2026-06-30',message=str(i)+': '+'💰'*200) for i in range(20)]
    es += [dict(type='recap',subject=str(i),period='2026-06',message='Recap '+str(i)) for i in range(3)]
    monkeypatch.setattr(alerts,'candidates',lambda *args:es)
    with db.connect(tmp_db) as c:
        c.execute("UPDATE alert_preferences SET topic='fq-staging-test-digest' WHERE person_id=1");c.commit()
    sent=Mock();r=alerts.run(tmp_db,cfg,date(2026,7,1),publisher=sent)
    message=sent.call_args.args[2]
    assert len(message.encode())<3500 and message.startswith('Recap 0\nRecap 1\nRecap 2')
    with db.connect(tmp_db) as c:
        delivered=[dict(x) for x in c.execute('SELECT * FROM sent_alerts')]
    assert len(delivered)==r['results'][0]['alerts']<len(es)
    assert len(es)-len(delivered)==r['results'][0]['deferred']
    assert len([e for e in delivered if e['type']=='recap'])==3
    alerts.run(tmp_db,cfg,date(2026,7,1),publisher=sent);assert sent.call_count==1
    alerts.run(tmp_db,cfg,date(2026,7,2),publisher=sent);assert sent.call_count==2


async def test_alert_runner_post_only_and_blank_topics_no_network(client,tmp_db,monkeypatch):
    sent=Mock(side_effect=AssertionError('Network must not run'))
    monkeypatch.setattr(alerts,'publish',sent)
    assert (await client.get('/alerts/run')).status_code==405
    for _ in range(2):
        r=await client.post('/alerts/run')
        assert r.status_code==200
        assert all(x['status']=='not_configured' for x in r.json()['results'])
    sent.assert_not_called()


def test_alert_recency_no_backlog_or_future_charges(tmp_db):
    alert_fixture(tmp_db)
    with db.connect(tmp_db) as c:
        c.execute("UPDATE transactions SET date='2026-06-11' WHERE transaction_id='own'")
        c.execute("UPDATE transactions SET date='2026-06-16' WHERE transaction_id='partner'")
        c.execute("UPDATE transactions SET date='2026-06-12' WHERE transaction_id='shared'")
        c.commit()
        a=alerts.candidates(c,_finance_data()[1],1,date(2026,6,15))
        b=alerts.candidates(c,_finance_data()[1],2,date(2026,6,15))
    assert {e['subject'] for e in a if e['type']=='unusual'}=={'shared'}
    assert {e['subject'] for e in b if e['type']=='unusual'}=={'shared'}
    assert not any('old:' in e['message'] for e in a+b)


def test_networth_today_is_household_day(seeded,monkeypatch):
    monkeypatch.setattr(db,'local_today',lambda:date(2026,10,31))
    assert networth.series(seeded,30)[-1]['date']=='2026-10-31'
    assert networth.coverage(seeded,30)['as_of']=='2026-10-31'


def test_alert_concurrent_runs_reserve_one_digest_per_recipient(tmp_db):
    from concurrent.futures import ThreadPoolExecutor
    alert_fixture(tmp_db);cfg=_finance_data()[1];sent=Mock()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:alerts.run(tmp_db,cfg,date(2026,6,15),publisher=sent),range(4)))
    assert sent.call_count==2
    assert sum(r['status']=='sent' for x in results for r in x['results'])==2


def test_alert_failure_recovers_next_day_and_budget_period_resets(tmp_db):
    alert_fixture(tmp_db);cfg=_finance_data()[1]
    failed=Mock(side_effect=OSError('offline'))
    alerts.run(tmp_db,cfg,date(2026,6,15),publisher=failed)
    success=Mock();r=alerts.run(tmp_db,cfg,date(2026,6,16),publisher=success)
    assert success.call_count==2 and all(x['status']=='sent' for x in r['results'])
    with db.connect(tmp_db) as c:
        c.execute("INSERT INTO transactions(transaction_id,account_id,amount,name,merchant_name,date,pfc_primary,updated_at) VALUES('next-budget','a',310,'food','food','2026-07-02','FOOD_AND_DRINK','x')")
        c.commit()
        es=alerts.candidates(c,cfg,1,date(2026,7,2))
    budgets=[e for e in es if e['type']=='budgets']
    assert len(budgets)==2 and all(e['period']=='2026-07' for e in budgets)
    assert not [e for e in es if e['type']=='recap']


async def test_chat_sse_is_uncompressed_with_explicit_no_buffering(client,monkeypatch):
    from src import chat
    async def events(*args,**kwargs):
        yield 'data: ' + 'x'*2048 + '\n\n'
    monkeypatch.setattr(chat,'chat_stream',events)
    # Route uses a validated ChatRequest; this synthetic stream never calls a model.
    r=await client.post('/chat',json={'message':'hello'})
    assert r.status_code==200
    assert r.headers['content-type'].startswith('text/event-stream')
    assert 'content-encoding' not in r.headers
    assert r.headers['x-accel-buffering']=='no'
    assert 'data:' in r.text


async def test_api_json_gzip_content_and_vary(client,seeded):
    compressed=await client.get('/accounts',headers={'Accept-Encoding':'gzip'})
    identity=await client.get('/accounts',headers={'Accept-Encoding':'identity'})
    assert compressed.status_code==identity.status_code==200
    assert compressed.headers['content-encoding']=='gzip'
    assert 'accept-encoding' in compressed.headers['vary'].lower()
    assert 'content-encoding' not in identity.headers
    assert compressed.json()==identity.json()
