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
