from test_people import tools
from src import db


def test_health_queue_and_rules(tools):
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("DELETE FROM transactions")
        for i, amount, category, reviewed in [(1, 100, None, None), (2, 50, 'FOOD_AND_DRINK', 'yes'), (3, 25, 'FOOD_AND_DRINK', None), (4, 10, None, None)]:
            c.execute("INSERT INTO transactions (transaction_id,account_id,amount,date,name,merchant_name,pfc_primary,category_override,reviewed_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)", (str(i), 'a-d', amount, '2026-09-01', 'Shop', 'Shop', 'FOOD_AND_DRINK', category, reviewed, 'x'))
        c.execute("UPDATE transactions SET pfc_primary=NULL WHERE transaction_id='4'")
        c.commit()
    result = tools.data_health('2026-09')
    assert result['previous_month_score'] == 100
    assert 'split_merchant' not in result['issues'] and 'large_unreviewed' not in result['issues']
    assert result['score'] == 68
    queue = tools.cleanup_queue('2026-09')['items']
    assert queue[0]['merchant_key'] == 'shop'
    assert '2' not in [x['transaction_id'] for x in queue]
    assert queue[-1]['transaction_id'] == '3'
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET category_override='FOOD_AND_DRINK' WHERE transaction_id='1'")
        c.execute("UPDATE transactions SET pfc_primary='ENTERTAINMENT' WHERE transaction_id='4'")
        c.commit()
    suggestion = tools.suggest_rules()['suggestions'][0]
    assert suggestion['supporting_count'] == 3
    assert suggestion['other_txns_affected'] == {'count': 1, 'abs': 10}
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("INSERT INTO category_overrides (merchant_normalized,category,created_at) VALUES ('shop','FOOD_AND_DRINK','x')")
        c.commit()
    assert not tools.suggest_rules()['suggestions']
    assert tools.data_health('2026-09')['rule_coverage']['covered'] == 3
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET category_override='ENTERTAINMENT' WHERE transaction_id='1'")
        c.commit()
    assert tools.suggest_rules()['conflicts']


def test_conditional_review_health(tools):
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute('DELETE FROM transactions')
        c.execute("INSERT INTO transactions (transaction_id, account_id, amount, date, name, pfc_primary, updated_at) VALUES ('review-rule', 'a-d', 100, '2026-09-01', 'Shop', 'FOOD_AND_DRINK', 'x')")
        c.execute("INSERT INTO transaction_rules (merchant_normalized, review, created_at, updated_at) VALUES ('shop', 'mark_reviewed', '2026-01-01', '2026-01-02')")
        c.commit()
    assert tools.data_health('2026-09')['reviewed']['pct_by_amount'] == 100
    assert not tools.cleanup_queue('2026-09')['items']
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transaction_rules SET review='needs_review'")
        c.execute("UPDATE transactions SET reviewed_at='2026-01-01'")
        c.commit()
    assert tools.cleanup_queue('2026-09')['items'][0]['reason'] == 'rule_flagged'
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute("UPDATE transactions SET reviewed_at='2026-01-03'")
        c.commit()
    assert not tools.cleanup_queue('2026-09')['items']


def test_conditional_suggestion(tools):
    with db.connect(str(tools.CFG.db_path)) as c:
        c.execute('DELETE FROM transactions')
        for i in range(4):
            c.execute("INSERT INTO transactions (transaction_id,account_id,amount,date,name,merchant_name,pfc_primary,updated_at) VALUES (?,?,?,?,?,?,?,?)", (str(i), 'a-d', 150 if i < 3 else 20, '2026-09-01', 'Zelle', 'Zelle', 'RENT_AND_UTILITIES' if i < 3 else 'FOOD_AND_DRINK', 'x'))
        c.commit()
    assert any(s['amount'] == 150 and s['count'] == 3 and s['direction'] == 'out' for s in tools.suggest_rules()['conditional_suggestions'])
