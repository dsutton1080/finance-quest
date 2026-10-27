"""Read-only dashboard composition, reusing the public reports' accounting."""
import calendar
import logging
from datetime import timedelta
from fastapi import APIRouter, HTTPException
from . import db, networth
from .books import Books
from .config import get_settings

router = APIRouter()
SECTIONS = ('hero', 'month', 'upcoming', 'budgets', 'recent', 'accounts', 'goals')


@router.get('/dashboard')
async def dashboard(person: int | None = None, books: Books = 'personal', sections: str | None = None):
    from . import main, elevate
    person = None if books == 'business' else main._person(get_settings(), person)
    selected = list(dict.fromkeys(sections.split(','))) if sections is not None else list(SECTIONS)
    if not selected or any(s not in SECTIONS for s in selected):
        raise HTTPException(422, 'Unknown dashboard section')
    today = db.local_today()
    first = today.replace(day=1)
    prior_end = first - timedelta(days=1)
    prior_start = prior_end.replace(day=1)
    prior_end = prior_end.replace(day=min(today.day, prior_end.day))
    path = get_settings().db_path
    account_cache = None

    async def account_rows():
        nonlocal account_cache
        if account_cache is None:
            account_cache = (await main.accounts(person, books))['accounts']
        return account_cache

    def total(rows, field='current_balance'):
        known = [r[field] for r in rows if r[field] is not None]
        return round(sum(known), 2) if known or not rows else None

    async def section(name):
        if name == 'accounts':
            return {'accounts': await account_rows()}
        if name == 'hero':
            rows = await account_rows()
            days = today.day - 1
            comparison = networth.comparison(path, days, person, books)
            cash = [a for a in rows if a['type'] == 'depository']
            balances = [{**a, 'usable': a['current_balance'] if a['current_balance'] is not None else a['available_balance']} for a in cash]
            people = (await main.people())['people']
            def net(rows):
                values = [(-1 if a['type'] in ('credit', 'loan') else 1) * a['current_balance']
                          for a in rows if a['current_balance'] is not None and a['type'] in networth.ASSET_TYPES + networth.LIABILITY_TYPES]
                return round(sum(values), 2) if values else None
            profit = (await main.business_profit_and_loss(first.isoformat(), today.isoformat()))['net_profit'] if books == 'business' else None
            return {'net_worth': net(rows),
                    'cash_balance': total(balances, 'usable'),
                    'cash_fallback_count': sum(a['current_balance'] is None and a['available_balance'] is not None for a in cash),
                    'missing_balance_count': sum(a['current_balance'] is None for a in rows),
                    'card_balances': total([a for a in rows if a['type'] == 'credit']),
                    'invested': total([a for a in rows if a['type'] == 'investment']),
                    'profit': profit, 'split': [{'person_id': p['id'], 'net': net([a for a in rows if a['person_id'] == p['id']])} for p in people],
                    **comparison}
        if name == 'month':
            current = await main.money_flow(first.isoformat(), today.isoformat(), person, books)
            prior = await main.money_flow(prior_start.isoformat(), prior_end.isoformat(), person, books)
            return {'current': current, 'prior': prior, 'day': today.day,
                    'days': calendar.monthrange(today.year, today.month)[1], 'prior_month': prior_start.strftime('%Y-%m')}
        if name == 'upcoming':
            streams = (await main.recurring_list(False, person, books))['streams']
            last = today + timedelta(days=6)  # today plus six days = seven calendar days
            rows = [s for s in streams if s['is_active'] and s['status'] != 'possibly_cancelled'
                    and s['user_status'] != 'ignored' and not (s.get('flow') or '').startswith('owner_')
                    and s['next_due_date'] and today.isoformat() <= s['next_due_date'] <= last.isoformat()]
            rows.sort(key=lambda s: (s['next_due_date'], s['stream_id']))
            amounts = [s['last_amount'] if s['last_amount'] is not None else s['average_amount'] for s in rows]
            return {'streams': rows, 'total': round(sum(a for a in amounts if a is not None), 2),
                    'unestimated_count': sum(a is None for a in amounts), 'today': today.isoformat(), 'end': last.isoformat()}
        if name == 'budgets':
            return await main.budgets(first.strftime('%Y-%m'), person, books)
        if name == 'recent':
            return await main.transactions(limit=5, offset=0, person=person, books=books)
        if name == 'goals':
            return elevate.goals_list(person, books)

    result = {'as_of': today.isoformat(), 'sections': {}, 'errors': {}}
    for name in selected:
        try:
            result['sections'][name] = await section(name)
        except Exception:
            logging.getLogger('finance-quest').exception('Dashboard section failed: %s', name)
            result['errors'][name] = 'Could not load this card. Please retry.'
    return result
