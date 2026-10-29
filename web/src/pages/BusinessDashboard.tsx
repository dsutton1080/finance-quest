import { maskMoneyText } from "../lib/display";
import BalanceFreshness from "../components/BalanceFreshness";
import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useReport } from "../lib/useReport";
import { ErrorState } from "../components/PageState";
import { EmptyState } from "../components/PageState";
import { ReactNode, useState } from "react";
import {
  BUSINESS,
  ExpenseCategory,
  fmtUsd,
  getAccounts,
  getProfitAndLoss,
  getTransactions,
  taxCsvUrl,
} from "../lib/api";
import { Owner, usePeople } from "../lib/people";
import { Card, Spinner } from "../components/Card";

function today() {
  return new Date().toLocaleDateString("en-CA");
}
const field =
  "mt-1 w-full min-w-0 rounded-md border border-slate-700 bg-slate-800 px-2 py-2 text-base sm:text-sm";

export function ExpenseList({ rows }: { rows: ExpenseCategory[] }) {
  useBalanceVisibility();
  return rows.length ? (
    <ul className="divide-y divide-slate-800 text-sm">
      {rows.map((c) => (
        <li key={c.category} className="flex justify-between gap-3 py-2">
          <span className="min-w-0 break-words">{c.label}</span>
          <span className="shrink-0 tabular-nums">{fmtUsd(c.amount)}</span>
        </li>
      ))}
    </ul>
  ) : (
    <EmptyState>No business expenses in this range.</EmptyState>
  );
}

export function BusinessSpending() {
  useBalanceVisibility();
  const [month, setMonth] = useState(today().slice(0, 7));
  const valid = /^\d{4}-\d{2}$/.test(month);
  const {
    data: report,
    error,
    retry,
  } = useReport(month, () => {
    const [year, m] = month.split("-").map(Number);
    return valid
      ? getProfitAndLoss(
          `${month}-01`,
          `${month}-${new Date(year, m, 0).getDate()}`,
        )
      : Promise.resolve(null);
  });
  return (
    <Card title="Business spending by category">
      <label className="block max-w-xs text-xs text-slate-400">
        Month
        <input
          className={field}
          type="month"
          value={month}
          onChange={(e) => setMonth(e.target.value)}
        />
      </label>
      {!valid ? (
        <p role="status">Choose a month.</p>
      ) : error ? (
        <ErrorState message={error} retry={retry} />
      ) : report ? (
        <>
          <p className="my-3 text-lg">Expenses: {fmtUsd(report.expenses)}</p>
          <ExpenseList rows={report.expenses_by_category} />
        </>
      ) : (
        <Spinner />
      )}
      <p className="mt-3 text-xs text-slate-400">
        Budgets are personal. Business expenses include refunds and exclude
        owner movements and matched transfers.
      </p>
    </Card>
  );
}

function Report<T>({
  report,
  children,
}: {
  report: { data?: T; error?: string; retry: () => void };
  children: (data: T) => ReactNode;
}) {
  return report.error ? (
    <ErrorState message={report.error} retry={report.retry} />
  ) : report.data ? (
    <>{children(report.data)}</>
  ) : (
    <Spinner />
  );
}

