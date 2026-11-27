"""Purchase sharing: fast food / grocery alerts to a partner. Synthetic data, no real sends."""
from datetime import date
from unittest.mock import Mock

from src import alerts, db, purchases
from test_business import client  # noqa: F401

TODAY = date(2026, 6, 15)
ON = '2026-06-14T12:00:00+00:00'  # sharing turned on the day before TODAY


def fixture(path):
    db.insert_item(path, item_id='bank', access_token='never-output', institution_id=None, institution_name='Bank', environment='sandbox')
    for aid, pid, hidden in [('mine', 1, 0), ('hers', 2, 0), ('old', 1, 1)]:
        db.upsert_account(path, 'bank', {'account_id': aid, 'name': aid, 'type': 'credit', 'balances': {'current': 0}})
        with db.connect(path) as c:
            c.execute('UPDATE accounts SET person_id=?, hidden=? WHERE account_id=?', (pid, hidden, aid)); c.commit()
    with db.connect(path) as c:
        c.execute("UPDATE alert_preferences SET topic='fq-staging-test-'||person_id"); c.commit()


def txn(path, tid, merchant, amount, pfc, day='2026-06-15', account='mine', pending=0, pending_id=None, override=None, name=None):
    with db.connect(path) as c:
        c.execute('INSERT OR REPLACE INTO transactions(transaction_id,account_id,amount,name,merchant_name,date,pfc_primary,pfc_detailed,pending,pending_transaction_id,category_override,updated_at) '
                  'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', (tid, account, amount, name or merchant, merchant, day, pfc.split('_')[0] if pfc else None, pfc, pending, pending_id, override, 'x'))
        c.commit()


def remove(path, tid):
    with db.connect(path) as c:
        c.execute('DELETE FROM transactions WHERE transaction_id=?', (tid,)); c.commit()


def share(path, pid=1, rid=2, fast_food=True, groceries=True, extra_fast_food=(), extra_groceries=(), now=ON):
    with db.connect(path) as c:
        purchases.save(c, pid, rid, fast_food, groceries, list(extra_fast_food), list(extra_groceries), now=now); c.commit()


FAST, GROC = 'FOOD_AND_DRINK_FAST_FOOD', 'FOOD_AND_DRINK_GROCERIES'


def test_alerts_partner_once_per_purchase_with_merchant_and_amount(tmp_db):
    fixture(tmp_db); share(tmp_db)
    txn(tmp_db, 'a', 'In-N-Out Burger', 18.47, FAST)
    ntfy = Mock()
    r = purchases.run(tmp_db, TODAY, publisher=ntfy)
    assert r['results'] == [{'person_id': 1, 'recipient_id': 2, 'status': 'sent', 'via': 'ntfy', 'purchases': 1}]
    topic, title, body = ntfy.call_args.args[:3]
    assert topic == 'fq-staging-test-2'  # User 2's topic, not User 1's
    assert title == 'User 1 bought fast food' and body == 'In-N-Out Burger: $18.47 on Jun 15'
    purchases.run(tmp_db, TODAY, publisher=ntfy)
    assert ntfy.call_count == 1


def test_pending_then_posted_is_one_purchase(tmp_db):
    fixture(tmp_db); share(tmp_db)
    txn(tmp_db, 'p1', 'Albertsons', 6.45, GROC, pending=1)
    ntfy = Mock(); purchases.run(tmp_db, TODAY, publisher=ntfy)
    remove(tmp_db, 'p1')
    txn(tmp_db, 'posted1', 'Albertsons', 7.10, GROC, pending_id='p1')  # tip/amount can change on posting
    purchases.run(tmp_db, TODAY, publisher=ntfy)
    assert ntfy.call_count == 1


def test_only_matching_purchases_on_the_sharers_own_visible_accounts(tmp_db):
    fixture(tmp_db); share(tmp_db, groceries=False)
    txn(tmp_db, 'ff', "Raising Cane's", 22.10, FAST)
    txn(tmp_db, 'groc', 'Whole Foods', 47.20, GROC)                       # groceries switched off
    txn(tmp_db, 'rest', 'Trattoria Uno', 245.80, 'FOOD_AND_DRINK_RESTAURANT')  # sit-down restaurant
    txn(tmp_db, 'hers', 'Taco Bell', 9.00, FAST, account='hers')          # partner's own card
    txn(tmp_db, 'hidden', 'Wendys', 9.00, FAST, account='old')            # hidden account
    txn(tmp_db, 'refund', 'McDonalds', -5.00, FAST)                       # refund
    txn(tmp_db, 'recat', 'Sonic', 8.00, FAST, override='GENERAL_MERCHANDISE')  # recategorized by hand
    with db.connect(tmp_db) as c:
        found = purchases.matches(c, dict(c.execute('SELECT * FROM purchase_sharing').fetchone()), TODAY)
    assert [m['key'] for m in found] == ['ff']


def test_extra_merchants_catch_mislabelled_places(tmp_db):
    fixture(tmp_db); share(tmp_db, extra_fast_food=['burger spot'], extra_groceries=['Costco'])
    txn(tmp_db, 'bs', 'Burger Spot', 16.35, 'FOOD_AND_DRINK_RESTAURANT')
    txn(tmp_db, 'cc', None, 120.00, 'GENERAL_MERCHANDISE_SUPERSTORES', name='COSTCO WHSE #123')
    ntfy = Mock(); purchases.run(tmp_db, TODAY, publisher=ntfy)
    title, body = ntfy.call_args.args[1:3]
    assert title == 'User 1: 2 purchases (fast food and groceries)'
    assert body.splitlines() == ['Burger Spot: $16.35 (fast food, Jun 15)', 'COSTCO WHSE #123: $120.00 (groceries, Jun 15)']


