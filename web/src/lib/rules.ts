import { Account, FLOW_LABELS, fmtUsd, RuleDraft } from './api';

export function conditionsSummary(rule: RuleDraft, accounts: Account[]): string {
  const min = rule.amount_min, max = rule.amount_max;
  const amount = min == null && max == null ? 'Any amount'
    : min != null && max != null ? min === max ? fmtUsd(min) : `${fmtUsd(min)}–${fmtUsd(max)}`
    : min != null ? `≥ ${fmtUsd(min)}` : `≤ ${fmtUsd(max!)}`;
  const account = accounts.find(a => a.account_id === rule.account_id);
  return [amount, rule.direction === 'out' ? 'money out' : rule.direction === 'in' ? 'money in' : 'either direction',
    account ? `${account.name}${account.mask ? ` ····${account.mask}` : ''}` : null].filter(Boolean).join(' · ');
}

export function actionsSummary(rule: RuleDraft, categoryLabels: Record<string, string>): string {
  return [rule.category ? categoryLabels[rule.category] || 'Category' : null,
    rule.flow ? `counts as ${FLOW_LABELS[rule.flow] || 'Other'}` : null,
    rule.is_business == null ? null : rule.is_business ? 'Business' : 'Personal',
    rule.review === 'mark_reviewed' ? 'mark reviewed' : rule.review === 'needs_review' ? 'flag for review' : null].filter(Boolean).join(' · ');
}

export function ruleTitle(rule: RuleDraft): string {
  return rule.name?.trim() || rule.merchant_normalized.replace(/[_-]+/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) || 'New rule';
}

export function changeLabel(field: string, value: string | boolean | null, categoryLabels: Record<string, string>): string {
  if (value == null) return 'None';
  if (field === 'category') return categoryLabels[String(value)] || 'Uncategorized';
  if (field === 'flow') return FLOW_LABELS[String(value)] || 'Other';
  if (field === 'effective_business') return value ? 'Business' : 'Personal';
  if (field === 'effectively_reviewed') return value ? 'Reviewed' : 'Not reviewed';
  return 'None';
}
