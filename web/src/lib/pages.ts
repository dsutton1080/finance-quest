/** Calendar dates, independent of DST and the browser's UTC offset. */
export function chargeGroup(due: string | null, today: string): string {
  if (!due) return "Date unknown";
  if (due < today) return "Past projected date";
  const weekEnd = new Date(Date.parse(`${today}T12:00:00Z`) + 6 * 86400000)
    .toISOString()
    .slice(0, 10);
  if (due <= weekEnd) return "Next 7 days";
  return due.slice(0, 7) === today.slice(0, 7) ? "Later this month" : "Later";
}
export function currentTotals(
  accounts: { type: string; current_balance: number | null }[],
) {
  const supported = accounts.filter((a) =>
    ["depository", "investment", "credit", "loan"].includes(a.type),
  );
  const known = supported.filter((a) => a.current_balance !== null);
  const assets = known
    .filter((a) => ["depository", "investment"].includes(a.type))
    .reduce((n, a) => n + a.current_balance!, 0);
  const liabilities = known
    .filter((a) => ["credit", "loan"].includes(a.type))
    .reduce((n, a) => n + a.current_balance!, 0);
  return {
    assets: known.length ? assets : null,
    liabilities: known.length ? liabilities : null,
    net: known.length ? assets - liabilities : null,
    missing: supported.length - known.length,
  };
}