def test_turning_on_does_not_replay_history(tmp_db):
    fixture(tmp_db)
    txn(tmp_db, 'before', 'In-N-Out Burger', 18.47, FAST, day='2026-06-10')
    txn(tmp_db, 'after', 'Five Guys', 15.00, FAST, day='2026-06-14')
    share(tmp_db)
    ntfy = Mock(); purchases.run(tmp_db, TODAY, publisher=ntfy)
    assert 'Five Guys' in ntfy.call_args.args[2] and 'In-N-Out' not in ntfy.call_args.args[2]


def test_turning_off_and_on_again_restarts_from_that_day(tmp_db):
    fixture(tmp_db); share(tmp_db)
    share(tmp_db, fast_food=False, groceries=False, now='2026-06-14T13:00:00+00:00')
    txn(tmp_db, 'while_off', 'Five Guys', 15.00, FAST, day='2026-06-14')
    share(tmp_db, now='2026-06-15T12:00:00+00:00')
    txn(tmp_db, 'new', 'Chipotle', 12.00, FAST, day='2026-06-15')
    ntfy = Mock(); purchases.run(tmp_db, TODAY, publisher=ntfy)
    assert 'Chipotle' in ntfy.call_args.args[2] and 'Five Guys' not in ntfy.call_args.args[2]


def test_failed_send_is_retried_next_run(tmp_db):
    fixture(tmp_db); share(tmp_db)
    txn(tmp_db, 'a', 'In-N-Out Burger', 18.47, FAST)
    failing = Mock(side_effect=TimeoutError())
    assert purchases.run(tmp_db, TODAY, publisher=failing)['results'][0]['status'] == 'failed'
    ok = Mock(); purchases.run(tmp_db, TODAY, publisher=ok)
    assert ok.call_count == 1


def test_goes_to_the_partners_phone_when_she_has_one(tmp_db):
    fixture(tmp_db); share(tmp_db)
    with db.connect(tmp_db) as c:
        c.execute('INSERT INTO push_subscriptions VALUES(?,?,?,?,?)', ('https://push.example/x', 2, 'k', 'a', 'x')); c.commit()
    txn(tmp_db, 'a', 'In-N-Out Burger', 18.47, FAST)
    ntfy, pusher = Mock(), Mock(return_value='ok')
    assert purchases.run(tmp_db, TODAY, publisher=ntfy, pusher=pusher)['results'][0]['via'] == 'push'
    ntfy.assert_not_called()
    assert pusher.call_args.args[1]['title'] == 'User 1 bought fast food'


def test_recipient_without_any_delivery_is_reported_and_not_marked_sent(tmp_db):
    fixture(tmp_db); share(tmp_db)
    with db.connect(tmp_db) as c:
        c.execute("UPDATE alert_preferences SET topic='' WHERE person_id=2"); c.commit()
    txn(tmp_db, 'a', 'In-N-Out Burger', 18.47, FAST)
    assert purchases.run(tmp_db, TODAY, publisher=Mock())['results'][0]['status'] == 'recipient_not_configured'
    with db.connect(tmp_db) as c:
        c.execute("UPDATE alert_preferences SET topic='fq-staging-test-2' WHERE person_id=2"); c.commit()
    ntfy = Mock(); purchases.run(tmp_db, TODAY, publisher=ntfy)
    assert ntfy.call_count == 1  # delivered once she set something up


def test_long_lists_are_capped(tmp_db):
    items = [{'merchant': f'M{i}', 'amount': 1.0, 'kind': 'groceries', 'day': '2026-06-15'} for i in range(12)]
    title, body = purchases.message('User 1', items)
    assert title == 'User 1: 12 purchases (groceries)' and body.splitlines()[-1].startswith('4 more.')


async def test_settings_api(client):
    r = (await client.get('/alerts/purchase-sharing')).json()['sharing']
    assert [s['person_id'] for s in r] == [1, 2] and not r[0]['fast_food']
    body = {'recipient_id': 2, 'fast_food': True, 'groceries': False, 'extra_fast_food': [' Burger  Spot ', 'burger spot'], 'extra_groceries': []}
    saved = (await client.put('/alerts/purchase-sharing/1', json=body)).json()
    assert saved['fast_food'] and saved['extra_fast_food'] == ['Burger Spot'] and saved['enabled_at']
    first = saved['enabled_at']
    # Editing the list while on keeps the original start.
    again = (await client.put('/alerts/purchase-sharing/1', json={**body, 'groceries': True})).json()
    assert again['enabled_at'] == first and again['groceries']
    assert (await client.put('/alerts/purchase-sharing/1', json={**body, 'recipient_id': 1})).status_code == 422
    assert (await client.put('/alerts/purchase-sharing/1', json={**body, 'recipient_id': None})).status_code == 422
    assert (await client.put('/alerts/purchase-sharing/1', json={**body, 'extra_fast_food': ['ab']})).status_code == 422
    assert (await client.put('/alerts/purchase-sharing/9', json=body)).status_code == 404
    assert (await client.post('/alerts/purchases/run')).status_code == 200
