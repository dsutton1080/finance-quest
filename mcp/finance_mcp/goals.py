"""Read-only goal arithmetic shared by HTTP and both agent front ends."""
from datetime import date, datetime
import math
from src.db import local_today


def status(conn, person_id=None, books='personal', today=None, as_of=None):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='goals'").fetchone():
        return []
    today = today or local_today()
    who = ' AND g.person_id = ?' if person_id is not None and books == 'personal' else ''
    params = (books, person_id) if who else (books,)
    rows = conn.execute('SELECT g.*, p.name AS owner FROM goals g LEFT JOIN people p ON p.id=g.person_id WHERE g.books=?' + who + ' ORDER BY g.id', params)
    out = []
    for row in rows:
        g = dict(row)
        created = datetime.fromisoformat(g['created_at'])
        start = local_today(created) if created.tzinfo else created.date()
        if as_of and start.isoformat() > as_of:
            continue
        accts = [dict(a) for a in conn.execute('SELECT a.account_id, a.name, a.current_balance, a.type, a.hidden, a.is_business, a.person_id FROM goal_accounts ga JOIN accounts a USING(account_id) WHERE ga.goal_id=?', (g['id'],))]
        eligible = [a for a in accts if not a['hidden'] and bool(a['is_business']) == (books == 'business') and (g['person_id'] is None or a['person_id'] == g['person_id'])]
        logs = [dict(r) for r in conn.execute('SELECT id, amount, date, note FROM goal_contributions WHERE goal_id=? AND date<=? ORDER BY date DESC, id DESC', (g['id'], as_of or today.isoformat()))]
        known = True
        if g['source'] == 'manual':
            progress = sum(r['amount'] for r in logs)
        else:
            progress = 0
            known = bool(eligible) and len(eligible) == len(accts)
            for a in eligible:
                bal = a['current_balance']
                if as_of:
                    snap = conn.execute('SELECT current_balance FROM balance_snapshots WHERE account_id=? AND snapshot_date<=? ORDER BY snapshot_date DESC LIMIT 1', (a['account_id'], as_of)).fetchone()
                    bal = snap[0] if snap else None
                if bal is None:
                    known = False
                else:
                    progress += -bal if a['type'] in ('credit', 'loan') else bal
        g['progress'] = round(max(0, progress), 2) if known else None
        remaining = max(0, g['target_amount'] - max(0, progress))
        g.update(remaining=round(remaining, 2) if known else None, pct=round(max(0, progress) / g['target_amount'] * 100, 1) if known else None,
                 account_ids=[a['account_id'] for a in accts], contributions=logs,
                 coverage_note=None if known else 'Linked balance history is incomplete for this date; progress is unknown.',
                 required_monthly=None, on_track=None, status='No target date')
        if not known:
            g['status'] = 'Progress unavailable'
        elif remaining <= 0:
            g.update(status='Complete', on_track=True, required_monthly=0)
        elif g['target_date']:
            deadline = date.fromisoformat(g['target_date'])
            days = (deadline - today).days
            months = max(1, math.ceil(days / (365.25 / 12)))
            g['required_monthly'] = round(remaining / months, 2)
            duration = max(1, (deadline - start).days)
            elapsed = min(1, max(0, (today - start).days / duration))
            g['on_track'] = days >= 0 and progress >= g['target_amount'] * elapsed
            g['status'] = 'Overdue' if days < 0 else 'On track' if g['on_track'] else 'Behind schedule'
        out.append(g)
    return out
