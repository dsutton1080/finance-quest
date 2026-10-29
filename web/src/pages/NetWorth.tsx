import { maskMoneyText } from "../lib/display";
import BalanceFreshness from "../components/BalanceFreshness";
import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useReport } from "../lib/useReport";
import { currentTotals } from "../lib/pages";
import { ErrorState } from "../components/PageState";
import { EmptyState } from "../components/PageState";
import { useState } from "react";
import { BUSINESS, fmtUsd, getAccounts, getNetWorth } from "../lib/api";
import { Card, Spinner } from "../components/Card";
import { Owner, usePeople } from "../lib/people";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const RANGES = [30, 90, 365] as const;
const time = (d: string) => Date.parse(`${d}T00:00:00Z`);
const shortDate = (value: number) =>
  new Date(value).toLocaleDateString("en-US", {
    timeZone: "UTC",
    month: "short",
    day: "numeric",
  });
const compactUsd = (v: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(v);
const GROUPS = [
  { title: "Cash", types: ["depository"] },
  { title: "Credit & loans", types: ["credit", "loan"] },
  { title: "Investments", types: ["investment"] },
  { title: "Other accounts", types: ["other"] },
];

export default function NetWorth() {
  const hidden = useBalanceVisibility();
  const { view } = usePeople();
  const [days, setDays] = useState<number>(90);
  const historyReport = useReport(`${view}:${days}`, () =>
    getNetWorth(days, view),
  );
  const accountReport = useReport(String(view), () => getAccounts(view));
  const history = historyReport.data;
  const accounts = accountReport.data?.accounts ?? [];
  const totals = currentTotals(accounts);
  const { history_start, as_of, window_start } = history ?? {};
  const pending = !history;
  const chartSeries = history?.comparable_series ?? [];
  const quality = history?.snapshot_quality ?? [];
  const points = chartSeries.map((p) => ({ ...p, timestamp: time(p.date) }));
  const showOwner = view === null || view === BUSINESS;
  const limited =
    history_start && time(history_start) > time(as_of!) - days * 86400000;

  return (
    <div className="compact-page space-y-3">
      <Card title="Net worth">
        <div aria-label="Current account totals" className="mb-3">
          {accountReport.error ? (
            <ErrorState
              message={accountReport.error}
              retry={accountReport.retry}
            />
          ) : !accountReport.data ? (
            <Spinner />
          ) : (
            <>
              <p className="text-xs text-slate-400">
                Current net worth · all available accounts now
              </p>
              <p
                data-current-net
                className="mt-1 text-3xl font-semibold text-emerald-300 tabular-nums"
              >
                {fmtUsd(totals.net)}
              </p>
              <BalanceFreshness accounts={accounts} />
              <p className="mt-1 text-xs text-slate-400">
                Assets {fmtUsd(totals.assets)} · Liabilities{" "}
                {fmtUsd(totals.liabilities)}
                {totals.missing > 0 &&
                  ` · ${totals.missing} balances unavailable`}
              </p>
            </>
          )}
        </div>
        {historyReport.error ? (
          <ErrorState
            message={historyReport.error}
            retry={historyReport.retry}
          />
        ) : pending ? (
          <div
            aria-busy="true"
            className="flex h-48 items-center justify-center rounded-lg bg-slate-800/50"
          >
            <Spinner />
          </div>
        ) : (
          <>
            {chartSeries.length < 2 ? (
              <p className="py-6 text-sm text-slate-500">
                Not enough snapshot history yet. Check back after the next
                nightly snapshot.
              </p>
            ) : (
              <div
                className="h-48 min-w-0 sm:h-64"
                role="img"
                aria-label={`${days}-day net worth chart; ${chartSeries.length} points from ${chartSeries[0].date} to ${chartSeries[chartSeries.length - 1].date}`}
                aria-busy={pending}
              >
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart
                    data={points}
                    margin={{ top: 8, right: 8, bottom: 4, left: 0 }}
                  >
                    <CartesianGrid stroke="#1e293b" vertical={false} />
                    <XAxis
                      type="number"
                      dataKey="timestamp"
                      scale="time"
                      domain={[time(window_start!), time(as_of!)]}
                      ticks={[
                        time(window_start!),
                        (time(window_start!) + time(as_of!)) / 2,
                        time(as_of!),
                      ]}
                      tickFormatter={shortDate}
                      stroke="#a8b5c8"
                      fontSize={10}
                      minTickGap={16}
                      tickMargin={8}
                    />
                    <YAxis hide={hidden}
                      stroke="#a8b5c8"
                      fontSize={10}
                      width={48}
                      tickCount={4}
                      tickFormatter={compactUsd}
                    />
                    <Tooltip wrapperStyle={hidden ? { display: "none" } : undefined}
                      contentStyle={{
                        background: "#0f172a",
                        border: "1px solid #334155",
                        fontSize: 12,
                      }}
                      labelFormatter={(v) => shortDate(Number(v))}
                      formatter={(v) => fmtUsd(Number(v))}
                    />
                    <Area
                      type="linear"
                      dataKey="assets"
                      name="Assets"
                      stroke="#94a3b8"
                      fill="#94a3b811"
                      isAnimationActive={false}
                    />
                    <Area
                      type="linear"
                      dataKey="liabilities"
                      name="Liabilities"
                      stroke="#f59e0b"
                      fill="#f59e0b11"
                      isAnimationActive={false}
                    />
                    <Area
                      type="linear"
                      dataKey="net"
                      name="Comparable net worth"
                      stroke="#34d399"
                      fill="#34d39922"
                      isAnimationActive={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
            <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
              <span className="text-emerald-300">
                <i
                  aria-hidden="true"
                  className="mr-1 inline-block h-2 w-2 rounded-full bg-current"
                />
                Comparable net worth
              </span>
              <span>
                <i
                  aria-hidden="true"
                  className="mr-1 inline-block h-2 w-2 rounded-full bg-current"
                />
                Assets
              </span>
              <span className="text-amber-300">
                <i
                  aria-hidden="true"
                  className="mr-1 inline-block h-2 w-2 rounded-full bg-current"
                />
                Liabilities
              </span>
            </div>
            <p data-comparable-change className="mt-3 text-xs text-emerald-300">
              Change (accounts with full history):{" "}
              {fmtUsd(history!.comparable_change)}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              {days}-day window · {shortDate(time(window_start!))} –{" "}
              {shortDate(time(as_of!))} · {history!.comparable_account_count} of{" "}
              {history!.current_account_count} accounts
            </p>
            {quality.length > 0 && <p className="mt-2 text-xs text-amber-200"><i aria-hidden="true" className="mr-1 inline-block h-2 w-2 rounded-full bg-current" />Snapshot gaps: {quality.slice(0, 3).map((q) => `${shortDate(time(q.date))} ${q.kind === "partial" ? `${q.account_count}/${q.expected_account_count} accounts` : "missing"}`).join(" · ")}{quality.length > 3 ? ` · +${quality.length - 3} more` : ""}</p>}
          </>
        )}
        <div
          className="mb-4 grid grid-cols-3 gap-2"
          role="group"
          aria-label="History range"
        >
          {RANGES.map((r) => {
            const sameHistory =
              !!history &&
              r > 30 &&
              (!history_start ||
                time(history_start) >= time(as_of!) - 30 * 86400000);
            return (
              <button
                key={r}
                aria-pressed={days === r}
                onClick={() => setDays(r)}
                className={`min-h-11 rounded-lg px-2 py-2 text-sm ${days === r ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30" : "bg-slate-800/60 text-slate-400 hover:bg-slate-800"}`}
              >
                {r}d
                {sameHistory && (
                  <span className="mt-0.5 block text-xs">Same history</span>
                )}
              </button>
            );
          })}
        </div>
        <details>
          <summary className="flex min-h-11 cursor-pointer items-center text-xs text-slate-400">
            About these numbers ⌄
          </summary>
          <div className="space-y-2 pb-2 text-xs leading-5 text-slate-400">
            <p>
              Current net worth uses known current balances. Cash and
              investments are assets; credit and loans are liabilities. Missing
              balances are excluded.
            </p>
            {history && (
              <>
                <p>{maskMoneyText(history.comparison_note)}</p>
                <p>
                  {history_start
                    ? `History starts ${shortDate(time(history_start))}, ${history_start.slice(0, 4)}. ${limited ? "Earlier dates have no snapshots. " : ""}`
                    : "No saved snapshots yet. "}
                  Nightly snapshots add history; today uses current balances.
                </p>
                {history.coverage_changes.map((e, i) => (
                  <p key={i} className="text-amber-200">
                    {maskMoneyText(e.note)}
                  </p>
                ))}
              </>
            )}
          </div>
        </details>
      </Card>
      <Card title="Accounts">
        <p className="mb-1 text-xs text-slate-500">
          Current balances. Credit and loans count as liabilities.
        </p>
        {accountReport.error ? (
          <ErrorState
            message={accountReport.error}
            retry={accountReport.retry}
          />
        ) : !accountReport.data ? (
          <Spinner />
        ) : (
          accounts.length === 0 && (
            <EmptyState>No visible accounts in this view.</EmptyState>
          )
        )}
        <div className="divide-y divide-slate-800">
          {GROUPS.map((group) => {
            const rows = accounts.filter(
              (a) =>
                group.types.includes(a.type) ||
                (group.title === "Other accounts" &&
                  !["depository", "investment", "credit", "loan"].includes(
                    a.type,
                  )),
            );
            if (!rows.length) return null;
            const known = rows.filter((a) => a.current_balance !== null);
            const total = known.length
              ? known.reduce((n, a) => n + a.current_balance!, 0)
              : null;
            const missing = rows.filter(
              (a) => a.current_balance == null,
            ).length;
            return (
              <details key={`${view}:${group.title}`}>
                <summary className="flex min-h-11 cursor-pointer flex-wrap items-center justify-between gap-1 text-sm">
                  <h3 className="font-medium">
                    {group.title}{" "}
                    <span className="text-xs text-slate-500">
                      ({rows.length})
                    </span>{" "}
                    <span aria-hidden="true" className="text-slate-400">
                      ⌄
                    </span>
                  </h3>
                  <p className="font-semibold tabular-nums">
                    {fmtUsd(total)}
                    {missing > 0 && (
                      <span className="ml-1 text-xs font-normal text-slate-500">
                        + {missing} unavailable
                      </span>
                    )}
                  </p>
                  <span className="w-full"><BalanceFreshness accounts={rows} /></span>
                </summary>
                <ul className="divide-y divide-slate-800 sm:hidden">
                  {rows.map((a) => (
                    <li key={a.account_id} className="py-3">
                      <div className="flex items-start gap-3">
                        <div className="min-w-0 flex-1">
                          <p
                            className="truncate text-sm font-medium"
                            title={displayName(a.name)}
                          >
                            {displayName(a.name)}
                          </p>
                          <p className="mt-1 truncate text-xs text-slate-400">
                            {displayName(a.institution_name) || "Institution"}
                            {a.mask ? ` · ····${a.mask}` : ""}
                          </p>
                        </div>
                        <p
                          className={`shrink-0 text-sm font-semibold tabular-nums ${a.type === "credit" || a.type === "loan" ? "text-amber-300" : "text-emerald-300"}`}
                        >
                          {fmtUsd(a.current_balance)}
                        </p>
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-slate-500">
                        <span className="capitalize">
                          {a.subtype?.replaceAll("_", " ") ?? a.type}
                        </span>
                        {showOwner && <Owner id={a.person_id} />}
                      </div>
                    </li>
                  ))}
                </ul>
                <table className="hidden w-full text-sm sm:table">
                  <thead>
                    <tr className="text-left text-xs text-slate-500">
                      <th className="py-2 font-normal">Account</th>
                      <th className="font-normal">Type</th>
                      {showOwner && <th className="font-normal">Owner</th>}
                      <th className="text-right font-normal">Balance</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800">
                    {rows.map((a) => (
                      <tr key={a.account_id}>
                        <td className="py-3 pr-3">
                          <p className="font-medium [overflow-wrap:anywhere]">
                            {displayName(a.name)}
                          </p>
                          <p className="text-xs text-slate-500">
                            {displayName(a.institution_name)}
                            {a.mask ? ` · ····${a.mask}` : ""}
                          </p>
                        </td>
                        <td className="pr-3 text-slate-400">
                          {a.subtype?.replaceAll("_", " ") ?? a.type}
                        </td>
                        {showOwner && (
                          <td className="pr-3">
                            <Owner id={a.person_id} />
                          </td>
                        )}
                        <td
                          className={`text-right tabular-nums ${a.type === "credit" || a.type === "loan" ? "text-amber-300" : "text-emerald-300"}`}
                        >
                          {fmtUsd(a.current_balance)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
