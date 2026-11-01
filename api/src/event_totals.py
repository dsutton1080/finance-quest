"""Event totals, shared by the API and the read-only finance agent tools.

Pure sqlite + categorize helpers so the agent side needs no web framework.
"""
from .categorize import PFC_PRIMARY, effective_category, normalize_merchant


def tagged(conn, event_id=None):
    where, params = 't.event_id IS NOT NULL AND a.hidden = 0', []
    if event_id is not None:
        where += ' AND t.event_id = ?'
        params.append(event_id)
    return conn.execute(
        f"""SELECT t.account_id, t.event_id, t.date, t.amount, t.pending, t.category_override, t.merchant_name,
                   t.name, t.pfc_primary, t.business_override, a.person_id, a.is_business
            FROM transactions t JOIN accounts a ON a.account_id = t.account_id
            WHERE {where}""", params).fetchall()


def summarize(event, rows, rules, detail=False):
    """Integer cents throughout; pending charges are reported but not totalled."""
    spent = reimbursed = pending = 0
    count = 0
    by_category: dict[str, int] = {}
    by_person: dict[int, int] = {}
    from finance_mcp.rules import winners
    conditional = rules.get(None, [])
    for r in rows:
        r = dict(r)
        cents = int(round(r['amount'] * 100))
        count += 1
        if r['pending']:
            pending += cents
            continue
        if cents >= 0:
            spent += cents
            winner = winners(conditional, r)['category']
            cat, _ = effective_category(r['category_override'],
                                        winner['category'] if winner else rules.get(normalize_merchant(r['merchant_name'] or r['name'])),
                                        r['pfc_primary'])
            by_category[cat] = by_category.get(cat, 0) + cents
        else:
            reimbursed -= cents
        by_person[r['person_id']] = by_person.get(r['person_id'], 0) + cents
    out = {**dict(event), 'count': count, 'spent': spent / 100, 'reimbursed': reimbursed / 100,
           'net': (spent - reimbursed) / 100, 'pending': pending / 100}
    if detail:
        out['by_category'] = [{'category': c, 'label': PFC_PRIMARY.get(c, c.replace('_', ' ').title()),
                               'amount': v / 100}
                              for c, v in sorted(by_category.items(), key=lambda x: -x[1])]
        out['by_person'] = [{'person_id': p, 'amount': v / 100}
                            for p, v in sorted(by_person.items(), key=lambda x: -x[1])]
    return out


def category_rules(conn):
    from finance_mcp.rules import load_rules
    return {None: load_rules(conn), **{r['merchant_normalized']: r['category'] for r in conn.execute('SELECT * FROM category_overrides')}}
