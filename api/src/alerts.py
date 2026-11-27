"""Persistent, daily digest-safe alerts. No scheduler or network on import."""
import base64
import json
import logging
import os
import threading
import urllib.parse
import urllib.request
from datetime import date, timedelta

from fastapi import HTTPException
from . import db

log = logging.getLogger(__name__)

NTFY_URL = os.environ.get('NTFY_URL', 'http://localhost:8091').rstrip('/')
APP_URL = os.environ.get('APP_URL', 'http://localhost:8440')


def vapid_subject(app_url, override=None):
    """VAPID "sub" claim: an https URL or mailto:. py_vapid rejects URLs with a port, so use the bare host."""
    if override:
        return override
    if app_url.startswith('https://'):
        return 'https://' + urllib.parse.urlsplit(app_url).hostname
    return 'mailto:finance-quest@example.com'


VAPID_SUBJECT = vapid_subject(APP_URL, os.environ.get('VAPID_SUBJECT'))
PUSH_TTL_S = 12 * 3600
PUSH_BODY_MAX = 3000  # bytes; Web Push payloads are capped near 4 KB after encryption
TYPES = ('connection', 'sync_failure', 'bills', 'unusual', 'budgets', 'recap')


def validate_topic(topic):
    if os.environ.get('FQ_STAGING') == '1' and topic and not topic.startswith('fq-staging-test-'):
        raise HTTPException(422, 'Staging permits fq-staging-test-* topics only')


def publish(topic, title, message, tags=None, priority=3):
    # Inject a mock publisher in unit tests. Tests never call the network.
    if os.environ.get('PYTEST_CURRENT_TEST'):
        raise RuntimeError('Real ntfy publishing is disabled in tests')
    validate_topic(topic)
    body = dict(topic=topic, title=title, message=message, tags=tags or ['money_with_wings'], priority=priority, click=APP_URL)
    req = urllib.request.Request(NTFY_URL, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=8) as response:
        response.read()


# ---------- Web Push (notifications that open the home-screen app) ----------

_vapid_lock = threading.Lock()
_vapid_cache: dict[str, tuple] = {}


def vapid(db_path):
    """(Vapid key, base64url public key), generated on first use and kept in app_secrets."""
    with _vapid_lock:
        if db_path not in _vapid_cache:
            from cryptography.hazmat.primitives import serialization
            from cryptography.hazmat.primitives.asymmetric import ec
            from py_vapid import Vapid
            pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
            with db.connect(db_path) as conn:
                conn.execute("INSERT OR IGNORE INTO app_secrets VALUES('vapid_private_pem', ?)", (pem,))
                conn.commit()
                pem = conn.execute("SELECT value FROM app_secrets WHERE name='vapid_private_pem'").fetchone()[0]
            key = Vapid.from_pem(pem.encode())
            raw = key.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            _vapid_cache[db_path] = (key, base64.urlsafe_b64encode(raw).rstrip(b'=').decode())
        return _vapid_cache[db_path]


def push_send(db_path, sub, payload, session=None):
    """Returns 'ok', 'gone' (dead subscription; caller deletes it) or 'error' (failed this time)."""
    if session is None and os.environ.get('PYTEST_CURRENT_TEST'):
        raise RuntimeError('Real Web Push sending is disabled in tests')
    from pywebpush import WebPushException, webpush
    host = sub['endpoint'].split('/')[2] if '//' in sub['endpoint'] else '?'
    try:
        webpush({'endpoint': sub['endpoint'], 'keys': {'p256dh': sub['p256dh'], 'auth': sub['auth']}},
                json.dumps(payload, ensure_ascii=False),
                vapid_private_key=vapid(db_path)[0],
                vapid_claims={'sub': VAPID_SUBJECT},  # fresh dict: webpush caches aud/exp in it
                ttl=PUSH_TTL_S, headers={'Urgency': 'high'}, timeout=8, requests_session=session)
        return 'ok'
    except WebPushException as e:
        status = e.response.status_code if e.response is not None else None
        if status in (404, 410):
            return 'gone'
        log.warning('web push to %s failed: %s', host, status or e)
    except Exception as e:
        log.warning('web push to %s failed: %s', host, e)
    return 'error'


def push_body(message):
    raw = message.encode('utf-8')
    if len(raw) <= PUSH_BODY_MAX:
        return message
    return raw[:PUSH_BODY_MAX - 40].decode('utf-8', errors='ignore') + '… Open Finance Quest for details.'


def subscriptions(conn, pid):
    return [dict(r) for r in conn.execute('SELECT endpoint,p256dh,auth FROM push_subscriptions WHERE person_id=? ORDER BY created_at', (pid,))]


