import { describe, expect, it } from 'vitest';
import { actionsSummary, changeLabel, conditionsSummary, ruleTitle } from './rules';
import { Account } from './api';

describe('rule labels', () => {
  const base = { merchant_normalized: 'zelle pat lee' };
  const labels = { rent: 'Rent & Utilities' };
  it('formats amount and account conditions', () => {
    expect(conditionsSummary(base, [])).toContain('Any amount');
    expect(conditionsSummary({ ...base, amount_min: 10, amount_max: 10 }, [])).toContain('$10.00');
    expect(conditionsSummary({ ...base, amount_min: 10, amount_max: 50 }, [])).toContain('$10.00–$50.00');
    expect(conditionsSummary({ ...base, amount_min: 10 }, [])).toContain('≥ $10.00');
    expect(conditionsSummary({ ...base, amount_max: 50 }, [])).toContain('≤ $50.00');
    expect(conditionsSummary({ ...base, direction: 'out', account_id: 'a' }, [{account_id:'a', name:'Checking', mask:'3333'} as Account])).toContain('money out · Checking ····3333');
    expect(conditionsSummary({ ...base, direction: 'in' }, [])).toContain('money in');
  });
  it('formats actions and titles', () => {
    expect(actionsSummary({ ...base, category:'rent', flow:'spending', is_business:true, review:'mark_reviewed' }, labels)).toBe('Rent & Utilities · counts as Spending · Business · mark reviewed');
    expect(actionsSummary({ ...base, is_business:false, review:'needs_review' }, labels)).toBe('Personal · flag for review');
    expect(ruleTitle(base)).toBe('Zelle Pat Lee');
    expect(ruleTitle({ ...base, name:'My rule' })).toBe('My rule');
  });
  it('formats preview values', () => {
    expect(changeLabel('category','rent',labels)).toBe('Rent & Utilities');
    expect(changeLabel('flow','spending',labels)).toBe('Spending');
    expect(changeLabel('effective_business',true,labels)).toBe('Business');
    expect(changeLabel('effective_business',false,labels)).toBe('Personal');
    expect(changeLabel('effectively_reviewed',true,labels)).toBe('Reviewed');
    expect(changeLabel('effectively_reviewed',false,labels)).toBe('Not reviewed');
  });
});
