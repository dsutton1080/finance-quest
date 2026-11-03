import { maskMoneyText } from "../lib/display";
import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { ReactNode, useState } from "react";
import { BUSINESS, fmtUsd, getRecap, RecapReport } from "../lib/api";
import { Owner, usePeople } from "../lib/people";
import { Spinner } from "../components/Card";
import { ErrorState } from "../components/PageState";
import { GoalProgress } from "../components/GoalProgress";
import { useReport } from "../lib/useReport";
import SpendingCalendar from "../components/SpendingCalendar";

function lastMonth() {
  const d = new Date();
  return new Date(d.getFullYear(), d.getMonth(), 0)
    .toLocaleDateString("en-CA")
    .slice(0, 7);
}
const delta = (n: number | null) =>
  n === null
    ? "No prior comparison"
    : `${n > 0 ? "+" : ""}${fmtUsd(n)} vs prior month`;
export default function Recap() {
  useBalanceVisibility();
  const { view } = usePeople();
  const [month, setMonth] = useState(lastMonth);
  const {
    data: r,
    error,
    retry,
  } = useReport(`${view}:${month}`, () =>
    month ? getRecap(month, view) : Promise.resolve(null),
  );
  const business = view === BUSINESS;
  return (
    <div className="compact-page space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold">Monthly recap</h1>
        <label className="min-w-0 text-xs text-slate-300">
          Month
          <input
            aria-label="Recap month"
            type="month"
            required
            value={month}
            max={new Date().toLocaleDateString("en-CA").slice(0, 7)}
            onChange={(e) => setMonth(e.target.value)}
            className="mt-1 block w-full min-w-0 rounded-lg border border-slate-700 bg-slate-800 p-2 text-base sm:text-sm"
          />
        </label>
      </div>
      {!month ? (
        <p role="status">Choose a month.</p>
      ) : error ? (
        <ErrorState message={error} retry={retry} />
      ) : !r ? (
        <div aria-busy="true">
          <Spinner />
        </div>
      ) : (
        <div key={`${view}:${month}`} className="space-y-3">
          <section
            aria-label="Three monthly highlights"
            className="flow-panel divide-y divide-slate-800"
          >
            <Highlight
              label={business ? "Expenses" : "Spent"}
              value={fmtUsd(r.totals.spending)}
              note={delta(r.deltas.spending)}
            />
            <Highlight
              label={business ? "Operating profit" : "Saved"}
              value={fmtUsd(business ? r.totals.net_profit : r.totals.saved)}
              note={
                business
                  ? "Excludes owner movements"
                  : `${r.totals.savings_rate === null ? "No income denominator" : `${r.totals.savings_rate}% savings rate`} · ${delta(r.deltas.saved)}`
              }
            />
            <Highlight
              label="Largest category"
              value={
                r.top_categories[0] ? fmtUsd(r.top_categories[0].amount) : "—"
              }
              note={r.top_categories[0]?.label ?? "No spending this month"}
            />
          </section>
          <SpendingCalendar
            daily={r.daily}
            weekdays={r.weekdays}
            month={r.month}
            view={view}
            business={business}
          />
          <details className="flow-panel">
            <summary
              className={`flex min-h-11 cursor-pointer items-center text-xs ${r.coverage.partial || r.prior_coverage.partial ? "text-amber-200" : "text-slate-400"}`}
            >
              {r.coverage.partial || r.prior_coverage.partial
                ? "Partial bank coverage · about this recap ⌄"
                : "Income, comparisons & definitions ⌄"}
            </summary>
            <div className="space-y-2 pb-2 text-xs leading-5 text-slate-400">
              <p>
                Income {fmtUsd(r.totals.income)} · {delta(r.deltas.income)}.
                Savings rate{" "}
                {r.totals.savings_rate === null
                  ? "unavailable"
                  : `${r.totals.savings_rate}%`}{" "}
                ·{" "}
                {r.deltas.savings_rate === null
                  ? "No prior rate"
                  : `${r.deltas.savings_rate > 0 ? "+" : ""}${r.deltas.savings_rate} percentage points`}
                .
              </p>
              <p>
                Saved = income − spending − {fmtUsd(r.totals.transfers_out)}{" "}
                transfers out; includes {fmtUsd(r.totals.invested)} investing.
                Unlinked card payments are already in spending. Savings rate
                uses recognized take-home income.
              </p>
              <p>
                Observed history starts {r.coverage.start ?? "unknown"}; synced
                through {r.coverage.end ?? "unknown"}.{" "}
                {r.coverage.partial || r.prior_coverage.partial
                  ? "Selected or prior month coverage is partial; comparisons can reflect missing history."
                  : "Comparisons use the prior month."}
              </p>
              {business && (
                <p>
                  Cashflow net {fmtUsd(r.totals.saved)} ·{" "}
                  {delta(r.deltas.saved)}. Draws {fmtUsd(r.totals.owner_draws)}{" "}
                  · Contributions {fmtUsd(r.totals.owner_contributions)} ·
                  Retained {fmtUsd(r.totals.retained)}. Contributions are
                  capital, not operating profit.
                </p>
              )}
            </div>
          </details>
          <div className="grid gap-3 lg:grid-cols-2">
            <Ranking title="Top categories" rows={r.top_categories} />
            <Ranking title="Top merchants" rows={r.top_merchants} />
          </div>
          <Fold
            title="Unusual charges"
            count={r.unusual_charges.length}
            empty="No unusual charges."
          >
            <p className="mb-1 text-xs text-slate-400">
              Settled spending over {fmtUsd(250)}, or over 3× the median of at least 3
              earlier merchant charges in this scope.
            </p>
            <ul className="divide-y divide-slate-800">
              {r.unusual_charges.map((t) => (
                <li key={t.transaction_id} className="py-2 text-sm">
                  <div className="flex justify-between gap-2">
                    <span className="min-w-0 break-words">{displayName(t.merchant)}</span>
                    <span className="shrink-0 tabular-nums">
                      {fmtUsd(t.amount)}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400">
                    {t.date} · {maskMoneyText(t.reason)}
                  </p>
                </li>
              ))}
            </ul>
          </Fold>
          <Fold
            title="Budgets hit / missed"
            count={r.budgets.length}
            empty={
              business
                ? "Business has no personal budget limits."
                : "No budgets in this view."
            }
            summary={
              r.budgets.length
                ? `${r.budgets.filter((b) => !b.met).length} over budget`
                : undefined
            }
          >
            <ul className="divide-y divide-slate-800">
              {r.budgets.map((b) => (
                <li
                  key={`${b.person_id}:${b.category}`}
                  className="py-2 text-sm"
                >
                  <div className="flex flex-wrap justify-between gap-2">
                    <span>
                      {b.label} <Owner id={b.person_id} />
                    </span>
                    <span
                      className={b.met ? "text-emerald-200" : "text-amber-200"}
                    >
                      {b.met ? "Within budget" : "Over budget"}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400">
                    {fmtUsd(b.spent)} / {fmtUsd(b.limit)}
                  </p>
                </li>
              ))}
            </ul>
            <p className="pb-2 text-xs text-slate-400">
              Uses today's budget limits for the selected month.
            </p>
          </Fold>
          <Fold
            title="Goal progress at month end"
            count={r.goals.length}
            empty="No goals at month end."
          >
            <div className="space-y-4">
              {r.goals.map((g) => (
                <div key={g.id}>
                  <h3 className="mb-2 text-sm font-medium">{g.name}</h3>
                  <GoalProgress goal={g} />
                </div>
              ))}
            </div>
            <p className="py-2 text-xs text-slate-400">
              Linked progress uses available snapshots through month end; manual
              progress uses dated contributions. Goal definitions reflect
              current settings.
            </p>
          </Fold>
          <Fold
            title="Recurring changes"
            count={r.new_recurring.length + r.price_increases.length}
            empty="No new charges or price increases."
          >
            <h3 className="text-xs font-medium">New recurring charges</h3>
            {!r.new_recurring.length ? (
              <p className="py-2 text-xs text-slate-400">
                None newly observed.
              </p>
            ) : (
              r.new_recurring.map((s) => (
                <p key={s.stream_id} className="py-2 text-sm">
                  {displayName(s.merchant)} · {fmtUsd(s.amount)}
                </p>
              ))
            )}
            <h3 className="mt-2 text-xs font-medium">Price increases</h3>
            {!r.price_increases.length ? (
              <p className="py-2 text-xs text-slate-400">
                No confirmed price increases.
              </p>
            ) : (
              r.price_increases.map((s) => (
                <p key={s.stream_id} className="py-2 text-sm">
                  {displayName(s.merchant)} · +{s.price_increase_pct}% · {fmtUsd(s.amount)}
                </p>
              ))
            )}
            <p className="py-2 text-xs text-slate-400">
              Based on currently detected streams and available settled charge
              history.
            </p>
          </Fold>
        </div>
      )}
    </div>
  );
}
function Highlight({
  label,
  value,
  note,
}: {
  label: string;
  value: string;
  note: string;
}) {
  useBalanceVisibility();
  return (
    <div className="py-2 first:pt-0 last:pb-0">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-xs text-slate-400">{label}</h2>
        <p className="shrink-0 text-lg font-semibold text-emerald-300 tabular-nums">
          {value}
        </p>
      </div>
      <p className="text-[11px] text-slate-400">{maskMoneyText(note)}</p>
    </div>
  );
}
function Fold({
  title,
  count,
  empty,
  summary,
  children,
}: {
  title: string;
  count: number;
  empty: string;
  summary?: string;
  children: ReactNode;
}) {
  useBalanceVisibility();
  return count ? (
    <details className="flow-panel">
      <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-2 text-xs">
        <span>
          {title} ({count})
          {summary && <span className="block text-amber-200">{summary}</span>}
        </span>
        <span aria-hidden="true">⌄</span>
      </summary>
      {children}
    </details>
  ) : (
    <p className="px-1 text-xs text-slate-400">
      {title === "Goal progress at month end"
        ? "Goals"
        : title === "Recurring changes"
          ? "Recurring"
          : title === "Budgets hit / missed"
            ? "Budgets"
            : "Charges"}
      : {empty}
    </p>
  );
}
function Ranking({
  title,
  rows,
}: {
  title: string;
  rows: RecapReport["top_categories"];
}) {
  useBalanceVisibility();
  const [all, setAll] = useState(false);
  return (
    <section className="flow-panel">
      <h2 className="mb-1 text-sm font-semibold">{title}</h2>
      {!rows.length ? (
        <p className="text-xs text-slate-400">No spending this month.</p>
      ) : (
        <>
          <ol className="divide-y divide-slate-800">
            {(all ? rows : rows.slice(0, 3)).map((r) => (
              <li key={r.key} className="py-2 text-xs">
                <div className="flex justify-between gap-2">
                  <span className="min-w-0 truncate" title={title === "Top merchants" ? displayName(r.label) : r.label}>
                    {title === "Top merchants" ? displayName(r.label) : r.label}
                  </span>
                  <span className="shrink-0 font-medium tabular-nums">
                    {fmtUsd(r.amount)}
                  </span>
                </div>
                <p className="text-[11px] text-slate-400">
                  {delta(r.delta)} · prior {fmtUsd(r.prior)}
                </p>
              </li>
            ))}
          </ol>
          {rows.length > 3 && (
            <button
              aria-expanded={all}
              onClick={() => setAll(!all)}
              className="min-h-11 text-xs text-emerald-300"
            >
              {all
                ? `Show fewer ${title.toLowerCase().replace("top ", "")}`
                : `Show all ${rows.length} ${title.toLowerCase().replace("top ", "")}`}
            </button>
          )}
        </>
      )}
    </section>
  );
}
