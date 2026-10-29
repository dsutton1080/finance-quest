"""Events (trips, weddings, moves…): named date ranges with hand-tagged transactions.

Events are household-wide. A transaction belongs to at most one event
(transactions.event_id), and tagging never changes budgets or categories — an
event is a second lens over the same spending. Totals are signed sums of the
tagged transactions, so a reimbursement tagged to the event nets its cost.
"""
from datetime import date as Date
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import db
from .event_totals import category_rules as _rules, summarize, tagged as _tagged
from .config import get_settings

router = APIRouter()


class EventPut(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=60)
    emoji: str = Field(default='', max_length=8)
    start_date: Date
    end_date: Date
    target_amount: float | None = Field(default=None, gt=0, le=1e9)

    @field_validator('name', 'emoji', mode='before')
    @classmethod
    def trimmed(cls, v):
        return v.strip() if isinstance(v, str) else v

    @model_validator(mode='after')
    def ordered(self):
        if self.start_date > self.end_date:
            raise ValueError('start_date must be on or before end_date')
        return self


class EventTagging(BaseModel):
    model_config = ConfigDict(extra='forbid')
    add: list[str] = Field(default_factory=list, max_length=500)
    remove: list[str] = Field(default_factory=list, max_length=500)


class TransactionEventPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event_id: int | None


class SettlementPeoplePatch(BaseModel):
    people: list[int] = Field(default_factory=list, max_length=50)


def require_event(conn, event_id):
    r = conn.execute('SELECT * FROM events WHERE id=?', (event_id,)).fetchone()
    if not r:
        raise HTTPException(404, 'Event not found')
    return r


@router.get('/events')
async def list_events():
    with db.connect(get_settings().db_path) as conn:
        events = conn.execute('SELECT * FROM events ORDER BY start_date DESC, id DESC').fetchall()
        rows, rules = _tagged(conn), _rules(conn)
    grouped: dict[int, list] = {}
    for r in rows:
        grouped.setdefault(r['event_id'], []).append(r)
    return {'events': [summarize(e, grouped.get(e['id'], []), rules) for e in events]}


@router.get('/events/{event_id}')
async def get_event(event_id: int):
    with db.connect(get_settings().db_path) as conn:
        event = require_event(conn, event_id)
        rows, rules = _tagged(conn, event_id), _rules(conn)
        # People are the household roster, rather than just people with a tagged
        # charge. This lets someone who paid nothing take part in the split.
        people = [dict(p) for p in conn.execute('SELECT id, name, color FROM people ORDER BY id')]
    out = summarize(event, rows, rules, detail=True)
    household = people
    # NULL means no preference has been saved, so start with the whole household.
    # An empty JSON array is an intentional selection of nobody.
    included = (json.loads(event['settlement_people'])
                if event['settlement_people'] is not None
                else [p['id'] for p in household])
    paid = {p['id']: 0 for p in household}
    business_paid = 0
    for r in rows:
        if r['pending']:
            continue
        if r['is_business']:
            business_paid += r['amount']
        elif r['person_id'] in paid:
            paid[r['person_id']] += r['amount']
    total = sum(paid.values())
    share = total / len(included) if included else 0
    balances = [(pid, paid.get(pid, 0) - share) for pid in included]
    creditors = [[pid, v] for pid, v in balances if v > 0.005]
    debtors = [[pid, -v] for pid, v in balances if v < -0.005]
    transfers = []
    while creditors and debtors:
        to, credit = creditors[0]; frm, debt = debtors[0]; amount = min(credit, debt)
        transfers.append({'from_person_id': frm, 'to_person_id': to, 'amount': round(amount, 2)})
        creditors[0][1] -= amount; debtors[0][1] -= amount
        if creditors[0][1] < .005: creditors.pop(0)
        if debtors[0][1] < .005: debtors.pop(0)
    out['settlement'] = {'people': [{**p, 'paid': round(paid.get(p['id'], 0), 2), 'included': p['id'] in included,
                                     'share': round(share if p['id'] in included else 0, 2)} for p in household],
                         'business_paid': round(business_paid, 2), 'total': round(total, 2), 'transfers': transfers}
    return out


