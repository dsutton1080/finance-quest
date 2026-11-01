import { getHealth, Health } from "../lib/api";
import { maskMoneyText } from "../lib/display";
import BalanceFreshness from "../components/BalanceFreshness";
import { LoadingState } from "../components/PageState";
import { ErrorNote } from "../components/Card";
import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { CSSProperties, ReactNode, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Account,
  BUSINESS,
  DashboardResult,
  DashboardSection,
  DashboardSections,
  fmtUsd,
  getDashboard,
  getSafeToSpend,
  liveGuard,
  refreshBalances,
  syncNow,
} from "../lib/api";
import { accountBalance, budgetColor, spendingComparison } from "../lib/dashboard";
import { currentMonth, dueLabel, monthLabel, previousMonth } from "../lib/dates";
import { Owner, usePeople } from "../lib/people";
import TransactionRow from "../components/TransactionRow";
import { PullToRefreshIndicator, usePullToRefresh } from "../lib/usePullToRefresh";
import { paceNote, paceTone } from "../lib/budgetPace";

const healthLabels: Record<string, string> = {
  rule_flagged: "transactions your rules flagged",
  uncategorized: "uncategorized transactions", other_inflow: "other income to check",
  external_transfer_out: "outgoing transfers to check", peer_payment: "peer payments to check",
  unmatched_transfer: "transfers we couldn't match", split_merchant: "merchants with mixed categories",
  large_unreviewed: "large transactions to review",
};
const names: Record<DashboardSection, string> = {
  hero: "Net worth",
  month: "This month",
  upcoming: "Upcoming bills",
  budgets: "Budgets",
  recent: "Recent transactions",
  accounts: "Accounts",
  goals: "Goals",
};
const keys = Object.keys(names) as DashboardSection[];
const linkClass =
  "inline-flex min-h-11 min-w-11 items-center text-xs font-medium text-emerald-300";
