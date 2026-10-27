"""Round 2 regressions for unmatched card credits.

Fixture rows and competing debits/credits are synthetic, with no DB or
external service dependency.
"""
import json
from pathlib import Path

import pytest

from finance_mcp import data
from test_data import CFG, t


@pytest.fixture
def sample_credits():
    return json.loads((Path(__file__).parent / 'fixtures/sample_card_credits.json').read_text())


def debit(amount, mask='4242', tid='out', day='2026-10-21'):
    row = t(tid, day, amount, 'LOAN_PAYMENTS', data.CARD_PAYMENT,
            name=f'Payment to Acme Bank card ending in {mask}', acct='business-checking')
    row['is_business'] = True
    return row


def credit(amount, mask, primary='LOAN_PAYMENTS', tid='in', day='2026-10-21', business=False):
    row = t(tid, day, -amount, primary,
            data.CARD_PAYMENT if primary == 'LOAN_PAYMENTS' else primary + '_OTHER_DISBURSEMENT',
            kind='credit', name='Payment Thank You-Mobile', acct='card-' + mask)
    row.update(mask=mask, is_business=business)
    return row


@pytest.mark.parametrize('business', [False, True])
def test_unmatched_payment_and_walmart_refund(sample_credits, business):
    payment, refund = sample_credits['unmatched_payment'], sample_credits['walmart_refund']
    for row in (payment, refund):
        row['is_business'] = row['effective_business'] = business
    data.classify([payment, refund], CFG)
    assert [payment['flow'], refund['flow']] == ['internal', 'spending']
    assert all('owner_flow' not in row for row in (payment, refund))
    assert sum(row['amount'] for row in (payment, refund)
               if row['flow'] in ('spending', 'card_payment_unlinked')) == -25.99


@pytest.mark.parametrize('name', ['PAYMENT THANK YOU', 'AUTOPAY', 'ONLINE PAYMENT'])
@pytest.mark.parametrize('primary', ['LOAN_DISBURSEMENTS', 'UNCATEGORIZED', 'GENERAL_MERCHANDISE'])
def test_unmatched_payment_description_independent_of_category(name, primary):
    row = credit(1890, '4242', primary)
    row['name'] = name
    data.classify([row], CFG)
    assert row['flow'] == 'internal'


@pytest.mark.parametrize('change', ['outgoing', 'depository', 'peer'])
def test_payment_text_alone_requires_incoming_credit_account(change):
    row = credit(1890, '4242', 'LOAN_DISBURSEMENTS')
    if change == 'outgoing':
        row['amount'] = 1890
    elif change == 'depository':
        row['acct_kind'] = 'depository'
    else:
        row['name'] = 'Venmo Payment'
    data.classify([row], CFG)
    assert row['flow'] == 'spending'


@pytest.mark.parametrize('primary', ['LOAN_PAYMENTS', 'TRANSFER_IN', 'LOAN_DISBURSEMENTS'])
@pytest.mark.parametrize('description', [
    'Payment to Acme Bank card ending in 4242', 'Payment to card ending 4242',
    'Online payment to card 4242', 'Payment to card ****4242',
    'Payment to card ending in xxxx4242', 'Payment to card …4242',
])
def test_explicit_destination_beats_closest_wrong_card(primary, description):
    out = debit(1890)
    out['name'] = description
    rows = [out, credit(1890, '4343', primary, tid='wrong'),
            credit(1890, '4242', primary, tid='correct', day='2026-10-17', business=True)]
    data.classify(rows, CFG)
    assert all(row['flow'] == 'internal' for row in rows)
    assert all('owner_flow' not in row for row in rows)
    rows = [debit(1890), credit(1890, '4343', primary)]
    data.classify(rows, CFG)
    assert [row['flow'] for row in rows] == ['card_payment_unlinked', 'internal']


@pytest.mark.parametrize('primary', ['LOAN_PAYMENTS', 'LOAN_DISBURSEMENTS'])
@pytest.mark.parametrize('direction', ['one-debit', 'one-credit'])
def test_split_payment_destination_checked_for_every_leg(primary, direction):
    if direction == 'one-debit':
        rows = [debit(500), credit(300, '4343', primary, 'w1'), credit(200, '4343', primary, 'w2'),
                credit(300, '4242', primary, 'c1', '2026-10-17', True),
                credit(200, '4242', primary, 'c2', '2026-10-17', True)]
        data.classify(rows, CFG)
        assert all(row['flow'] == 'internal' for row in rows)
        assert all('owner_flow' not in row for row in rows)
        rows = [debit(500), credit(300, '4343', primary, 'w1'), credit(200, '4343', primary, 'w2')]
        data.classify(rows, CFG)
        assert rows[0]['flow'] == 'card_payment_unlinked'
    else:
        rows = [debit(300, '4242', 'd1'), debit(200, '4343', 'd2'), credit(500, '4242', primary)]
        data.classify(rows, CFG)
        assert [row['flow'] for row in rows] == ['card_payment_unlinked', 'card_payment_unlinked', 'internal']


def test_explicit_destination_requires_known_matching_mask():
    out, incoming = debit(1890), credit(1890, '4242')
    incoming['mask'] = None
    data.classify([out, incoming], CFG)
    assert [row['flow'] for row in (out, incoming)] == ['card_payment_unlinked', 'internal']


@pytest.mark.parametrize('variant', ['real', 'merchant', 'purchase-category', 'explicit-refund'])
@pytest.mark.parametrize('split', [False, True])
def test_destination_never_swallows_merchant_refund(sample_credits, variant, split):
    refund = sample_credits['walmart_refund']
    if variant == 'merchant':
        refund.update(name='Walmart', merchant_name='Walmart', pfc_primary='TRANSFER_IN',
                      pfc_detailed='TRANSFER_IN_ACCOUNT_TRANSFER', category='TRANSFER_IN')
    elif variant == 'purchase-category':
        refund.update(name='Walmart', pfc_primary='GENERAL_MERCHANDISE',
                      category='GENERAL_MERCHANDISE')
    elif variant == 'explicit-refund':
        refund.update(name='Payment refund', pfc_primary='LOAN_PAYMENTS',
                      pfc_detailed=data.CARD_PAYMENT, category='LOAN_PAYMENTS')
    rows = [debit(125.99 if split else 25.99, '5555', day='2026-10-09'), refund]
    if split:
        rows.append(credit(100, '5555', tid='payment', day='2026-10-09'))
    data.classify(rows, CFG)
    assert rows[0]['flow'] == 'card_payment_unlinked'
    assert refund['flow'] == 'spending'
    assert all('owner_flow' not in row for row in rows)
    if split:
        assert rows[2]['flow'] == 'internal'


@pytest.mark.parametrize('business', [False, True])
def test_card_payment_cannot_match_depository_deposit(business):
    out = debit(250, mask=None)
    out['name'] = 'ACMECARD TRANSFER'  # no explicit destination mask
    out['is_business'] = False
    deposit = t('bank-deposit','2026-10-21',-250,'TRANSFER_IN','TRANSFER_IN_DEPOSIT',
                name='Payroll deposit',kind='depository',acct='bank')
    deposit['is_business'] = business
    data.classify([out, deposit], CFG)
    assert out['flow'] == 'card_payment_unlinked'
    assert deposit['flow'] == 'other_inflow'
    assert all('owner_flow' not in row for row in [out, deposit])
