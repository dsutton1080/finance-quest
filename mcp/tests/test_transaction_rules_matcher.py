from finance_mcp.rules import matches, winners


def rule(id, **kwargs):
    return {'id': id, 'priority': 0, 'merchant_normalized': 'example', **kwargs}


def test_conditions_and_inclusive_boundaries():
    r = rule(1, amount_min=10, amount_max=20, direction='out', account_id='a')
    t = {'name': 'Example', 'amount': 10, 'account_id': 'a'}
    assert matches(r, t)
    assert matches(r, {**t, 'amount': 20})
    assert not matches(r, {**t, 'amount': 20.01})
    assert not matches(r, {**t, 'amount': -10})
    assert not matches(r, {**t, 'account_id': 'b'})


def test_winners_are_per_field_and_ignore_incompatible_flow():
    t = {'name': 'Example', 'amount': 10}
    result = winners([rule(3, category='A', flow='income', priority=2),
                      rule(2, category='B', is_business=0, amount_min=10),
                      rule(1, category='C', review='needs_review')], t)
    assert result['category']['id'] == 3
    assert result['is_business']['id'] == 2
    assert result['review']['id'] == 1
    assert result['flow'] is None


def test_apply_precedence_and_review():
    from finance_mcp.rules import apply
    base = {'name': 'Example', 'amount': 10, 'account_id': 'a', 'pfc_primary': 'FOOD_AND_DRINK', 'category_override': None, 'business_override': None, 'is_business': 0, 'reviewed_at': None}
    r = rule(1, category='TRAVEL', is_business=1, flow='spending', review='mark_reviewed', updated_at='2026-01-02')
    result = apply(base.copy(), [r], {'example': 'SHOPPING'}, {'example': 0}, {'example': 'internal'})
    assert (result['category'], result['effective_business'], result['flow_rule'], result['effectively_reviewed']) == ('TRAVEL', True, 'spending', True)
    result = apply({**base, 'category_override': 'OTHER', 'business_override': 0}, [r], {}, {}, {})
    assert result['category'] == 'OTHER' and not result['effective_business']
    flagged = {**r, 'review': 'needs_review'}
    assert not apply({**base, 'reviewed_at': '2026-01-01'}, [flagged], {}, {}, {})['effectively_reviewed']
    assert apply({**base, 'reviewed_at': '2026-01-03'}, [flagged], {}, {}, {})['effectively_reviewed']
