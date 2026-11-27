"""Purchase sharing: tell a partner when someone buys fast food or groceries.

Opt-in by the person whose purchases are shared. Runs after each sync (no
network on import). Each purchase alerts once: a pending charge and the posted
charge that replaces it share one key. Only purchases dated on or after the day
sharing was turned on qualify, so turning it on doesn't replay history.
"""
import json
from datetime import date, datetime, timedelta

from . import alerts, db

KINDS = {
    'fast_food': ('FOOD_AND_DRINK_FAST_FOOD', 'fast food'),
    'groceries': ('FOOD_AND_DRINK_GROCERIES', 'groceries'),
}
LOOKBACK_DAYS = 7  # purchases older than this are never alerted, even if they sync late
MAX_LINES = 8


def _terms(raw):
    return [t.lower() for t in json.loads(raw or '[]') if len(t.strip()) >= 3]


def settings(conn):
    rows = {r['person_id']: dict(r) for r in conn.execute('SELECT * FROM purchase_sharing')}
    out = []
    for p in conn.execute('SELECT id FROM people ORDER BY id'):
        r = rows.get(p['id'])
        out.append({
            'person_id': p['id'],
            'recipient_id': r['recipient_id'] if r else None,
            'fast_food': bool(r and r['fast_food']),
            'groceries': bool(r and r['groceries']),
            'extra_fast_food': json.loads(r['extra_fast_food']) if r else [],
            'extra_groceries': json.loads(r['extra_groceries']) if r else [],
            'enabled_at': r['enabled_at'] if r else None,
        })
    return out


def save(conn, pid, recipient_id, fast_food, groceries, extra_fast_food, extra_groceries, now=None):
    prev = conn.execute('SELECT fast_food, groceries, enabled_at, recipient_id FROM purchase_sharing WHERE person_id=?', (pid,)).fetchone()
    was_on = bool(prev and (prev['fast_food'] or prev['groceries']))
    on = fast_food or groceries
    enabled_at = prev['enabled_at'] if prev else None
    if on and (not was_on or prev['recipient_id'] != recipient_id):
        enabled_at = now or db.utcnow()  # a new recipient doesn't get the old backlog either
    conn.execute(
        'INSERT INTO purchase_sharing VALUES(?,?,?,?,?,?,?) ON CONFLICT(person_id) DO UPDATE SET '
        'recipient_id=excluded.recipient_id, fast_food=excluded.fast_food, groceries=excluded.groceries, '
        'extra_fast_food=excluded.extra_fast_food, extra_groceries=excluded.extra_groceries, enabled_at=excluded.enabled_at',
        (pid, recipient_id, int(fast_food), int(groceries), json.dumps(extra_fast_food), json.dumps(extra_groceries), enabled_at))


def matches(conn, share, today):
    """Qualifying purchases on the sharer's own accounts, oldest first, with a dedupe key."""
    start = max(db.local_today(datetime.fromisoformat(share['enabled_at'])), today - timedelta(days=LOOKBACK_DAYS))
    terms = {k: _terms(share[f'extra_{k}']) for k in KINDS}
    found = []
    rows = conn.execute(
        "SELECT t.transaction_id, t.pending_transaction_id, t.merchant_name, t.name, t.amount, t.pending, "
        "COALESCE(t.authorized_date, t.date) AS day, t.pfc_detailed, t.category_override "
        "FROM transactions t JOIN accounts a USING(account_id) "
        "WHERE a.person_id=? AND a.hidden=0 AND t.amount > 0 AND COALESCE(t.authorized_date, t.date) BETWEEN ? AND ? "
        "ORDER BY day, t.transaction_id",
        (share['person_id'], start.isoformat(), today.isoformat()))
    for t in rows:
        # A charge recategorized away from food by hand is no longer fast food or groceries.
        if t['category_override'] and t['category_override'] != 'FOOD_AND_DRINK':
            continue
        label = (t['merchant_name'] or t['name'] or '').strip()
        hay = f"{t['merchant_name'] or ''} {t['name'] or ''}".lower()
        for kind, (pfc, _) in KINDS.items():
            if share[kind] and (t['pfc_detailed'] == pfc or any(term in hay for term in terms[kind])):
                found.append({'key': t['pending_transaction_id'] or t['transaction_id'], 'kind': kind,
                              'merchant': label or 'Unknown merchant', 'amount': t['amount'], 'day': t['day']})
                break
    # A posted charge carries its pending charge's id as the key, so both collapse to one.
    return list({m['key']: m for m in found}.values())


