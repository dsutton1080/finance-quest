from datetime import date
import sqlite3

import pytest
from src import db
from test_people import tools


def test_goals_tool_registered_scoped_and_read_only(tools):
    with db.connect(str(tools.CFG.db_path)) as c:
        for name,pid,books in [('One',1,'personal'),('Two',2,'personal'),('Household',None,'personal'),('Business',None,'business')]:
            c.execute("INSERT INTO goals(name,person_id,books,target_amount,source,created_at,updated_at) VALUES(?,?,?,1000,'manual','2026-01-01','x')",(name,pid,books))
        c.execute("INSERT INTO goal_contributions(goal_id,amount,date,created_at) VALUES(1,250,'2026-01-02','x')")
        c.commit()
    assert tools.goals_status in tools.TOOLS
    assert {g['name'] for g in tools.goals_status()['goals']}=={'One','Two','Household'}
    g=tools.goals_status(person='User 1')['goals'][0]
    assert (g['progress'],g['pct'],g['remaining'])==(250,25,750)
    assert tools.goals_status(person='User 2')['goals'][0]['name']=='Two'
    assert tools.goals_status(person='User 1',books='business')['goals'][0]['name']=='Business'
    c=tools.data.connect(tools.CFG.db_path)
    with pytest.raises(sqlite3.DatabaseError):c.execute("DELETE FROM goals")
    c.close()


def test_goals_month_end_manual_and_unknown_balance_history(tools):
    from finance_mcp import goals
    with db.connect(str(tools.CFG.db_path)) as c:
        gid=c.execute("INSERT INTO goals(name,person_id,target_amount,source,created_at,updated_at) VALUES('History',1,2000,'manual','2026-01-01','x')").lastrowid
        c.executemany('INSERT INTO goal_contributions(goal_id,amount,date,created_at) VALUES(?,?,?,?)',[(gid,100,'2026-01-15','x'),(gid,200,'2026-02-15','x')])
        r=goals.status(c,1,today=date(2026,1,31),as_of='2026-01-31')[0]
        assert r['progress']==100
        c.execute("UPDATE goals SET source='accounts' WHERE id=?",(gid,))
        c.execute('INSERT INTO goal_accounts VALUES(?,?)',(gid,'a-d'))
        assert goals.status(c,1,today=date(2026,1,31),as_of='2026-01-31')[0]['progress'] is None
        assert goals.status(c,1)[0]['progress']==1000
        c.commit()


def test_goal_linked_liabilities_and_complete_math(tools):
    from finance_mcp import goals
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE accounts SET type='credit',current_balance=250 WHERE account_id='a-c'")
        gid=c.execute("INSERT INTO goals(name,target_amount,source,created_at,updated_at) VALUES('Shared',500,'accounts','2026-01-01','x')").lastrowid
        c.executemany('INSERT INTO goal_accounts VALUES(?,?)',[(gid,'a-d'),(gid,'a-c')])
        g=goals.status(c)[0]
        assert (g['progress'],g['pct'],g['remaining'],g['status'])==(750,150,0,'Complete')
        c.commit()


def test_event_costs_tool(tools):
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("INSERT INTO events(name,emoji,start_date,end_date,created_at,updated_at) VALUES('Denver trip','','2026-09-05','2026-09-08','x','x')")
        c.execute("UPDATE transactions SET event_id=1 WHERE transaction_id IN ('t3','t4')")
        c.commit()
    assert tools.event_costs in tools.TOOLS
    listed = tools.event_costs()['events']
    assert [(e['name'], e['net'], e['count']) for e in listed] == [('Denver trip', 80.0, 2)]
    d = tools.event_costs('denver')
    assert d['by_category'][0]['amount'] == 80.0
    assert {p['person']: p['amount'] for p in d['by_person']} == {'User 1': 50.0, 'User 2': 30.0}
    assert d['largest_charges'][0]['amount'] == 50.0
    assert 'error' in tools.event_costs('Paris')
    assert tools.event_costs(person='User 2')['events'][0]['net'] == 30.0
    assert tools.event_costs(books='business')['events'][0]['count'] == 0
