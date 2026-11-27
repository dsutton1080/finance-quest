"""Goals, monthly recap and per-person alert settings HTTP endpoints."""
import re
import os
import secrets
from datetime import date as Date
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict

from . import db, chat
from .config import get_settings

router = APIRouter()


def modules():
    t = chat.finance_tools()
    from finance_mcp import goals, insights
    return t.CFG, goals, insights


def person_check(conn, person):
    if person is not None and not conn.execute('SELECT 1 FROM people WHERE id=?', (person,)).fetchone():
        raise HTTPException(422, 'Unknown person')


class GoalPut(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=80)
    person_id: int | None = None
    books: Literal['personal', 'business'] = 'personal'
    target_amount: float = Field(gt=0, le=1e12)
    target_date: Date | None = None
    source: Literal['accounts', 'manual'] = 'manual'
    account_ids: list[str] = Field(default_factory=list, max_length=100)


class Contribution(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    amount: float = Field(gt=0, le=1e12)
    date: Date = Field(default_factory=db.local_today)
    note: str = Field(default='', max_length=200)


def require_goal(conn, goal_id):
    r = conn.execute('SELECT * FROM goals WHERE id=?', (goal_id,)).fetchone()
    if not r:
        raise HTTPException(404, 'Goal not found')
    return r


@router.get('/goals')
def goals_list(person: int | None = None, books: Literal['personal', 'business'] = 'personal'):
    _, goals, _ = modules()
    with db.connect(get_settings().db_path) as conn:
        person_check(conn, person)
        return {'goals': goals.status(conn, None if books == 'business' else person, books)}


def save_goal(body, goal_id=None):
    if not body.name.strip():
        raise HTTPException(422, 'Give the goal a name')
    if body.books == 'business' and body.person_id is not None:
        raise HTTPException(422, 'Business goals are shared')
    if body.source == 'accounts' and not body.account_ids:
        raise HTTPException(422, 'Link at least one account')
    if body.source == 'manual' and body.account_ids:
        raise HTTPException(422, 'Manual goals cannot link accounts')
    now = db.utcnow()
    with db.connect(get_settings().db_path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        person_check(conn, body.person_id)
        if goal_id is not None:
            require_goal(conn, goal_id)
        for aid in set(body.account_ids):
            a = conn.execute('SELECT * FROM accounts WHERE account_id=?', (aid,)).fetchone()
            if not a or a['hidden'] or bool(a['is_business']) != (body.books == 'business') or (body.person_id is not None and a['person_id'] != body.person_id):
                raise HTTPException(422, 'Linked accounts must be visible and belong to the goal owner/books')
        args = (body.name.strip(), body.person_id, body.books, body.target_amount, body.target_date.isoformat() if body.target_date else None, body.source, now)
        if goal_id is None:
            goal_id = conn.execute('INSERT INTO goals(name,person_id,books,target_amount,target_date,source,updated_at,created_at) VALUES(?,?,?,?,?,?,?,?)', (*args, now)).lastrowid
        else:
            conn.execute('UPDATE goals SET name=?,person_id=?,books=?,target_amount=?,target_date=?,source=?,updated_at=? WHERE id=?', (*args, goal_id))
        conn.execute('DELETE FROM goal_accounts WHERE goal_id=?', (goal_id,))
        conn.executemany('INSERT INTO goal_accounts(goal_id,account_id) VALUES(?,?)', [(goal_id, a) for a in set(body.account_ids)])
        conn.commit()
    return {'id': goal_id}


@router.post('/goals', status_code=201)
def create_goal(body: GoalPut):
    return save_goal(body)


@router.put('/goals/{goal_id}')
def update_goal(goal_id: int, body: GoalPut):
    return save_goal(body, goal_id)


@router.delete('/goals/{goal_id}')
def delete_goal(goal_id: int):
    with db.connect(get_settings().db_path) as conn:
        require_goal(conn, goal_id)
        conn.execute('DELETE FROM goals WHERE id=?', (goal_id,))
        conn.commit()
    return {'deleted': goal_id}


@router.post('/goals/{goal_id}/contributions', status_code=201)
def contribute(goal_id: int, body: Contribution):
    if body.date > db.local_today():
        raise HTTPException(422, 'Contributions cannot be future dated')
    with db.connect(get_settings().db_path) as conn:
        g = require_goal(conn, goal_id)
        if g['source'] != 'manual':
            raise HTTPException(422, 'This goal uses linked balances')
        cid = conn.execute('INSERT INTO goal_contributions(goal_id,amount,date,note,created_at) VALUES(?,?,?,?,?)', (goal_id, body.amount, body.date.isoformat(), body.note, db.utcnow())).lastrowid
        conn.commit()
    return {'id': cid}


@router.delete('/goals/{goal_id}/contributions/{contribution_id}')
def remove_contribution(goal_id: int, contribution_id: int):
    with db.connect(get_settings().db_path) as conn:
        cur = conn.execute('DELETE FROM goal_contributions WHERE id=? AND goal_id=?', (contribution_id, goal_id))
        if not cur.rowcount:
            raise HTTPException(404, 'Contribution not found')
        conn.commit()
    return {'deleted': contribution_id}


@router.get('/recap')
def recap(month: str | None = None, person: int | None = None, books: Literal['personal', 'business'] = 'personal'):
    if month is not None and not re.fullmatch(r'\d{4}-\d{2}', month):
        raise HTTPException(422, 'month must be YYYY-MM')
    cfg, _, insights = modules()
    with db.connect(get_settings().db_path) as conn:
        person_check(conn, person)
        try:
            return insights.month_recap(conn, cfg, month, None if books == 'business' else person, books)
        except (ValueError, OverflowError):
            raise HTTPException(422, 'month must be a valid YYYY-MM')


class AlertPrefs(BaseModel):
    model_config = ConfigDict(extra='forbid')
    topic: str = Field(default='', max_length=120, pattern=r'^[A-Za-z0-9_-]*$')
    connection: bool = True
    sync_failure: bool = True
    bills: bool = True
    unusual: bool = True
    budgets: bool = True
    recap: bool = True


@router.get('/alerts/settings')
def alert_settings():
    from .alerts import APP_URL, NTFY_URL
    with db.connect(get_settings().db_path) as conn:
        rows = [dict(r) for r in conn.execute('SELECT a.*, p.name, (SELECT COUNT(*) FROM push_subscriptions s WHERE s.person_id=a.person_id) AS push_devices FROM alert_preferences a JOIN people p ON p.id=a.person_id ORDER BY person_id')]
    return {'server_url': NTFY_URL, 'app_url': APP_URL if APP_URL.startswith('https://') else None, 'preferences': rows}


@router.post('/alerts/topic')
def generate_topic():
    return {'topic': ('fq-staging-test-' if os.environ.get('FQ_STAGING') == '1' else 'fq-') + secrets.token_urlsafe(18)}


@router.put('/alerts/settings/{person_id}')
def save_alert_settings(person_id: int, body: AlertPrefs):
    from .alerts import validate_topic
    validate_topic(body.topic)
    with db.connect(get_settings().db_path) as conn:
        person_check(conn, person_id)
        fields = body.model_dump()
        conn.execute('INSERT INTO alert_preferences(person_id) VALUES(?) ON CONFLICT DO NOTHING', (person_id,))
        conn.execute('UPDATE alert_preferences SET ' + ','.join(k+'=?' for k in fields) + ' WHERE person_id=?', (*fields.values(), person_id))
        conn.commit()
    return {'saved': True}


@router.post('/alerts/test/{person_id}')
def test_alert(person_id: int):
    from . import alerts
    path = get_settings().db_path
    with db.connect(path) as conn:
        person_check(conn, person_id)
        row = conn.execute('SELECT topic FROM alert_preferences WHERE person_id=?', (person_id,)).fetchone()
    topic = row['topic'] if row else ''
    try:
        via = alerts.deliver(path, person_id, topic, 'Finance Quest test', 'Notifications are connected. This is a test.', ['white_check_mark'], 3)
    except alerts.NotConfigured:
        raise HTTPException(422, 'Turn on notifications for this phone, or save an ntfy topic first')
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, 'The test notification could not be delivered. Try again shortly.')
    return {'sent': True, 'via': via}


class PushKeys(BaseModel):
    p256dh: str = Field(pattern=r'^[A-Za-z0-9_-]{80,100}={0,2}$')
    auth: str = Field(pattern=r'^[A-Za-z0-9_-]{16,32}={0,2}$')


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(max_length=1000, pattern=r'^https://[^/\s]+/\S*$')
    expirationTime: int | float | None = None
    keys: PushKeys


class PushEndpoint(BaseModel):
    endpoint: str = Field(max_length=1000)


@router.get('/alerts/push/key')
def push_key():
    from .alerts import vapid
    return {'public_key': vapid(get_settings().db_path)[1]}


@router.post('/alerts/push/{person_id}')
def push_subscribe(person_id: int, body: PushSubscriptionIn):
    """Register this phone for a person. Re-registering the same phone moves it."""
    with db.connect(get_settings().db_path) as conn:
        if not conn.execute('SELECT 1 FROM people WHERE id=?', (person_id,)).fetchone():
            raise HTTPException(404, 'Unknown person')
        conn.execute('INSERT INTO push_subscriptions VALUES(?,?,?,?,?) ON CONFLICT(endpoint) DO UPDATE SET person_id=excluded.person_id, p256dh=excluded.p256dh, auth=excluded.auth',
                     (body.endpoint, person_id, body.keys.p256dh, body.keys.auth, db.utcnow()))
        conn.commit()
        n = conn.execute('SELECT COUNT(*) FROM push_subscriptions WHERE person_id=?', (person_id,)).fetchone()[0]
    return {'push_devices': n}


@router.delete('/alerts/push/{person_id}')
def push_unsubscribe(person_id: int, body: PushEndpoint):
    with db.connect(get_settings().db_path) as conn:
        conn.execute('DELETE FROM push_subscriptions WHERE endpoint=? AND person_id=?', (body.endpoint, person_id))
        conn.commit()
        n = conn.execute('SELECT COUNT(*) FROM push_subscriptions WHERE person_id=?', (person_id,)).fetchone()[0]
    return {'push_devices': n}


@router.post('/alerts/run')
def run_alerts():
    from .alerts import run
    cfg, _, _ = modules()
    return run(get_settings().db_path, cfg)


class PurchaseSharing(BaseModel):
    model_config = ConfigDict(extra='forbid')
    recipient_id: int | None = None
    fast_food: bool = False
    groceries: bool = False
    extra_fast_food: list[str] = Field(default_factory=list, max_length=50)
    extra_groceries: list[str] = Field(default_factory=list, max_length=50)


def _clean_terms(terms):
    out = []
    for t in terms:
        t = ' '.join(t.split())[:60]
        if len(t) < 3:
            raise HTTPException(422, 'Merchant names need at least 3 characters')
        if t.lower() not in (x.lower() for x in out):
            out.append(t)
    return out


@router.get('/alerts/purchase-sharing')
def purchase_sharing():
    from . import purchases
    with db.connect(get_settings().db_path) as conn:
        return {'sharing': purchases.settings(conn)}


@router.put('/alerts/purchase-sharing/{person_id}')
def save_purchase_sharing(person_id: int, body: PurchaseSharing):
    from . import purchases
    with db.connect(get_settings().db_path) as conn:
        if not conn.execute('SELECT 1 FROM people WHERE id=?', (person_id,)).fetchone():
            raise HTTPException(404, 'Unknown person')
        if (body.fast_food or body.groceries) and body.recipient_id is None:
            raise HTTPException(422, 'Choose who gets the alerts')
        if body.recipient_id is not None:
            if body.recipient_id == person_id:
                raise HTTPException(422, 'Choose someone else to get the alerts')
            if not conn.execute('SELECT 1 FROM people WHERE id=?', (body.recipient_id,)).fetchone():
                raise HTTPException(422, 'Unknown person')
        conn.execute('BEGIN IMMEDIATE')
        purchases.save(conn, person_id, body.recipient_id, body.fast_food, body.groceries,
                       _clean_terms(body.extra_fast_food), _clean_terms(body.extra_groceries))
        conn.commit()
        return next(s for s in purchases.settings(conn) if s['person_id'] == person_id)


@router.post('/alerts/purchases/run')
def run_purchase_alerts():
    from . import purchases
    return purchases.run(get_settings().db_path)
