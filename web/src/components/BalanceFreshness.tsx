import { Account } from "../lib/api";
import { balanceFreshness } from "../lib/display";
export default function BalanceFreshness({
  accounts,
}: {
  accounts: Account[];
}) {
  const freshness = balanceFreshness(accounts);
  if (!accounts.length) return null;
  return (
    <span
      data-balance-freshness
      className={`block py-1 text-[11px] ${freshness.warning ? "text-amber-200" : "text-slate-400"}`}
    >
      {freshness.label}
    </span>
  );
}