export default function BusinessDashboard() {
  useBalanceVisibility();
  const { businessLabel } = usePeople();
  const endToday = today();
  const [start, setStart] = useState(`${endToday.slice(0, 4)}-01-01`);
  const [end, setEnd] = useState(endToday);
  const validRange = Boolean(start && end && start <= end);
  const month = useReport(endToday, () =>
    getProfitAndLoss(`${endToday.slice(0, 7)}-01`, endToday),
  );
  const ytd = useReport(endToday, () =>
    getProfitAndLoss(`${endToday.slice(0, 4)}-01-01`, endToday),
  );
  const accounts = useReport("business", () => getAccounts(BUSINESS));
  const recent = useReport("business", () =>
    getTransactions({ person: BUSINESS, limit: 10 }),
  );
  const {
    data: tax,
    error: taxError,
    retry: retryTax,
  } = useReport(`${start}:${end}`, () =>
    validRange ? getProfitAndLoss(start, end) : Promise.resolve(null),
  );
  return (
    <div className="space-y-4">
      <Card title={businessLabel}>
        <div className="grid gap-3 sm:grid-cols-2">
          {[
            ["This month", month],
            ["Year to date", ytd],
          ].map(([label, value]) => (
            <div
              key={String(label)}
              className="min-w-0 rounded-lg bg-slate-950 p-3"
            >
              <h3 className="mb-2 text-sm text-slate-400">{String(label)}</h3>
              <Report report={value as typeof month}>
                {(p) => (
                  <>
                    <dl className="grid grid-cols-2 gap-2 text-sm">
                      <dt>Income</dt>
                      <dd className="text-right">{fmtUsd(p.income)}</dd>
                      <dt>Expenses</dt>
                      <dd className="text-right">{fmtUsd(p.expenses)}</dd>
                      <dt>Net profit</dt>
                      <dd
                        className={`text-right font-semibold ${p.net_profit < 0 ? "text-red-300" : "text-emerald-300"}`}
                      >
                        {fmtUsd(p.net_profit)}
                      </dd>
                      <dt>Owner draws</dt>
                      <dd className="text-right">{fmtUsd(p.owner_draws)}</dd>
                      <dt>Contributions</dt>
                      <dd className="text-right">
                        {fmtUsd(p.owner_contributions)}
                      </dd>
                    </dl>
                    <p className="mt-3 text-xs text-slate-400">
                      Transactions synced through{" "}
                      {p.data_freshness.transactions_synced_through ??
                        "unknown"}
                      . Balances as of{" "}
                      {p.data_freshness.balances_as_of?.slice(0, 10) ??
                        "unknown"}
                      .
                    </p>
                    {p.data_freshness.warnings.map((w) => (
                      <p key={w} className="mt-1 text-xs text-amber-300">
                        {maskMoneyText(w)}
                      </p>
                    ))}
                    {(p.unclassified_inflows !== 0 ||
                      p.external_transfers_out !== 0) && (
                      <p className="mt-2 text-xs text-amber-300">
                        Review unclassified inflows (
                        {fmtUsd(p.unclassified_inflows)}) and external transfers
                        ({fmtUsd(p.external_transfers_out)}); these are excluded
                        from profit.
                      </p>
                    )}
                  </>
                )}
              </Report>
            </div>
          ))}
        </div>
      </Card>
      <TaxSetAside report={ytd} accounts={accounts.data?.accounts ?? []} />
      <Card title="Business accounts">
        <Report report={accounts}>
          {({ accounts: rows }) => (
            <>
              <BalanceFreshness accounts={rows} />
              <ul className="divide-y divide-slate-800">
                {rows.map((a) => (
                  <li key={a.account_id} className="py-2 text-sm">
                    <div className="flex justify-between gap-2">
                      <span className="min-w-0 break-words">
                        {displayName(a.name)} ····{a.mask}
                      </span>
                      <span className="shrink-0">
                        {fmtUsd(a.current_balance)}
                      </span>
                    </div>
                    <Owner id={a.person_id} />
                  </li>
                ))}
              </ul>
              {!rows.length && (
                <EmptyState>Mark business accounts in Settings.</EmptyState>
              )}
            </>
          )}
        </Report>
      </Card>
      <Card title="Expenses this month">
        <Report report={month}>
          {(p) => <ExpenseList rows={p.expenses_by_category} />}
        </Report>
      </Card>
      <Card title="Recent business transactions">
        <Report report={recent}>
          {({ transactions: rows }) => (
            <>
              <ul className="divide-y divide-slate-800 text-sm">
                {rows.map((t) => (
                  <li key={t.transaction_id} className="py-2">
                    <div className="flex justify-between gap-2">
                      <span className="min-w-0 truncate">
                        {displayName(t.merchant_name || t.name)}
                      </span>
                      <span className="shrink-0">{fmtUsd(-t.amount)}</span>
                    </div>
                    <p className="mt-1 flex flex-wrap gap-2 text-xs text-slate-400">
                      <span>{t.date}</span>
                      <Owner id={t.person_id} />
                      <span>{t.flow?.replaceAll("_", " ")}</span>
                      {t.pending ? <span>pending</span> : null}
                    </p>
                  </li>
                ))}
              </ul>
              {!rows.length && (
                <EmptyState>No business transactions.</EmptyState>
              )}
            </>
          )}
        </Report>
      </Card>
      <Card title="Tax report">
        <p className="mb-3 text-sm text-slate-400">
          Business expenses by effective category. Export for your records.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="min-w-0 text-xs text-slate-400">
            From
            <input
              type="date"
              value={start}
              onChange={(e) => setStart(e.target.value)}
              className={field}
            />
          </label>
          <label className="min-w-0 text-xs text-slate-400">
            Through
            <input
              type="date"
              value={end}
              onChange={(e) => setEnd(e.target.value)}
              className={field}
            />
          </label>
        </div>
        {!validRange ? (
          <p className="mt-3 text-sm text-amber-300">
            Choose a start date on or before the end date.
          </p>
        ) : taxError ? (
          <ErrorState message={taxError} retry={retryTax} />
        ) : tax ? (
          <>
            <p className="mt-3 text-lg">
              Business expenses: {fmtUsd(tax.expenses)}
            </p>
            <ExpenseList rows={tax.expenses_by_category} />
            <a
              className="mt-3 inline-flex min-h-11 items-center rounded-md bg-emerald-600 px-3 text-sm"
              href={taxCsvUrl(start, end)}
            >
              Export expense CSV
            </a>
          </>
        ) : (
          <Spinner />
        )}
        <p className="mt-3 text-xs text-slate-400">
          Settled expenses minus refunds, using effective categories. Owner
          draws, contributions and matched transfers are excluded. Unclassified
          deposits need review.
        </p>
      </Card>
    </div>
  );
}

