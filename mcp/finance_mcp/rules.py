"""Matching and field-by-field precedence for conditional transaction rules."""
from src.categorize import normalize_merchant
from src.flows import compatible

CONDITIONS = ('amount_min', 'amount_max', 'direction', 'account_id')
ACTIONS = ('category', 'is_business', 'flow', 'review')


def matches(rule, transaction):
    amount = transaction['amount']
    if rule['merchant_normalized'] != normalize_merchant(transaction.get('merchant_name') or transaction.get('name')):
        return False
    if rule.get('amount_min') is not None and abs(amount) < rule['amount_min']:
        return False
    if rule.get('amount_max') is not None and abs(amount) > rule['amount_max']:
        return False
    if rule.get('direction') == 'out' and amount <= 0:
        return False
    if rule.get('direction') == 'in' and amount >= 0:
        return False
    return rule.get('account_id') is None or rule['account_id'] == transaction.get('account_id')


def winners(rules, transaction):
    matched = sorted((r for r in rules if matches(r, transaction)),
                     key=lambda r: (-r['priority'], -sum(r.get(k) is not None for k in CONDITIONS), r['id']))
    return {field: next((r for r in matched if r.get(field) is not None and
                         (field != 'flow' or compatible(r[field], transaction['amount']))), None)
            for field in ACTIONS}


def load_rules(conn):
    return [dict(row) for row in conn.execute('SELECT * FROM transaction_rules')]


def apply(row, conditional, categories, business, flows):
    from src import books
    from src.categorize import effective_category
    w = winners(conditional, row)
    key = normalize_merchant(row.get('merchant_name') or row.get('name'))
    books.annotate(row, business, w['is_business'])
    c, f, r = w['category'], w['flow'], w['review']
    row['category_rule_id'] = c['id'] if c else None
    row['category'], row['category_source'] = effective_category(row.get('category_override'), c['category'] if c else categories.get(key), row.get('pfc_primary'))
    row['flow_rule'] = f['flow'] if f else flows.get(key)
    row['flow_rule_id'] = f['id'] if f else None
    row['review_rule'] = r['review'] if r else None
    row['review_rule_id'] = r['id'] if r else None
    reviewed = row.get('reviewed_at')
    row['effectively_reviewed'] = bool(reviewed or row['review_rule'] == 'mark_reviewed')
    if row['review_rule'] == 'needs_review' and (not reviewed or reviewed < r['updated_at']):
        row['effectively_reviewed'] = False
    return row

from src.categorize import is_valid_category
from src.flows import OVERRIDABLE_FLOWS

def validate(conn, draft):
    import math
    v = {**dict(name=None, amount_min=None, amount_max=None, direction=None, account_id=None, category=None, is_business=None, flow=None, review=None, priority=0), **draft}
    v.pop('id', None)
    v['merchant_normalized'] = normalize_merchant(v['merchant_normalized'])
    if not v['merchant_normalized']:
        raise ValueError('merchant_normalized is required')
    if v['category'] is not None and not is_valid_category(v['category']):
        raise ValueError('Invalid category')
    if v['direction'] not in (None, 'out', 'in'):
        raise ValueError('Invalid direction')
    if v['flow'] is not None and (v['flow'] not in OVERRIDABLE_FLOWS or (v['direction'] and not compatible(v['flow'], 1 if v['direction'] == 'out' else -1))):
        raise ValueError('Invalid or incompatible flow')
    for field in ('amount_min', 'amount_max'):
        if v[field] is not None and (not math.isfinite(v[field]) or v[field] < 0):
            raise ValueError(f'{field} must be nonnegative')
    if v['amount_min'] is not None and v['amount_max'] is not None and v['amount_min'] > v['amount_max']:
        raise ValueError('amount_min must not exceed amount_max')
    if v['review'] not in (None, 'mark_reviewed', 'needs_review'):
        raise ValueError('Invalid review action')
    if all(v[k] is None for k in ('category', 'is_business', 'flow', 'review')):
        raise ValueError('At least one action is required')
    if v['account_id'] is not None and not conn.execute('SELECT 1 FROM accounts WHERE account_id=?', (v['account_id'],)).fetchone():
        raise ValueError('Unknown account_id')
    if v['is_business'] is not None:
        v['is_business'] = int(v['is_business'])
    return v



def preview(conn, cfg, draft_dict, rule_id=None):
    from . import data
    from src.db import utcnow
    value = validate(conn, draft_dict)
    def rows(conditional):
        result = data._load_txns(conn, conditional_rules=conditional, include_hidden=True, include_pending=False)
        data.classify(result, cfg)
        return result
    rules = load_rules(conn)
    previous = next((r for r in rules if r['id'] == rule_id), None) if rule_id is not None else None
    if rule_id is not None and previous is None:
        raise ValueError('unknown rule')
    now = utcnow()
    value.update(id=rule_id if rule_id is not None else max((r['id'] for r in rules), default=0) + 1, created_at=previous['created_at'] if previous else now, updated_at=now)
    before = rows(rules)
    after = rows([r for r in rules if r['id'] != value['id']] + [value])
    pairs = [(a, b) for a, b in zip(before, after) if matches(value, a)]
    keys = {'category': 'category', 'business': 'effective_business', 'flow': 'flow', 'review': 'effectively_reviewed'}
    changes = {k: sum(a.get(f) != b.get(f) for a, b in pairs) for k, f in keys.items()}
    overridden = sum(any(value[action] is not None and a.get(override) is not None for action, override in [('category','category_override'), ('is_business','business_override'), ('flow','flow_override')]) or (value['review'] is not None and a.get('reviewed_at') is not None and (value['review'] == 'mark_reviewed' or a['reviewed_at'] >= value['updated_at'])) for a, _ in pairs)
    def values(row):
        return {k: row.get(k) for k in ('category', 'effective_business', 'flow', 'effectively_reviewed')}
    sample = [dict(transaction_id=a['transaction_id'], date=a['date'], merchant=a['merchant'], amount=a['amount'], before=values(a), after=values(b)) for a, b in sorted(pairs, key=lambda p: (p[0]['date'], p[0]['transaction_id']), reverse=True)[:10]]
    return dict(match_count=len(pairs), total_abs=round(sum(abs(a['amount']) for a, _ in pairs), 2), changes=changes, overridden_count=overridden, sample=sample)
