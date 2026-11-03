"""Monthly recap and unusual charges, using the same settled flows as cashflow."""
from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from . import data, goals
from .data import normalize_merchant

SPENDING = ('spending', 'card_payment_unlinked')


def unusual(txns, start, end):
    history = defaultdict(list)
    out = []
    # Same-day charges never establish a prior baseline for one another.
    for t in sorted(txns, key=lambda t: (t['date'], t['transaction_id'])):
        if t['flow'] not in SPENDING or t['amount'] <= 0:
            continue
        key = normalize_merchant(t['merchant'])
        prior = [amount for day, amount in history[key] if day < t['date']]
        typical = median(prior) if len(prior) >= 3 else None
        large = t['amount'] > 250
        relative = typical is not None and t['amount'] > 3 * typical
        if start <= t['date'] <= end and (large or relative):
            out.append({k: t[k] for k in ('transaction_id','date','merchant','amount','person_id','owner')} | {'typical': typical, 'reason': 'Over $250' if large else 'Over 3× typical charge'})
        history[key].append((t['date'], t['amount']))
    return sorted(out, key=lambda t: (-t['amount'], t['transaction_id']))


def month_recap(conn, cfg, month=None, person_id=None, books='personal', today=None):
    today = today or data.local_today()
    month = month or (today.replace(day=1) - timedelta(days=1)).isoformat()[:7]
    first, last = data._month_bounds(month)
    if first.strftime('%Y-%m') != month:
        raise ValueError('month must be YYYY-MM')
    prev_first, prev_last = data._month_bounds((first - timedelta(days=1)).isoformat()[:7])
    start, end = first.isoformat(), last.isoformat()
    flow = data.money_flow(conn, cfg, start, end, person_id, books)
    prior_flow = data.money_flow(conn, cfg, prev_first.isoformat(), prev_last.isoformat(), person_id, books)
    txns = data.load_classified(conn, cfg, person_id=person_id, books=books)
    current = [t for t in txns if start <= t['date'] <= end]
    previous = [t for t in txns if prev_first.isoformat() <= t['date'] <= prev_last.isoformat()]

    # Keep this in integer cents just like money_flow: the calendar must add up
    # to the recap's spending total even when source amounts are binary floats.
    daily_cents = defaultdict(int)
    daily_count = defaultdict(int)
    daily_category_cents = defaultdict(lambda: defaultdict(int))
    cents = lambda value: int(round(value * 100))
    for txn in current:
        if txn['flow'] not in SPENDING:
            continue
        day, amount = txn['date'], cents(txn['amount'])
        daily_cents[day] += amount
        daily_count[day] += 1
        # Refunds net the day total, but cannot make a category its top spend.
        if amount > 0:
            daily_category_cents[day][txn['category']] += amount
    daily = []
    weekday_cents = [0] * 7
    weekday_days = [0] * 7
    day = first
    while day <= last:
        key = day.isoformat()
        weekday = (day.weekday() + 1) % 7  # Python is Monday-first; API is Sunday-first.
        spent = daily_cents[key]
        categories = daily_category_cents[key]
        top_category = max(categories, key=lambda category: (categories[category], category)) if categories and max(categories.values()) > 0 else None
        daily.append({'date': key, 'spent': spent / 100, 'count': daily_count[key],
                      'top_category': cfg.label(top_category) if top_category else None})
        weekday_cents[weekday] += spent
        weekday_days[weekday] += 1
        day += timedelta(days=1)
    weekdays = [{'weekday': weekday, 'total': weekday_cents[weekday] / 100,
                 'avg': round(weekday_cents[weekday] / weekday_days[weekday] / 100, 2),
                 'days': weekday_days[weekday]}
                for weekday in range(7)]

    def ranked(field):
        a, b = defaultdict(float), defaultdict(float)
        labels = {}
        for bucket, rows in ((a, current), (b, previous)):
            for t in rows:
                if t['flow'] in SPENDING:
                    key = normalize_merchant(t['merchant']) if field == 'merchant' else t['category']
                    labels[key] = t['merchant'] if field == 'merchant' else cfg.label(key)
                    bucket[key] += t['amount']
        return [{'key': k, 'label': labels[k], 'amount': round(a[k], 2), 'prior': round(b[k], 2), 'delta': round(a[k]-b[k], 2)} for k in sorted(set(a) | set(b), key=lambda k: (-a[k], k))][:10]

    budget_rows = []
    if books == 'personal':
        who = ' WHERE person_id=?' if person_id is not None else ''
        params = (person_id,) if who else ()
        # Per-owner spending is deliberate: Together must not hide one person's overrun.
        for b in conn.execute('SELECT * FROM budgets' + who + ' ORDER BY person_id, category', params):
            scoped = data.load_classified(conn, cfg, start, end, b['person_id'], books)
            spent = round(sum(t['amount'] for t in scoped if t['flow'] in SPENDING and t['category'] == b['category']), 2)
            budget_rows.append({'person_id': b['person_id'], 'category': b['category'], 'label': cfg.label(b['category']), 'limit': b['monthly_limit'], 'spent': spent, 'met': spent <= b['monthly_limit']})
    from src.recurring import _price_flags
    who = ' AND a.person_id=?' if person_id is not None and books == 'personal' else ''
    params = (person_id,) if who else ()
    rows = [dict(r) for r in conn.execute('SELECT r.*,a.is_business FROM recurring_streams r JOIN accounts a USING(account_id) WHERE a.hidden=0 AND r.user_status!=\'ignored\'' + who, params)]
    all_rows = data._load_txns(conn)
    data.classify(all_rows, cfg)
    flows = {t['transaction_id']:t['flow'] for t in all_rows}
    rules = data.book_rules.rules(conn)
    for r in rows:
        r.update(data.book_rules.stream_state(conn,r,rules,flows))
    rows = data._drop_duplicate_streams([r for r in rows if data.book_rules.in_books(r,books) and r['flow'] not in data.book_rules.OWNER_FLOWS])
    new, rises = [], []
    for r in rows:
        matches = [t for t in txns if t['flow'] in SPENDING and t['amount'] > 0 and t['account_id'] == r['account_id'] and normalize_merchant(r['merchant_name']) in {normalize_merchant(t['merchant']), normalize_merchant(t['name'])} and (not r['first_date'] or t['date'] >= r['first_date'])]
        matches.sort(key=lambda t:(t['date'],t['transaction_id']))
        first_observed = min([t['date'] for t in matches] + ([r['first_date']] if r['first_date'] else []), default=None)
        if first_observed and start <= first_observed <= end:
            new.append({'stream_id':r['stream_id'], 'merchant':r['merchant_name'], 'amount':next((t['amount'] for t in reversed(matches) if t['date']<=end),r['last_amount'])})
        for i,t in enumerate(matches):
            if not start <= t['date'] <= end:
                continue
            flag,pct = _price_flags(t['amount'], matches[i-1]['amount'] if i else None, [t['amount'] for t in matches[:i+1]], r['pfc_primary'],r['pfc_detailed'],r['frequency'])
            if flag:
                rises.append({'stream_id':r['stream_id']+':'+t['transaction_id'], 'merchant':r['merchant_name'], 'amount':t['amount'], 'price_increase_pct':pct, 'date':t['date']})
    t, p = flow['totals'], prior_flow['totals']
    return {'month': month, 'start': start, 'end': end, 'books': books, 'person_id': person_id,
            'totals': t, 'prior_totals': p, 'deltas': {k: round(t[k]-p[k], 2) if t[k] is not None and p[k] is not None else None for k in t},
            'daily': daily, 'weekdays': weekdays,
            'top_categories': ranked('category'), 'top_merchants': ranked('merchant'),
            'unusual_charges': unusual(txns, start, end), 'budgets': budget_rows,
            'goals': goals.status(conn, person_id, books, today=last, as_of=end),
            'new_recurring': new, 'price_increases': rises, 'coverage': flow['coverage'], 'prior_coverage': prior_flow['coverage'],
            'notes': ['Saved = income − spending − transfers out; includes investing.', 'Budgets use current limits, not historical limits. Goal progress uses contributions or the latest available snapshot through month end.', 'Recurring changes reflect currently detected streams and available charge history.']}