def reachable(conn, pid, topic):
    return bool(topic) or bool(conn.execute('SELECT 1 FROM push_subscriptions WHERE person_id=?', (pid,)).fetchone())


class NotConfigured(Exception):
    pass


def deliver(db_path, pid, topic, title, message, tags=None, priority=3, publisher=None, pusher=None):
    """Send to this person's subscribed phones; ntfy only when no phone is subscribed.

    One working phone is enough. If every phone failed temporarily, raise (no ntfy
    duplicate). Expired phones are removed and, if none remain, ntfy takes over in
    the same call. Returns 'push' or 'ntfy'.
    """
    pusher = pusher or (lambda sub, payload: push_send(db_path, sub, payload))
    with db.connect(db_path) as conn:
        subs = subscriptions(conn, pid)
    if subs:
        payload = {'title': title, 'body': push_body(message), 'url': '/'}
        results = [(s, pusher(s, payload)) for s in subs]
        gone = [s['endpoint'] for s, r in results if r == 'gone']
        if gone:
            with db.connect(db_path) as conn:
                conn.executemany('DELETE FROM push_subscriptions WHERE endpoint=?', [(e,) for e in gone])
                conn.commit()
        if any(r == 'ok' for _, r in results):
            return 'push'
        if any(r != 'gone' for _, r in results):
            raise RuntimeError('Web Push delivery failed')
    if not topic:
        raise NotConfigured()
    (publisher or publish)(topic, title, message, tags, priority)
    return 'ntfy'


def candidates(conn, cfg, pid, today):
    from finance_mcp import data, insights
    day = today.isoformat()
    events = []

    def add(kind, subject, period, message):
        events.append(dict(type=kind, subject=str(subject), period=period, message=message))

    business_accounts = {t['account_id'] for t in data.load_classified(conn,cfg,books='business')}
    # Business connections/expenses go to both, even when charged on a personal card.
    for i in conn.execute('SELECT i.item_id,i.institution_name,i.status,i.error_code,i.person_id,s.last_sync_status FROM items i LEFT JOIN sync_state s USING(item_id)'):
        has_business = conn.execute('SELECT 1 FROM accounts WHERE item_id=? AND is_business=1 AND hidden=0', (i['item_id'],)).fetchone()
        owners = {a['person_id'] for a in conn.execute('SELECT person_id FROM accounts WHERE item_id=? AND hidden=0', (i['item_id'],))}
        has_business = has_business or any(a['account_id'] in business_accounts for a in conn.execute('SELECT account_id FROM accounts WHERE item_id=? AND hidden=0', (i['item_id'],)))
        if i['person_id'] != pid and pid not in owners and not has_business:
            continue
        name = i['institution_name'] or 'Bank connection'
        if i['status'] != 'ok' or i['error_code'] == 'ITEM_LOGIN_REQUIRED':
            add('connection', i['item_id'], day, f'{name} needs attention. Reconnect in Settings.')
        if i['last_sync_status'] and i['last_sync_status'] not in ('ok', 'success'):
            add('sync_failure', i['item_id'], day, f'{name}: latest sync failed. Check Settings.')
    for books, owner in (('personal', pid), ('business', None)):
        prefix = 'Business · ' if books == 'business' else ''
        for r in data.recurring(conn, cfg, owner, books):
            due = r['next_due']
            if r['status'] == 'active' and r['flow'] not in data.book_rules.OWNER_FLOWS and due and day <= due <= (today+timedelta(days=3)).isoformat():
                amount = f"${r['amount']:,.2f}" if r['amount'] is not None else 'amount unavailable'
                add('bills', f"{books}:{r.get('account_id', r.get('owner'))}:{r['merchant']}:{r['frequency']}:{r['amount']}", due, f"{prefix}{r['merchant']}: {amount} due {due}.")
        txns = data.load_classified(conn, cfg, person_id=owner, books=books)
        for t in insights.unusual(txns, (today-timedelta(days=3)).isoformat(), day):
            add('unusual', t['transaction_id'], t['date'], f"{prefix}{t['merchant']}: ${t['amount']:,.2f} on {t['date']} ({t['reason']}).")
    month = day[:7]
    first, last = data._month_bounds(month)
    txns = data.load_classified(conn, cfg, first.isoformat(), min(day, last.isoformat()), pid)
    for b in conn.execute('SELECT * FROM budgets WHERE person_id=?', (pid,)):
        spent = sum(t['amount'] for t in txns if t['category'] == b['category'] and t['flow'] in insights.SPENDING)
        for threshold in (80, 100):
            if b['monthly_limit'] > 0 and spent >= b['monthly_limit'] * threshold / 100:
                add('budgets', f"{b['category']}:{threshold}", month, f"{cfg.label(b['category'])} reached {threshold}%: ${spent:,.2f} of ${b['monthly_limit']:,.2f}.")
    if today.day == 1:
        month = (today-timedelta(days=1)).isoformat()[:7]
        for books, owner, label in (('personal', pid, 'Your'), ('personal', None, 'Together'), ('business', None, 'Business')):
            r = insights.month_recap(conn, cfg, month, owner, books, today)
            t = r['totals']
            rate = f"{t['savings_rate']}%" if t['savings_rate'] is not None else 'n/a'
            add('recap', f'{books}:{owner}', month, f"{label} {month}: income ${t['income']:,.2f}, spending ${t['spending']:,.2f}, saved ${t['saved']:,.2f} ({rate})." + (' Partial bank coverage.' if r['coverage']['partial'] else ''))
    return events


