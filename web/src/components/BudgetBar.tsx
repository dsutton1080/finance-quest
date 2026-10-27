import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { Budget, fmtUsd } from "../lib/api";
import { budgetColor } from "../lib/dashboard";
export function BudgetBar({ b, split, chevron = false }: { b: Budget; split?: string; chevron?: boolean }) {
  useBalanceVisibility();
  const pct = Math.min(b.pct ?? 0, 100);
  const color = budgetColor(b.pct);
  return (
    <div>
      <div className="mb-2 space-y-1 text-sm">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <span className="font-medium">
            {b.label}
            {chevron && <span aria-hidden="true" className="ml-1 text-slate-500">›</span>}
          </span>
          <strong
            className={
              color === "bg-red-500"
                ? "text-red-300"
                : color === "bg-amber-500"
                  ? "text-amber-200"
                  : "text-emerald-300"
            }
          >
            {fmtUsd(Math.abs(b.remaining))}{" "}
            {b.remaining < 0 ? "over" : "remaining"}
          </strong>
        </div>
        <p className="text-xs text-slate-400">
          {fmtUsd(b.spent)} spent / {fmtUsd(b.monthly_limit)} limit
        </p>
        {split && <p className="text-xs text-slate-400">{split}</p>}
      </div>
      <div className="h-2 rounded-full bg-slate-800">
        <div
          className={`h-2 rounded-full ${color}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
