/** Change only all-caps display names; preserve intentional mixed-case brands. */
const acronyms = new Set(
  "AAA ATM LLC ACH USA US IRS IRA APY APR FDIC NCUA ATM POS EFT PNC JPM NA N.A. AT&T BMW HBO UPS USPS CVS KFC BP UK NY TX IL CA HSA FSA CD CDs ETF ETFs"
    .toUpperCase()
    .split(" "),
);
export function displayName(value: string | null | undefined): string {
  if (!value) return value ?? "";
  if (value !== value.toUpperCase() || !/[A-Z]/.test(value)) return value;
  return value
    .toLowerCase()
    .replace(/[a-z]+(?:[.'’&][a-z]+)*/g, (word) =>
      acronyms.has(word.toUpperCase()) || acronyms.has(word.toUpperCase() + ".")
        ? word.toUpperCase()
        : word[0].toUpperCase() + word.slice(1),
    );
}
export const MONEY_MASK = "•••••";
const storageKey = "fq.hideBalances";
export function balancesHidden(): boolean {
  try {
    return (
      typeof localStorage !== "undefined" &&
      localStorage.getItem(storageKey) === "true"
    );
  } catch {
    return false;
  }
}
export function setBalancesHidden(hidden: boolean) {
  try {
    localStorage.setItem(storageKey, String(hidden));
  } catch {
    /* device storage unavailable */
  }
  // Also notify this document; storage events cover other tabs.
  window.dispatchEvent(new Event("fq-money-visibility"));
}
export function formatMoney(
  n: number | null | undefined,
  hidden = balancesHidden(),
): string {
  return hidden
    ? MONEY_MASK
    : n == null
      ? "—"
      : n.toLocaleString("en-US", { style: "currency", currency: "USD" });
}
/** Display only: never change stored chat, search terms or model requests. */
export function maskMoneyText(text: string, hidden = balancesHidden()): string {
  return hidden
    ? text.replace(
        /(?:[-−+]?\$\s*|USD\s+)[\d,]+(?:\.\d+)?(?:[kKmMbB]\b)?/g,
        MONEY_MASK,
      )
    : text;
}
export function balanceFreshness(
  accounts: { balance_updated_at: string | null; item_status?: string }[],
  now = Date.now(),
) {
  const stamps = accounts.map((a) =>
    a.balance_updated_at
      ? Date.parse(
          a.balance_updated_at.endsWith("Z") ||
            /[+-]\d\d:\d\d$/.test(a.balance_updated_at)
            ? a.balance_updated_at
            : a.balance_updated_at + "Z",
        )
      : NaN,
  );
  const known = stamps.filter(Number.isFinite);
  const age = known.length ? Math.max(0, now - Math.min(...known)) : null;
  const stale = age !== null && age > 24 * 3600000;
  const attention = accounts.some(
    (a) => a.item_status && a.item_status !== "ok",
  );
  const label =
    age === null
      ? "Balance update time unavailable"
      : age < 60000
        ? "Updated just now"
        : age < 3600000
          ? `Updated ${Math.floor(age / 60000)}m ago`
          : age < 86400000
            ? `Updated ${Math.floor(age / 3600000)}h ago`
            : `Updated ${Math.floor(age / 86400000)}d ago`;
  return {
    label:
      label +
      (known.length < accounts.length && known.length
        ? " · some update times unavailable"
        : "") +
      (attention
        ? " · connection needs attention"
        : stale
          ? " · balances may be stale"
          : ""),
    warning: stale || attention,
  };
}
