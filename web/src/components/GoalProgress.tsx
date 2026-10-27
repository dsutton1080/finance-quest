import { maskMoneyText } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { Goal, fmtUsd } from "../lib/api";
export function GoalProgress({
  goal: g,
  expanded = true,
}: {
  goal: Goal;
  expanded?: boolean;
}) {
  useBalanceVisibility();
  return (
    <div className="space-y-2 text-sm">
      <div className="flex flex-wrap justify-between gap-1">
        <span>
          {fmtUsd(g.progress)} / {fmtUsd(g.target_amount)}
        </span>
        <span>{g.pct === null ? "Unknown" : `${g.pct}% complete`}</span>
      </div>
      <div
        role="progressbar"
        aria-label={`${g.name} progress`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={g.pct === null ? undefined : Math.min(100, g.pct)}
        className="h-2 overflow-hidden rounded-full bg-slate-800"
      >
        <div
          className="h-full bg-emerald-400"
          style={{ width: `${Math.min(100, g.pct ?? 0)}%` }}
        />
      </div>
      {expanded && (
        <>
          <p className="text-slate-400">
            {fmtUsd(g.remaining)} remaining
            {g.target_date && ` · Due ${g.target_date}`}
          </p>
          <p
            className={
              g.on_track === false ? "text-amber-200" : "text-emerald-200"
            }
          >
            {maskMoneyText(g.status)}
            {g.required_monthly !== null &&
              g.remaining !== 0 &&
              ` · ${fmtUsd(g.required_monthly)}/month needed`}
          </p>
        </>
      )}
      {!expanded && (g.projected_date || g.target_date) && (
        <p className="text-xs text-slate-400">
          {g.projected_date
            ? `Projected ${g.projected_date}`
            : `Target date ${g.target_date}`}
        </p>
      )}
      {g.coverage_note && (
        <p className="text-amber-200">{maskMoneyText(g.coverage_note)}</p>
      )}
    </div>
  );
}