function TaxSetAside({ report, accounts }: { report: ReturnType<typeof useReport<{net_profit: number}>>; accounts: {name: string; current_balance: number | null}[] }) {
  const [rate, setRate] = useState(() => Number(localStorage.getItem("fq.business-tax-rate") || "30"));
  const due = (() => { const now = new Date(); const y = now.getFullYear(); const dates = [new Date(y, 3, 15), new Date(y, 5, 15), new Date(y, 8, 15), new Date(y + 1, 0, 15)]; return dates.find((d) => d >= now) || dates[3]; })();
  const taxAccount = accounts.find((a) => /tax|savings/i.test(a.name));
  return <Card title="Estimated tax set-aside">
    <label className="float-right text-xs text-slate-400">Rate <input inputMode="decimal" value={rate} onChange={(e) => { const n = Number(e.target.value); setRate(n); localStorage.setItem("fq.business-tax-rate", String(n)); }} className="ml-1 w-14 rounded bg-slate-800 px-1 py-1 text-base" />%</label>
    <Report report={report}>{(p) => { const amount = Math.max(0, p.net_profit * rate / 100); return <div className="space-y-1 text-sm"><p>YTD profit <strong className="float-right">{fmtUsd(p.net_profit)}</strong></p><p>Set aside <strong className="float-right text-emerald-300">{fmtUsd(amount)}</strong></p>{taxAccount && <p>In {displayName(taxAccount.name)} <strong className="float-right">{fmtUsd(taxAccount.current_balance)}</strong></p>}<p className="pt-2 text-xs text-slate-400">Estimate only · next federal due {due.toLocaleDateString("en-US", {month:"short", day:"numeric"})} · quarterly estimate {fmtUsd(amount / 4)}</p></div>; }}</Report>
  </Card>;
}