def digest_parts(events):
    # Recaps only qualify on day 1, so include them before deferrable charges.
    order = {kind: i for i, kind in enumerate(('recap', 'connection', 'sync_failure', 'budgets', 'bills', 'unusual'))}
    events = sorted(events, key=lambda e: order.get(e.get('type'), 99))
    lines = []
    included = []
    for event in events:
        message = event['message']
        if len(message.encode('utf-8')) > 600:
            message = message.encode('utf-8')[:540].decode('utf-8', errors='ignore') + '… Open Finance Quest for details.'
        proposed = '\n'.join(lines + [message])
        if len(proposed.encode('utf-8')) > 3300:
            break
        lines.append(message)
        included.append(event)
    if len(lines) < len(events):
        lines.append(f"{len(events)-len(lines)} more alerts. Open Finance Quest to review details.")
    return '\n'.join(lines), included


def digest_message(events):
    return digest_parts(events)[0]


def run(db_path, cfg, today=None, publisher=None, pusher=None):
    """Reserve each day's digest before network I/O. A failed/uncertain send is
    not retried that day (at most one publish attempt). Unsent events can join
    the next day's digest if still relevant; successful events remain deduped.
    """
    today = today or db.local_today()
    day = today.isoformat()
    results = []
    with db.connect(db_path) as conn:
        prefs = [dict(r) for r in conn.execute('SELECT * FROM alert_preferences')]
    for pref in prefs:
        pid, topic = pref['person_id'], pref['topic']
        with db.connect(db_path) as conn:
            ok = reachable(conn, pid, topic)
        if not ok:
            results.append({'person_id': pid, 'status': 'not_configured'})
            continue
        if topic:
            validate_topic(topic)
        with db.connect(db_path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM alert_deliveries WHERE person_id=? AND day=?', (pid, day)).fetchone():
                results.append({'person_id': pid, 'status': 'daily_limit'})
                continue
            events = [e for e in candidates(conn, cfg, pid, today) if pref[e['type']] and not conn.execute('SELECT 1 FROM sent_alerts WHERE person_id=? AND type=? AND subject=? AND period=?', (pid,e['type'],e['subject'],e['period'])).fetchone()]
            # Collapse duplicate stream copies without collapsing different amounts/accounts.
            events = list({(e['type'],e['subject'],e['period']): e for e in events}.values())
            if not events:
                results.append({'person_id': pid, 'status': 'no_alerts'})
                continue
            conn.execute('INSERT INTO alert_deliveries VALUES(?,?,?,?)', (pid,day,'pending',db.utcnow()))
            conn.commit()
        message, included = digest_parts(events)
        try:
            via = deliver(db_path, pid, topic, 'Finance Quest · daily alerts', message, ['money_with_wings'], 4 if any(e['type'] in ('connection','sync_failure') for e in included) else 3, publisher, pusher)
        except Exception:
            with db.connect(db_path) as conn:
                conn.execute("UPDATE alert_deliveries SET status='failed' WHERE person_id=? AND day=?", (pid,day))
                conn.commit()
            results.append({'person_id':pid, 'status':'failed'})
            continue
        with db.connect(db_path) as conn:
            conn.executemany('INSERT OR IGNORE INTO sent_alerts VALUES(?,?,?,?,?)', [(pid,e['type'],e['subject'],e['period'],db.utcnow()) for e in included])
            conn.execute("UPDATE alert_deliveries SET status='sent' WHERE person_id=? AND day=?", (pid,day))
            conn.commit()
        results.append({'person_id':pid, 'status':'sent', 'via':via, 'alerts':len(included), 'deferred':len(events)-len(included)})
    return {'day': day, 'results': results}
