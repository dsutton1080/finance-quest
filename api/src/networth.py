from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from . import db

ASSET_TYPES = ("depository", "investment")
LIABILITY_TYPES = ("credit", "loan")


def series(db_path: str, days: int, person_id: int | None = None, books: str = "personal") -> list[dict[str, Any]]:
    """Daily net-worth series from balance_snapshots, with today's point taken
    from live account balances. Hidden accounts are excluded throughout.
    person_id limits it to that person's accounts."""
    points, _ = _account_points(db_path, days, person_id, books)
    return [_totals(d, rows) for d, rows in sorted(points.items())]


def _account_points(db_path, days, person_id, books):
    start = (db.local_today() - timedelta(days=days)).isoformat()
    today = db.local_today().isoformat()
    if books == 'business':
        person_id = None
    who = '' if person_id is None else ' AND a.person_id = ?'
    params = (int(books == 'business'),) + (() if person_id is None else (person_id,))
    with db.connect(db_path) as conn:
        accts = {r['account_id']: dict(r) for r in conn.execute(
            "SELECT a.account_id,a.type,a.current_balance,p.name AS owner FROM accounts a LEFT JOIN people p ON p.id=a.person_id WHERE a.hidden=0 AND a.is_business=? AND a.type IN ('depository','investment','credit','loan')" + who, params)}
        rows = conn.execute(
            "SELECT s.account_id,s.snapshot_date,s.current_balance FROM balance_snapshots s JOIN accounts a USING(account_id) WHERE s.snapshot_date>=? AND s.snapshot_date<=? AND a.hidden=0 AND a.is_business=? AND a.type IN ('depository','investment','credit','loan')" + who,
            (start,today,*params)).fetchall()
    points = {}
    for r in rows:
        if r['current_balance'] is not None:
            points.setdefault(r['snapshot_date'], {})[r['account_id']] = (accts[r['account_id']]['type'],r['current_balance'])
    live = {k:(a['type'],a['current_balance']) for k,a in accts.items() if a['current_balance'] is not None}
    if live:
        points[today] = live
    return points, accts


def _totals(day, rows):
    totals = {'assets':0.0,'liabilities':0.0}
    for kind, amount in rows.values():
        _accumulate(totals,kind,amount)
    return {'date':day, 'assets':round(totals['assets'],2), 'liabilities':round(totals['liabilities'],2),
            'net':round(totals['assets']-totals['liabilities'],2)}


def comparison(db_path, days, person_id=None, books='personal'):
    """A chart over the intersection of accounts present at every point.
    No interpolation, backfilling or growth inferred from newly linked accounts.
    """
    points, accts = _account_points(db_path,days,person_id,books)
    ordered = sorted(points)
    common = set.intersection(*(set(points[d]) for d in ordered)) if ordered else set()
    comparable = [_totals(d,{k:points[d][k] for k in common}) for d in ordered] if common else []
    events = []
    for previous, current in zip(ordered,ordered[1:]):
        before, after = set(points[previous]),set(points[current])
        for ids, verb in ((after-before,'added'),(before-after,'missing')):
            owners = sorted({accts[k]['owner'] or 'Unknown owner' for k in ids})
            for owner in owners:
                count = sum(accts[k]['owner'] == owner for k in ids)
                events.append({'date':current,'owner':owner,'count':count,'kind':verb,
                               'note':f"{owner}'s accounts {verb} {current} ({count})."})
    return {'coverage_changes':events, 'comparable_series':comparable,
            'comparable_account_count':len(common), 'current_account_count':len(points[ordered[-1]]) if ordered else 0,
            'comparable_change': round(comparable[-1]['net']-comparable[0]['net'],2) if len(comparable)>1 else None,
            'comparison_note':'Change and chart use only accounts with balances at every plotted date. Newly covered accounts are excluded from growth; current net worth includes all available balances.'}


def _accumulate(day: dict[str, float], acct_type: str, total: float | None) -> None:
    if total is None:
        return
    if acct_type in ASSET_TYPES:
        day["assets"] += total
    elif acct_type in LIABILITY_TYPES:
        day["liabilities"] += total


def coverage(db_path: str, days: int, person_id: int | None = None, books: str = "personal") -> dict[str, Any]:
    """History bounds for the same visible accounts as the chart, independent of range."""
    if books == "business":
        person_id = None
    who = "" if person_id is None else " AND a.person_id = ?"
    extra = () if person_id is None else (person_id,)
    today = db.local_today()
    with db.connect(db_path) as conn:
        first = conn.execute(
            """SELECT MIN(s.snapshot_date) FROM balance_snapshots s
               JOIN accounts a USING(account_id) WHERE a.hidden = 0
               AND a.is_business = ? AND s.snapshot_date <= ?
               AND a.type IN ('depository', 'investment', 'credit', 'loan')""" + who,
            (int(books == "business"), today.isoformat(), *extra),
        ).fetchone()[0]
    start = today - timedelta(days=days)
    quality = []
    if first:
        points, accts = _account_points(db_path, days, person_id, books)
        expected = len(accts)
        for offset in range((today - start).days + 1):
            day = (start + timedelta(days=offset)).isoformat()
            if day == today.isoformat():
                continue  # live balances are intentionally today's complete point
            count = len(points.get(day, {}))
            if count == 0:
                quality.append({"date": day, "kind": "missing", "account_count": 0, "expected_account_count": expected})
            elif count < expected:
                quality.append({"date": day, "kind": "partial", "account_count": count, "expected_account_count": expected})
    return {"history_start": first, "as_of": today.isoformat(),
            "window_start": start.isoformat(), "snapshot_quality": quality}