@router.put('/events/{event_id}/settlement-people')
async def set_settlement_people(event_id: int, body: SettlementPeoplePatch):
    with db.connect(get_settings().db_path) as conn:
        require_event(conn, event_id)
        known = {p[0] for p in conn.execute('SELECT id FROM people')}
        if any(p not in known for p in body.people):
            raise HTTPException(422, 'unknown person')
        conn.execute('UPDATE events SET settlement_people=?, updated_at=? WHERE id=?',
                     (json.dumps(body.people), db.utcnow(), event_id))
        conn.commit()
    return {'id': event_id, 'people': body.people}


@router.post('/events', status_code=201)
async def create_event(body: EventPut):
    now = db.utcnow()
    with db.connect(get_settings().db_path) as conn:
        cur = conn.execute(
            """INSERT INTO events (name, emoji, start_date, end_date, target_amount, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (body.name.strip(), body.emoji.strip(), body.start_date.isoformat(), body.end_date.isoformat(),
             body.target_amount, now, now))
        conn.commit()
    return {'id': cur.lastrowid}


@router.put('/events/{event_id}')
async def update_event(event_id: int, body: EventPut):
    with db.connect(get_settings().db_path) as conn:
        require_event(conn, event_id)
        conn.execute(
            """UPDATE events SET name=?, emoji=?, start_date=?, end_date=?, target_amount=?, updated_at=?
               WHERE id=?""",
            (body.name.strip(), body.emoji.strip(), body.start_date.isoformat(), body.end_date.isoformat(),
             body.target_amount, db.utcnow(), event_id))
        conn.commit()
    return {'id': event_id}


@router.delete('/events/{event_id}')
async def delete_event(event_id: int):
    """Untags its transactions (ON DELETE SET NULL); the transactions remain."""
    with db.connect(get_settings().db_path) as conn:
        require_event(conn, event_id)
        conn.execute('DELETE FROM events WHERE id=?', (event_id,))
        conn.commit()
    return {'deleted': event_id}


@router.post('/events/{event_id}/transactions')
async def tag_transactions(event_id: int, body: EventTagging):
    """Bulk add/remove. Adding moves a transaction out of any other event."""
    if set(body.add) & set(body.remove):
        raise HTTPException(422, 'a transaction cannot be both added and removed')
    with db.connect(get_settings().db_path) as conn:
        require_event(conn, event_id)
        ids = body.add + body.remove
        if ids:
            known = {r[0] for r in conn.execute(
                f"SELECT transaction_id FROM transactions WHERE transaction_id IN ({','.join('?' * len(ids))})", ids)}
            if missing := [i for i in ids if i not in known]:
                raise HTTPException(404, f'unknown transaction {missing[0]}')
        now = db.utcnow()
        conn.executemany('UPDATE transactions SET event_id=?, updated_at=? WHERE transaction_id=?',
                         [(event_id, now, i) for i in body.add])
        conn.executemany('UPDATE transactions SET event_id=NULL, updated_at=? WHERE transaction_id=? AND event_id=?',
                         [(now, i, event_id) for i in body.remove])
        conn.commit()
    return {'added': len(body.add), 'removed': len(body.remove)}


@router.patch('/transactions/{transaction_id}/event')
async def set_transaction_event(transaction_id: str, body: TransactionEventPatch):
    with db.connect(get_settings().db_path) as conn:
        if body.event_id is not None:
            require_event(conn, body.event_id)
        cur = conn.execute('UPDATE transactions SET event_id=?, updated_at=? WHERE transaction_id=?',
                           (body.event_id, db.utcnow(), transaction_id))
        if cur.rowcount == 0:
            raise HTTPException(404, 'unknown transaction')
        conn.commit()
    return {'transaction_id': transaction_id, 'event_id': body.event_id}
