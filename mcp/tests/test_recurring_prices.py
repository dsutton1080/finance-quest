"""The agent must not repeat stale database price flags."""
from finance_mcp import data
from src import db
from test_people import tools


def test_agent_recomputes_price_claims_read_only(tools):
    with db.connect(tools.CFG.db_path) as c:
        for name, amounts, category in [('Subscription', [10, 10, 12], 'ENTERTAINMENT'),
                                        ('Utility', [118.40, 97.65, 131.2], 'RENT_AND_UTILITIES')]:
            c.executemany("""INSERT INTO transactions(transaction_id,account_id,amount,date,
                name,merchant_name,pfc_primary,updated_at) VALUES (?, 'a-d', ?, ?, ?, ?, ?, 'x')""",
                [(f'{name}-{i}', amount, f'2026-0{i+6}-05', name, name, category) for i, amount in enumerate(amounts)])
            c.execute("""INSERT INTO recurring_streams(stream_id,source,account_id,merchant_name,
                frequency,last_amount,previous_amount,first_date,last_date,next_due_date,pfc_primary,
                price_increased,price_increase_pct,updated_at)
                VALUES (?, 'plaid', 'a-d', ?, 'MONTHLY', ?, ?, '2026-06-05', '2026-08-05',
                '2099-01-01', ?, 1, 9999, 'x')""", (name, name.lower(), amounts[-1], amounts[-2], category))
        c.commit()
    conn = data.connect(tools.CFG.db_path)  # read-only, token-blocking authorizer
    rows = {r['merchant']: r for r in data.recurring(conn, tools.CFG)}
    assert rows['subscription']['price_increase_pct'] == 20
    assert rows['utility']['price_increase_pct'] is None
    assert rows['subscription']['monthly_equivalent'] == 12
    assert rows['subscription']['display_name'] == 'Subscription'
    assert conn.execute("SELECT price_increase_pct FROM recurring_streams WHERE stream_id='Utility'").fetchone()[0] == 9999
    conn.close()


def test_agent_frequency_factors_match_app():
    from src.recurring import MONTHLY_FACTOR, monthly_equivalent
    assert data.MONTHLY_FACTOR is MONTHLY_FACTOR
    for cadence, factor in MONTHLY_FACTOR.items():
        assert monthly_equivalent({'frequency': cadence, 'last_amount': 120}) == 120 * factor


def test_descriptor_alias_dedupes_only_same_account_cadence_and_date():
    plaid = {'source': 'plaid', 'account_id': 'a', 'merchant_name': 'acme mortgage ach pmt',
             'description': 'ACME-MORTGAGE ACH PMT', 'frequency': 'MONTHLY',
             'last_amount': 2987.40, 'last_date': '2026-10-01'}
    local = {**plaid, 'source': 'heuristic', 'merchant_name': 'acme home loan servicing'}
    assert data._drop_duplicate_streams([plaid, local]) == [plaid]
    for change in [{'account_id': 'b'}, {'frequency': 'QUARTERLY'}, {'last_date': '2026-09-01'}, {'last_amount': 100}]:
        changed = {**local, **change}
        assert data._drop_duplicate_streams([plaid, changed]) == [plaid, changed]


def test_distinct_bills_survive_broad_merchant_match():
    plaid = {'source': 'plaid', 'account_id': 'a', 'merchant_name': 'streaming service',
             'description': 'Streaming service plan A', 'frequency': 'MONTHLY',
             'first_date': '2026-04-05', 'last_date': '2026-10-05',
             'last_amount': 17.99, 'average_amount': 17.99}
    for change in [{}, {'last_amount': 15.49}, {'last_date': '2026-10-20'},
                   {'merchant_name': 'streaming service premium', 'last_date': '2026-09-05'},
                   {'last_date': None}]:
        local = {**plaid, 'source': 'heuristic', 'description': 'A different plan', **change}
        assert data._drop_duplicate_streams([plaid, local]) == [plaid, local]
    # A stale copy with matching descriptor/history/billing phase still collapses.
    stale = {**plaid, 'source': 'heuristic', 'last_date': '2026-09-03'}
    assert data._drop_duplicate_streams([plaid, stale]) == [plaid]
    off_phase = {**stale, 'last_date': '2026-09-20'}
    assert data._drop_duplicate_streams([plaid, off_phase]) == [plaid, off_phase]


def test_ignored_or_inactive_plaid_cannot_resurrect_local_copy(tools):
    with db.connect(tools.CFG.db_path) as c:
        for sid, source in [('bank', 'plaid'), ('local', 'heuristic')]:
            c.execute("""INSERT INTO recurring_streams(stream_id, source, account_id,
                merchant_name, frequency, last_amount, last_date, next_due_date, updated_at)
                VALUES (?, ?, 'a-d', 'subscription', 'MONTHLY', 10, '2026-09-05', '2099-01-01', 'x')""", (sid, source))
        c.commit()
        assert tools.recurring_bills()['monthly_total'] == 10
        c.execute("UPDATE recurring_streams SET user_status='ignored' WHERE stream_id='bank'")
        c.commit()
        assert tools.recurring_bills()['monthly_total'] == 0
        c.execute("UPDATE recurring_streams SET user_status='confirmed',is_active=0 WHERE stream_id='bank'")
        c.commit()
        assert tools.recurring_bills()['monthly_total'] == 0


def test_totals_sum_before_rounding_and_exclude_nonpositive_amounts(tools):
    with db.connect(tools.CFG.db_path) as c:
        for sid, amount in [('annual1', 10), ('annual2', 10), ('refund', -120), ('zero', 0)]:
            c.execute("""INSERT INTO recurring_streams(stream_id,source,account_id,merchant_name,
                frequency,last_amount,next_due_date,updated_at) VALUES (?, 'plaid', 'a-d', ?,
                'ANNUALLY', ?, '2099-01-01', 'x')""", (sid, sid, amount))
        c.commit()
    result = tools.recurring_bills()
    assert result['monthly_total'] == 1.67
    assert result['monthly_total_by_person'] == {'User 1': 1.67}
    assert tools.financial_snapshot()['recurring_bills_monthly_total'] == 1.67
    assert {r['merchant'] for r in result['not_in_totals']} == {'Refund', 'Zero'}


def test_agent_bill_label_uses_transaction_name_without_mutation(tools):
    with db.connect(tools.CFG.db_path) as c:
        c.execute("""INSERT INTO transactions(transaction_id,account_id,amount,date,name,merchant_name,updated_at)
            VALUES ('label-charge','a-d',10,'2026-09-05','KINDFUND','KindFund!','x')""")
        c.execute("""INSERT INTO recurring_streams(stream_id,source,account_id,merchant_name,
            frequency,last_amount,last_date,next_due_date,updated_at)
            VALUES ('label-stream','plaid','a-d','kindfund','MONTHLY',10,'2026-09-05','2099-01-01','x')""")
        c.commit()
    result = tools.recurring_bills()
    rows = result['bills']
    assert any(r['merchant'] == 'KindFund!' for r in rows)
    with db.connect(tools.CFG.db_path) as c:
        assert c.execute("SELECT merchant_name FROM recurring_streams WHERE stream_id='label-stream'").fetchone()[0] == 'kindfund'
