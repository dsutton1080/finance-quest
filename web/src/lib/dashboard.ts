import { formatMoney } from "./display.js";
/** Shared budget thresholds for the full page and Dashboard. */
export function budgetColor(pct: number | null): string {
  return (pct ?? 0) >= 100
    ? "bg-red-500"
    : (pct ?? 0) >= 80
      ? "bg-amber-500"
      : "bg-emerald-500";
}

/** Cash follows current balances, with available as a fallback only. */
export function accountBalance(a: {
  type: string;
  current_balance: number | null;
  available_balance: number | null;
}): number | null {
  return a.current_balance ?? (a.type === "depository" ? a.available_balance : null);
}

type FlowComparison = {
  start: string;
  end: string;
  totals: { spending: number };
  coverage: { start: string | null; end: string | null; partial: boolean };
};
export function spendingComparison(current: FlowComparison, prior: FlowComparison): string {
  if (!prior.coverage.start || !prior.coverage.end ||
      prior.coverage.start > prior.end || prior.coverage.end < prior.start) {
    return "No comparable history for this point last month";
  }
  const delta = Math.round((current.totals.spending - prior.totals.spending) * 100) / 100;
  const amount = formatMoney(Math.abs(delta));
  return (delta === 0 ? "Same spending as this point last month" :
    `${amount} ${delta > 0 ? "more" : "less"} than this point last month`) +
    (current.coverage.partial || prior.coverage.partial ? " · partial history" : "");
}