function More({
  to,
  children = "See all →",
}: {
  to: string;
  children?: ReactNode;
}) {
  useBalanceVisibility();
  return (
    <Link to={to} className={linkClass}>
      {children}
    </Link>
  );
}
function Panel({
  name,
  action,
  children,
}: {
  name: DashboardSection;
  action?: ReactNode;
  children: ReactNode;
}) {
  useBalanceVisibility();
  return (
    <section
      data-card={name}
      aria-label={names[name]}
      className={`dash-card ${name === "hero" ? "dash-hero" : ""}`}
    >
      {name !== "hero" && (
        <div className="flex min-h-11 items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">{names[name]}</h2>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}
function Skeleton({ name }: { name: DashboardSection }) { return <div aria-label={`Loading ${names[name]}`}><LoadingState /></div>; }
function Progress({
  value,
  label,
  amber = false,
  color,
}: {
  value: number;
  label: string;
  amber?: boolean;
  color?: string;
}) {
  useBalanceVisibility();
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.max(0, Math.min(100, value))}
      aria-valuetext={`${value.toFixed(0)}%`}
      className="h-1.5 overflow-hidden rounded-full bg-slate-700"
    >
      <div
        className={`h-full rounded-full ${color ?? (amber ? "bg-amber-300" : "bg-emerald-400")}`}
        style={{ width: `${Math.max(0, Math.min(100, value))}%` }}
      />
    </div>
  );
}

export default function Dashboard() {
  useBalanceVisibility();
  const { view } = usePeople();
  return <DashboardScope key={String(view)} />;
}
function DashboardScope() {
  useBalanceVisibility();
  const { view } = usePeople();
  const [result, setResult] = useState<DashboardResult>({
    as_of: "",
    sections: {},
    errors: {},
  });
  const [busy, setBusy] = useState<Partial<Record<DashboardSection, boolean>>>(
    {},
  );
  const [reloadRevision, setReloadRevision] = useState(0);
  const [syncError, setSyncError] = useState("");
  const [health, setHealth] = useState<Health | null>(null);
  const month = currentMonth();
  const [healthMonth, setHealthMonth] = useState(month);
  useEffect(() => {
    let active = true;
    void getHealth(month, view)
      .then(async (currentHealth) => {
        if (currentHealth.txn_count > 0) return [currentHealth, month] as const;
        const fallbackMonth = previousMonth(month);
        return [await getHealth(fallbackMonth, view), fallbackMonth] as const;
      })
      .then(([nextHealth, nextMonth]) => {
        if (active) {
          setHealth(nextHealth);
          setHealthMonth(nextMonth);
        }
      })
      .catch(() => {
        if (active) setHealth(null);
      });
    return () => { active = false; };
  }, [month, view, reloadRevision]);
  const [safe, setSafe] = useState<Awaited<ReturnType<typeof getSafeToSpend>> | null>(null);
  const live = useRef(true);
  const generations = useRef<Partial<Record<DashboardSection, number>>>({});
  useEffect(() => {
    live.current = true;
    const g = liveGuard();
    getDashboard(view)
      .then(g.ok(setResult))
      .catch(
        g.ok(() =>
          setResult({
            as_of: "",
            sections: {},
            errors: Object.fromEntries(
              keys.map((k) => [k, "Could not load this card. Please retry."]),
            ),
          }),
        ),
      );
    return () => {
      live.current = false;
      g.stop();
    };
  }, [view, reloadRevision]);
  useEffect(() => { getSafeToSpend(view).then(setSafe).catch(() => setSafe(null)); }, [view, reloadRevision]);
  const pull = usePullToRefresh(async () => {
    setSyncError("");
    try {
      await syncNow();
      setReloadRevision((n) => n + 1);
    } catch (e) {
      setSyncError(e instanceof Error ? e.message : "Transaction refresh failed. Please retry.");
    }
  });
  async function retry(section: DashboardSection) {
    const gen = (generations.current[section] ?? 0) + 1;
    generations.current[section] = gen;
    setBusy((b) => ({ ...b, [section]: true }));
    try {
      const next = await getDashboard(view, section);
      if (!live.current || generations.current[section] !== gen) return;
      setResult((r) => ({
        ...r,
        sections: { ...r.sections, ...next.sections },
        errors: { ...r.errors, [section]: next.errors[section] },
      }));
    } catch {
      if (live.current && generations.current[section] === gen)
        setResult((r) => ({
          ...r,
          errors: {
            ...r.errors,
            [section]: "Could not load this card. Please retry.",
          },
        }));
    } finally {
      if (live.current && generations.current[section] === gen)
        setBusy((b) => ({ ...b, [section]: false }));
    }
  }
  function card<K extends DashboardSection>(
    name: K,
    render: (data: DashboardSections[K]) => ReactNode,
    action?: ReactNode,
  ) {
    const data = result.sections[name];
    return (
      <Panel name={name} action={action}>
        {busy[name] ? (
          <Skeleton name={name} />
        ) : result.errors[name] ? (
          <div
            role="alert"
            className="flex items-center justify-between gap-2 py-3 text-xs text-red-200"
          >
            <span>{result.errors[name]}</span>
            <button
              onClick={() => void retry(name)}
              className="rounded-lg bg-slate-800 px-3 text-slate-100"
            >
              Retry
            </button>
          </div>
        ) : data ? (
          render(data)
        ) : (
          <Skeleton name={name} />
        )}
      </Panel>
    );
  }
  const budgetData = result.sections.budgets;
  const attention = budgetData?.budgets
    .filter((b) => (b.pct ?? 0) >= 80)
    .sort((a, b) => (b.pct ?? 0) - (a.pct ?? 0));
  const goalData = result.sections.goals;
  return (
    <>
      <PullToRefreshIndicator {...pull} />
      <div className={`pull-content ${pull.pulling ? "is-pulling" : ""} ${pull.settling ? "is-settling" : ""}`} style={{ "--pull-distance": `${pull.distance}px` } as CSSProperties}>
      {syncError && <ErrorNote message={syncError} />}
    <div className="dash-grid flex flex-col gap-2 lg:grid lg:items-start lg:grid-cols-2">
      <div className="contents lg:flex lg:flex-col lg:gap-2">
      {card("hero", (d) => (
        <><Hero data={d} />{result.sections.accounts ? <BalanceFreshness accounts={result.sections.accounts.accounts} /> : <p className="py-1 text-[11px] text-slate-400">Balance update time unavailable</p>}</>
      ))}
      {card(
        "month",
        (d) => (
          <Month data={d} />
        ),
        <More to="/flow">Flow →</More>,
      )}
      {card(
        "upcoming",
        (d) => (
          <Upcoming data={d} />
        ),
        <More to="/recurring" />,
      )}
      {card(
        "recent",
        (d) =>
          d.transactions.length ? (
            <ul className="divide-y divide-slate-800">
              {d.transactions.map((t) => (
                <li key={t.transaction_id}>
                  <RecentRow transaction={t} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="dash-empty">No transactions yet.</p>
          ),
        <More to="/transactions" />,
      )}
      </div>
      <div className="contents lg:flex lg:flex-col lg:gap-2">
      <section className="dash-card" data-card="safe" aria-label="Safe to spend">
        <div className="flex min-h-11 items-center justify-between"><h2 className="text-sm font-semibold">Safe to spend</h2><span className="text-xs text-slate-400">{safe ? `Until ${new Date(`${safe.through}T12:00:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })}` : "Until payday"}</span></div>
        {safe ? <details><summary className="flex min-h-11 cursor-pointer list-none flex-col justify-center py-1"><p className={`text-3xl font-semibold tabular-nums ${safe.safe_to_spend < 0 ? "text-amber-300" : "text-emerald-300"}`}>{fmtUsd(safe.safe_to_spend)}</p><p className="mt-1 text-xs text-slate-400">{safe.days === 1 ? (safe.fallback ? "Month ends tomorrow" : "Payday is tomorrow") : `${fmtUsd(safe.per_day)}/day for ${safe.days} days`}{safe.fallback && safe.days !== 1 ? " · no payday detected" : ""}</p>{!safe.has_checking_account && <p className="mt-1 text-xs text-amber-200">No checking account in this scope; savings isn’t included.</p>}{safe.safe_to_spend < 0 && <p className="mt-1 text-xs text-amber-200">Bills and remaining budgets exceed spending cash.</p>}</summary><div className="mt-3 border-t border-slate-800 pt-2 text-xs text-slate-400">Cash {fmtUsd(safe.cash)} − bills {fmtUsd(safe.bills_total)} − budget left {fmtUsd(safe.budget_remaining)}{safe.upcoming_bills.map((b) => <p key={`${b.merchant_name}:${b.next_due_date}`} className="mt-1">{b.merchant_name} · {b.next_due_date} · {fmtUsd(b.amount)}</p>)}</div></details> : <p className="py-2 text-sm text-slate-400">Calculating your runway…</p>}
      </section>
      {health && health.txn_count > 0 && <section className="dash-card" data-card="health" aria-label="Data health">
        <div className="flex min-h-11 items-center justify-between gap-2"><h2 className="text-sm font-semibold">Data health · {monthLabel(healthMonth)}</h2><More to={`/cleanup?month=${healthMonth}`}>Review →</More></div>
        <p className="text-2xl font-semibold">{health.score} <span className="text-sm font-normal text-slate-400">{health.score === health.previous_month_score ? "same as" : `${health.score > health.previous_month_score ? "up" : "down"} ${Math.abs(health.score - health.previous_month_score)} from`} {new Date(`${previousMonth(healthMonth)}-01T12:00:00`).toLocaleDateString("en-US", {month:"short"})}</span></p>
        <p className="mt-2 text-xs text-slate-400">{(() => { const issue = Object.entries(health.issues).sort((a,b) => b[1].abs-a[1].abs)[0]; return issue ? `${fmtUsd(issue[1].abs)} in ${healthLabels[issue[0]] ?? "other flagged transactions"}` : "Nothing flagged"; })()} · {health.reviewed.pct_by_amount}% reviewed</p>
      </section>}
      {result.errors.budgets || !budgetData || busy.budgets ? (
        card("budgets", () => null)
      ) : attention!.length ? (
        card(
          "budgets",
          () => (
            <div className="space-y-3 pb-2">
              {attention!.map((b) => (
                <div key={b.category}>
                  <div className="mb-1 flex justify-between gap-2 text-xs">
                    <span className="truncate">{b.label}</span>
                    <span className="shrink-0 tabular-nums">
                      {fmtUsd(b.spent)} / {fmtUsd(b.monthly_limit)}
                    </span>
                  </div>
                  <Progress
                    value={b.pct ?? 0}
                    label={`${b.label} budget`}
                    color={budgetColor(b.pct)}
                  />
                  {paceNote(b) && <p className={`mt-1 text-xs ${paceTone(b)}`}>{paceNote(b)}</p>}
                  <p className={`mt-1 text-[11px] ${(b.pct ?? 0) >= 100 ? "text-red-300" : "text-amber-200"}`}>
                    {b.remaining < 0 ? `${fmtUsd(-b.remaining)} over` : `${b.pct}% used`}
                  </p>
                </div>
              ))}
            </div>
          ),
          <More to="/budgets" />,
        )
      ) : !budgetData.budgets.length && view !== BUSINESS ? (
        <Link data-card="budgets" to="/budgets" className="dash-cta">
          Set a monthly budget →
        </Link>
      ) : null}
      {card("accounts", (d) => (
        <Accounts
          accounts={d.accounts}
          onRefresh={() => {
            void retry("accounts");
            void retry("hero");
          }}
        />
      ))}
      {result.errors.goals || !goalData || busy.goals ? (
        card("goals", () => null)
      ) : goalData.goals.length ? (
        card(
          "goals",
          (d) => (
            <div className="space-y-3 pb-2">
              {d.goals.map((g) => (
                <Link key={g.id} to="/goals" className="block min-h-11">
                  <div className="mb-1 flex justify-between gap-2 text-xs">
                    <span className="truncate">{g.name}</span>
                    <span className="shrink-0">
                      {fmtUsd(g.progress)} / {fmtUsd(g.target_amount)}
                    </span>
                  </div>
                  {g.pct == null ? (
                    <p className="text-xs text-amber-200">
                      Progress unavailable
                    </p>
                  ) : (
                    <Progress value={g.pct} label={`${g.name} progress`} />
                  )}
                  {g.coverage_note && (
                    <p className="mt-1 text-xs text-amber-200">
                      {maskMoneyText(g.coverage_note)}
                    </p>
                  )}
                </Link>
              ))}
            </div>
          ),
          <More to="/goals" />,
        )
      ) : (
        <Link data-card="goals" to="/goals" className="dash-cta">
          Set a savings goal →
        </Link>
      )}
      </div>
      {view === BUSINESS && (
        <div className="order-last"><More to="/business">Business reports & tax export →</More></div>
      )}
    </div>
      </div>
    </>
  );
}
function RecentRow({
  transaction,
}: {
  transaction: DashboardSections["recent"]["transactions"][number];
}) {
  useBalanceVisibility();
  const { view } = usePeople();
  const navigate = useNavigate();
  return (
    <TransactionRow
      t={transaction}
      together={view === null || view === BUSINESS}
      showDate
      compactCategory
      onClick={() =>
        navigate(
          `/transactions?search=${encodeURIComponent(transaction.merchant_name || transaction.name)}`,
        )
      }
    />
  );
}
function Hero({ data: d }: { data: DashboardSections["hero"] }) {
  useBalanceVisibility();
  const { view, person } = usePeople();
  const business = view === BUSINESS;
  const series = d.comparable_series;
  const values = series.map((p) => p.net);
  const low = Math.min(...values),
    high = Math.max(...values);
  const points = values
    .map(
      (n, i) =>
        `${(i / Math.max(values.length - 1, 1)) * 100},${34 - ((n - low) / Math.max(high - low, 1)) * 30}`,
    )
    .join(" ");
  const stats: [string, number | null][] = business
    ? [
        ["Business cash", d.cash_balance],
        ["MTD profit", d.profit],
      ]
    : [
        ["Cash balance", d.cash_balance],
        ["Card balances", d.card_balances],
        ["Invested", d.invested],
      ];
  return (
    <>
      <Link
        to="/networth"
        className="block rounded-lg pb-2 pt-1"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-sm text-emerald-200">
            {business ? "Business net worth" : "Net worth"}
          </h2>
          <span aria-hidden="true" className="pr-11 text-emerald-200">
            ↗
          </span>
        </div>
        <div className="my-1 flex items-center justify-between gap-3">
          <p
            data-value="net-worth"
            className="text-3xl font-semibold tracking-tight tabular-nums sm:text-4xl"
          >
            {fmtUsd(d.net_worth)}
          </p>
          {values.length > 1 && (
            <svg
              aria-hidden="true"
              viewBox="0 0 100 40"
              className="h-10 w-20 shrink-0 text-emerald-300"
            >
              <polyline
                points={points}
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                vectorEffect="non-scaling-stroke"
              />
            </svg>
          )}
        </div>
        <p className="text-[11px] text-emerald-100">
          {d.comparable_change == null
            ? "Building comparable history"
            : `${d.comparable_change >= 0 ? "+" : "−"}${fmtUsd(Math.abs(d.comparable_change))} this month`}
          <span className="text-slate-300">
            {series.length > 1
              ? ` · since ${dueLabel(series[0].date, "0000-01-01")}`
              : ""}
          </span>
        </p>
      </Link>
      <dl
        className={`grid gap-2 border-t border-emerald-800/70 pt-3 ${business ? "grid-cols-2" : "grid-cols-3"}`}
      >
        {stats.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-[11px] text-slate-300">{label}</dt>
            <dd className="mt-1 text-sm font-semibold tabular-nums">
              {fmtUsd(value)}
            </dd>
          </div>
        ))}
      </dl>
      {view === null && (
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-emerald-800/70 pt-2 text-[11px]">
          {d.split.map((s) => (
            <span key={s.person_id}>
              {person(s.person_id)?.name}{" "}
              <span className="ml-1 font-medium tabular-nums">
                {fmtUsd(s.net)}
              </span>
            </span>
          ))}
        </div>
      )}
      <details className="absolute right-2 top-1 text-[11px] text-slate-300">
        <summary
          aria-label="About these balances"
          className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center"
        >
          <svg
            aria-hidden="true"
            viewBox="0 0 24 24"
            className="h-4 w-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
          >
            <circle cx="12" cy="12" r="9" />
            <path d="M12 11v6m0-10v1" />
          </svg>
        </summary>
        <p className="absolute right-0 z-[4] w-60 rounded-lg border border-slate-600 bg-slate-900 p-3 leading-5 shadow-xl">
          {maskMoneyText(d.comparison_note)} Cash uses current balances, falling back to
          available for {d.cash_fallback_count} accounts.{" "}
          {d.missing_balance_count > 0
            ? `${d.missing_balance_count} accounts have no current balance.`
            : ""}{" "}
          Card balances are amounts owed; invested is the current investment
          balance.
        </p>
      </details>
    </>
  );
}
function Month({ data: d }: { data: DashboardSections["month"] }) {
  useBalanceVisibility();
  const { view } = usePeople();
  const business = view === BUSINESS;
  const t = d.current.totals;
  const pace = (d.day / d.days) * 100;
  return (
    <div className="pb-1">
      <div className="flex items-end justify-between gap-2">
        <div>
          <p className="text-[11px] text-slate-400">
            {business ? "Expenses" : "Spent"}
          </p>
          <p
            data-value="spent"
            className="text-2xl font-semibold tracking-tight tabular-nums"
          >
            {fmtUsd(t.spending)}
          </p>
        </div>
        <div className="text-right">
          <p className="text-[11px] text-slate-400">Income</p>
          <p
            data-value="income"
            className="text-lg font-semibold text-emerald-300 tabular-nums"
          >
            {fmtUsd(t.income)}
          </p>
        </div>
      </div>
      <div className="relative mt-3">
        <Progress
          value={
            t.income > 0
              ? (t.spending / t.income) * 100
              : t.spending > 0
                ? 100
                : 0
          }
          label="Spending as percentage of income"
          amber={t.spending > t.income}
        />
        <span
          title={`${pace.toFixed(0)}% of month elapsed`}
          className="absolute -top-1 h-3.5 w-0.5 bg-slate-100"
          style={{ left: `${Math.min(pace, 99)}%` }}
        />
      </div>
      <p className="mt-2 text-[11px] text-slate-400">
        {fmtUsd(t.spending)} spent · day {d.day} of {d.days}
      </p>
      <div className="mt-2 flex items-center justify-between text-sm">
        <span>{business ? "Operating profit" : "Saved"}</span>
        <strong
          data-value="saved"
          className={t.saved < 0 ? "text-amber-200" : "text-emerald-300"}
        >
          {fmtUsd(business ? t.net_profit : t.saved)}
        </strong>
      </div>
      <p className="mt-1 text-[11px] leading-4 text-slate-400">
        {spendingComparison(d.current, d.prior)}
      </p>
      <div className="flex items-center justify-between gap-1">
        <More to="/recap">Last month's recap →</More>
        <details className="relative text-xs text-slate-400">
          <summary
            aria-label="Show monthly definitions"
            className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center"
          >
            <svg
              aria-hidden="true"
              viewBox="0 0 24 24"
              className="h-4 w-4"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            >
              <circle cx="12" cy="12" r="9" />
              <path d="M12 11v6m0-10v1" />
            </svg>
          </summary>
          <p className="absolute right-0 z-[3] w-60 rounded-lg border border-slate-600 bg-slate-900 p-3 text-xs leading-5 shadow-xl">
            Settled amounts, net of refunds. Saved = income − spending −
            transfers out, including investing. Unlinked card payments count as
            spending. Profit excludes owner movements. Bar = spent / income;
            white marker = month elapsed. Compares month to date with the same dates last month,
            clamping to the last day of a shorter month.
          </p>
        </details>
      </div>
    </div>
  );
}
function Upcoming({ data: d }: { data: DashboardSections["upcoming"] }) {
  useBalanceVisibility();
  const { view } = usePeople();
  return (
    <>
      {d.streams.length ? (
        <>
          <ul className="divide-y divide-slate-800">
            {d.streams.map((s) => {
              const soon =
                s.next_due_date! <=
                new Date(Date.parse(d.today + "T12:00:00Z") + 3 * 86400000)
                  .toISOString()
                  .slice(0, 10);
              return (
                <li key={s.stream_id}>
                  <Link
                    to="/recurring"
                    className="flex min-h-11 items-center justify-between gap-2 py-2"
                  >
                    <span className="min-w-0">
                      <span
                        className="block truncate text-sm"
                        title={displayName(s.merchant_name)}
                      >
                        {displayName(s.display_name)}
                      </span>
                      <span
                        className={`text-[11px] ${soon ? "font-medium text-amber-200" : "text-slate-400"}`}
                      >
                        {dueLabel(s.next_due_date!, d.today)}
                        {soon ? " · due soon" : ""}
                        {(view === null || view === BUSINESS) && (
                          <Owner id={s.person_id} className="ml-2" />
                        )}
                      </span>
                    </span>
                    <span className="shrink-0 text-sm tabular-nums">
                      {fmtUsd(s.last_amount ?? s.average_amount)}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
          <p className="flex justify-between border-t border-slate-700 py-2 text-xs">
            <span>
              Next 7 days
              {d.unestimated_count ? ` · ${d.unestimated_count} unknown` : ""}
            </span>
            <strong>{fmtUsd(d.total)}</strong>
          </p>
        </>
      ) : (
        <p className="dash-empty">Nothing due this week</p>
      )}
    </>
  );
}
const groups = [
  { label: "Cash", types: ["depository"] },
  { label: "Credit cards", types: ["credit"] },
  { label: "Investments", types: ["investment"] },
  { label: "Loans", types: ["loan"] },
  { label: "Other accounts", types: ["other"] },
];
function Accounts({
  accounts,
  onRefresh,
}: {
  accounts: Account[];
  onRefresh: () => void;
}) {
  useBalanceVisibility();
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  async function refresh() {
    setRefreshing(true);
    setError("");
    try {
      await refreshBalances();
      if (live.current) onRefresh();
    } catch {
      if (live.current) setError("Balance refresh failed. Please retry.");
    } finally {
      if (live.current) setRefreshing(false);
    }
  }
  return (
    <>
      <button
        className="dash-refresh text-xs text-emerald-300"
        disabled={refreshing}
        onClick={() => void refresh()}
      >
        {refreshing ? "Refreshing…" : "Refresh balances"}
      </button>
      {error && (
        <div
          role="alert"
          className="flex items-center justify-between gap-2 text-xs text-red-200"
        >
          <span>{error}</span>
          <button className="px-2" onClick={() => void refresh()}>
            Retry
          </button>
        </div>
      )}
      {!accounts.length ? (
        <p className="dash-empty">
          No accounts. <More to="/settings">Connect an institution →</More>
        </p>
      ) : (
        groups.map((group) => {
          const rows = accounts.filter((a) =>
            group.label === "Other accounts"
              ? !["depository", "credit", "investment", "loan"].includes(a.type)
              : group.types.includes(a.type),
          );
          if (!rows.length) return null;
          const known = rows.filter((a) => accountBalance(a) != null);
          const subtotal = known.length
            ? known.reduce((n, a) => n + accountBalance(a)!, 0)
            : null;
          return (
            <details key={group.label} className="border-t border-slate-800">
              <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-2 text-sm flex-wrap">
                <span>
                  {group.label}{" "}
                  <span className="text-xs text-slate-400">
                    ({rows.length})
                  </span>{" "}
                  <span aria-hidden="true" className="text-slate-400">
                    ⌄
                  </span>
                </span>
                <span className="shrink-0 tabular-nums">
                  {fmtUsd(subtotal)}
                  {known.length < rows.length ? "*" : ""}
                </span>
                <span className="w-full"><BalanceFreshness accounts={rows} /></span>
              </summary>
              <ul className="divide-y divide-slate-800">
                {rows.map((a) => (
                  <li
                    key={a.account_id}
                    className="flex items-center justify-between gap-3 py-2"
                  >
                    <span className="min-w-0">
                      <span className="block truncate text-xs" title={displayName(a.name)}>
                        {displayName(a.name)}
                      </span>
                      <span className="block truncate text-[11px] text-slate-400">
                        {displayName(a.institution_name)} ····{a.mask ?? "????"}
                      </span>
                    </span>
                    <span className="shrink-0 text-xs tabular-nums">
                      {fmtUsd(accountBalance(a))}
                    </span>
                  </li>
                ))}
              </ul>
              {known.length < rows.length && (
                <p className="pb-2 text-xs text-amber-200">
                  * Subtotal includes known balances only.
                </p>
              )}
            </details>
          );
        })
      )}
    </>
  );
}