def message(name, items):
    kinds = {i['kind'] for i in items}
    what = ' and '.join(KINDS[k][1] for k in KINDS if k in kinds)
    if len(items) == 1:
        i = items[0]
        title = f"{name} bought {what}"
        body = f"{i['merchant']}: ${i['amount']:,.2f} on {_day(i['day'])}"
    else:
        title = f"{name}: {len(items)} purchases ({what})"
        lines = [f"{i['merchant']}: ${i['amount']:,.2f} ({KINDS[i['kind']][1]}, {_day(i['day'])})" for i in items[:MAX_LINES]]
        if len(items) > MAX_LINES:
            lines.append(f"{len(items) - MAX_LINES} more. Open Finance Quest for details.")
        body = '\n'.join(lines)
    return title, body


def _day(iso):
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}"


def run(db_path, today=None, publisher=None, pusher=None):
    """Alert each recipient about new qualifying purchases. A failed send is
    released so the next run retries it (within the lookback window)."""
    today = today or db.local_today()
    results = []
    with db.connect(db_path) as conn:
        shares = [dict(r) for r in conn.execute(
            'SELECT s.*, p.name FROM purchase_sharing s JOIN people p ON p.id=s.person_id '
            'WHERE (s.fast_food=1 OR s.groceries=1) AND s.recipient_id IS NOT NULL AND s.enabled_at IS NOT NULL')]
    for share in shares:
        pid, rid = share['person_id'], share['recipient_id']
        with db.connect(db_path) as conn:
            pref = conn.execute('SELECT topic FROM alert_preferences WHERE person_id=?', (rid,)).fetchone()
            topic = pref['topic'] if pref else ''
            if not alerts.reachable(conn, rid, topic):
                results.append({'person_id': pid, 'recipient_id': rid, 'status': 'recipient_not_configured'})
                continue
            conn.execute('BEGIN IMMEDIATE')
            new = [m for m in matches(conn, share, today) if not conn.execute(
                'SELECT 1 FROM purchase_alerts WHERE person_id=? AND recipient_id=? AND purchase_key=?', (pid, rid, m['key'])).fetchone()]
            if not new:
                conn.rollback()
                results.append({'person_id': pid, 'recipient_id': rid, 'status': 'no_purchases'})
                continue
            # Reserve before network I/O so overlapping runs can't double-send.
            conn.executemany('INSERT INTO purchase_alerts VALUES(?,?,?,?)', [(pid, rid, m['key'], db.utcnow()) for m in new])
            conn.commit()
        if topic:
            alerts.validate_topic(topic)
        title, body = message(share['name'], new)
        try:
            via = alerts.deliver(db_path, rid, topic, title, body, ['hamburger'], 3, publisher, pusher)
        except Exception:
            with db.connect(db_path) as conn:
                conn.executemany('DELETE FROM purchase_alerts WHERE person_id=? AND recipient_id=? AND purchase_key=?', [(pid, rid, m['key']) for m in new])
                conn.commit()
            results.append({'person_id': pid, 'recipient_id': rid, 'status': 'failed', 'purchases': len(new)})
            continue
        results.append({'person_id': pid, 'recipient_id': rid, 'status': 'sent', 'via': via, 'purchases': len(new)})
    return {'day': today.isoformat(), 'results': results}
