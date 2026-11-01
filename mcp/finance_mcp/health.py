"""Read-only classification health and cleanup helpers."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from . import data

PRIORITIES = ['rule_flagged', 'uncategorized', 'other_inflow', 'external_transfer_out', 'peer_payment', 'unmatched_transfer', 'split_merchant', 'large_unreviewed']
LARGE_UNREVIEWED = 100

def audit_reason(t):
    return ('rule_flagged' if t.get('review_rule') == 'needs_review' and not t.get('effectively_reviewed') else
            'uncategorized' if not t['category'] or t['category'] == 'UNCATEGORIZED' else
            'other_inflow' if t['flow_source'] == 'auto' and t['flow'] == 'other_inflow' else
            'external_transfer_out' if t['flow_source'] == 'auto' and t['flow'] == 'external_transfer_out' else
            'peer_payment' if t['flow_source'] == 'auto' and data._is_peer_payment(t) and t['category_source'] != 'override' else
            'unmatched_transfer' if t['flow_source'] == 'auto' and data._is_transfer_like(t) and t['flow'] != 'internal' else
            'large_unreviewed' if not t.get('effectively_reviewed') and abs(t['amount']) >= LARGE_UNREVIEWED else None)

def _rows(conn, cfg, month, person_id, books):
    first, last = data._month_bounds(month)
    if first.strftime('%Y-%m') != month: raise ValueError('month must be YYYY-MM')
    return data.load_classified(conn, cfg, first.isoformat(), last.isoformat(), person_id, books)

def _rules(conn):
    return [dict(conn.execute('SELECT merchant_normalized, category FROM category_overrides')),
            dict(conn.execute('SELECT merchant_normalized, flow FROM flow_rules')),
            dict(conn.execute('SELECT merchant_normalized, is_business FROM business_rules'))]

FIELDS = [('category_override', 'category', 'merchant_rule'), ('flow_override', 'flow', 'flow_rule'), ('business_override', 'effective_business', 'business_rule')]

def _health(conn, cfg, month, person_id, books):
    rows = _rows(conn, cfg, month, person_id, books)
    total = sum(abs(t['amount']) for t in rows)
    reviewed = [t for t in rows if t.get('effectively_reviewed')]
    reviewed_abs = sum(abs(t['amount']) for t in reviewed)
    issues = {}
    for t in rows:
        reason = audit_reason(t)
        if reason and reason != 'large_unreviewed':
            issue = issues.setdefault(reason, {'count': 0, 'abs': 0})
            issue['count'] += 1; issue['abs'] += abs(t['amount'])
    for issue in issues.values(): issue['abs'] = data._r(issue['abs'])
    issue_abs = sum(i['abs'] for i in issues.values())
    overrides = covered = 0
    rules = _rules(conn)
    from . import rules as transaction_rules
    conditional = transaction_rules.load_rules(conn)
    for t in rows:
        key = data.normalize_merchant(t['merchant'])
        winners = transaction_rules.winners(conditional, t)
        for (field, _, _), rule, action in zip(FIELDS, rules, ('category', 'flow', 'is_business')):
            if t.get(field) is not None:
                winner = winners[action]
                value = winner[action] if winner else rule.get(key)
                overrides += 1; covered += value == t[field]
    return {'month': month, 'txn_count': len(rows), 'total_abs': data._r(total),
            'reviewed': {'count': len(reviewed), 'abs': data._r(reviewed_abs), 'pct_by_amount': round(100 * reviewed_abs / total, 1) if total else 0},
            'issues': issues, 'issue_abs': data._r(issue_abs),
            'score': round(100 * (0.6 * (1 - issue_abs / total) + 0.4 * reviewed_abs / total)) if total else 100,
            'rule_coverage': {'overrides': overrides, 'covered': covered, 'pct': round(100 * covered / overrides, 1) if overrides else 0}}

def data_health(conn, cfg, month, person_id=None, books='personal'):
    """Score = round(100 * (0.6 * (1 - issue abs / total abs) + 0.4 * reviewed abs / total abs)); empty months score 100."""
    result = _health(conn, cfg, month, person_id, books)
    first, _ = data._month_bounds(month)
    previous = (first - timedelta(days=1)).strftime('%Y-%m')
    result['previous_month_score'] = _health(conn, cfg, previous, person_id, books)['score']
    return result

def cleanup_queue(conn, cfg, month, person_id=None, books='personal', limit=50):
    rows = [t for t in _rows(conn, cfg, month, person_id, books) if not t.get('effectively_reviewed')]
    rows.sort(key=lambda t: (PRIORITIES.index(audit_reason(t)) if audit_reason(t) else len(PRIORITIES), -abs(t['amount']), t['date']))
    return [{'transaction_id': t['transaction_id'], 'date': t['date'], 'merchant': t['merchant'], 'amount': t['amount'],
             'merchant_key': data.normalize_merchant(t['merchant']), 'reason': audit_reason(t) or 'unreviewed', 'category': {'code': t['category'], 'label': cfg.label(t['category'])},
             'category_source': t['category_source'], 'flow': t['flow'], 'flow_label': t['flow_label'], 'flow_source': t['flow_source'],
             'effective_business': t['effective_business'], 'reviewed': False} for t in rows[:max(0, limit)]]

def rule_suggestions(conn, cfg, person_id=None, books='personal', min_count=3):
    rows = data.load_classified(conn, cfg, person_id=person_id, books=books)
    groups = defaultdict(list)
    for t in rows: groups[data.normalize_merchant(t['merchant'])].append(t)
    suggestions, conflicts, conditional_suggestions = [], [], []
    from . import rules as rulelib
    conditional = rulelib.load_rules(conn)
    for key, group in groups.items():
        if not key: continue
        for (field, effective, kind), rules in zip(FIELDS, _rules(conn)):
            counts = Counter(t[field] for t in group if t.get(field) is not None)
            if len(counts) > 1: conflicts.append({'merchant': group[0]['merchant'], 'key': key, 'kind': kind, 'values': dict(counts)})
            for value, count in counts.items():
                action = {"merchant_rule": "category", "flow_rule": "flow", "business_rule": "is_business"}[kind]
                if count < min_count or key in rules or any(rulelib.winners(conditional, t)[action] for t in group if t.get(field) == value): continue
                affected = [t for t in group if t.get(field) is None and t[effective] != value]
                label = cfg.label(value) if kind == 'merchant_rule' else data.FLOW_LABELS.get(value, str(value)) if kind == 'flow_rule' else ('Business' if value else 'Personal')
                suggestions.append({'kind': kind, 'merchant': group[0]['merchant'], 'key': key, 'value': value, 'label': label, 'supporting_count': count, 'other_txns_affected': {'count': len(affected), 'abs': data._r(sum(abs(t['amount']) for t in affected))}})
        amounts = defaultdict(list)
        for t in group:
            amounts[(round(abs(t['amount']), 2), 'out' if t['amount'] > 0 else 'in')].append(t)
        for (amount, direction), subset in amounts.items():
            cats = {t['category'] for t in subset}
            others = [t for t in group if t not in subset]
            if len(subset) >= min_count and len(cats) == 1 and None not in cats and others and all(t['category'] != next(iter(cats)) for t in others):
                conditional_suggestions.append({'merchant': group[0]['merchant'], 'amount': amount, 'direction': direction, 'category': next(iter(cats)), 'count': len(subset), 'reason': 'Repeated amount and direction have a different category from other transactions.'})
    return {'suggestions': suggestions, 'conflicts': conflicts, 'conditional_suggestions': conditional_suggestions}
