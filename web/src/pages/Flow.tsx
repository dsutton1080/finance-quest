import { maskMoneyText } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  BUSINESS,
  FlowNode,
  FlowRow,
  fmtUsd,
  getMoneyFlow,
  liveGuard,
  MoneyFlow,
} from "../lib/api";
import { usePeople } from "../lib/people";
import { ErrorState } from "../components/PageState";
import { Chevron, LoadingRows } from "../components/SettingsUI";
import {
  defaultFlowPeriod,
  flowPeriod,
  flowRangeLabel,
  flowTransactionUrl,
  splitFlowRows,
  validFlowRange,
} from "../lib/flow";
export { flowPeriod } from "../lib/flow";
const percent = (p: number | null) =>
  p === null ? "Income unavailable" : `${p.toLocaleString()}% of income`;
const palette = [
  "#60a5fa",
  "#a78bfa",
  "#fb923c",
  "#f472b6",
  "#fbbf24",
  "#818cf8",
  "#38bdf8",
  "#e879f9",
];
function color(row: FlowRow) {
  if (row.kind === "income") return "#4ade80";
  if (row.kind === "saving") return "#2dd4bf";
  if (row.kind === "deficit") return "#fb7185";
  if (row.kind === "equity" || row.kind === "refund") return "#c4b5fd";
  let h = 0;
  for (const c of row.categories.join() || row.kind)
    h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return palette[h % palette.length];
}
function FlowPanel({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  useBalanceVisibility();
  return (
    <section className="flow-panel">
      <h2 className="text-sm font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export default function Flow() {
  const hidden = useBalanceVisibility();
  const { view } = usePeople();
  const navigate = useNavigate();
  const [period, setPeriod] = useState(defaultFlowPeriod),
    [custom, setCustom] = useState(flowPeriod(defaultFlowPeriod()));
  const range = period === "custom" ? custom : flowPeriod(period),
    invalid = !validFlowRange(range);
  const [result, setResult] = useState<{
      key: string;
      data?: MoneyFlow;
      error?: string;
    }>(),
    [revision, setRevision] = useState(0);
  const key = `${view}:${range.start}:${range.end}:${revision}`;
  useEffect(() => {
    const guard = liveGuard();
    if (!invalid)
      getMoneyFlow(range.start, range.end, view)
        .then(guard.ok((data) => setResult({ key, data })))
        .catch(guard.ok((e: Error) => setResult({ key, error: e.message })));
    return guard.stop;
  }, [view, range.start, range.end, invalid, key]);
  const current = result?.key === key ? result : undefined,
    data = current?.data;
  const [mode, setMode] = useState<"breakdown" | "diagram">(() =>
    window.matchMedia("(min-width: 1024px)").matches ? "diagram" : "breakdown",
  );
  const [all, setAll] = useState(false),
    [selected, setSelected] = useState<FlowRow | null>(null);
  useEffect(() => {
    setAll(false);
    setSelected(null);
  }, [view, range.start, range.end]);
  function open(row: FlowRow) {
    setSelected(row);
    if (data && row.flows.length)
      navigate(
        flowTransactionUrl(
          row,
          data,
          view === BUSINESS ? { books: "business" } : { person: view },
        ),
      );
  }
  const business = view === BUSINESS;
  const field =
    "mt-1 block w-full min-w-0 rounded-lg border border-slate-600 bg-slate-800 px-2 text-base sm:text-sm";
  const rows = data ? splitFlowRows(data.breakdown) : null;
  return (
    <div className="flow-page mx-auto max-w-5xl space-y-3">
      <h1 className="text-2xl font-semibold tracking-tight">Money flow</h1>
      <div
        role="group"
        aria-label="Common periods"
        className="grid grid-cols-3 gap-2"
      >
        {[
          ["month", "This month"],
          ["last", "Last month"],
        ].map(([value, label]) => (
          <button
            key={value}
            aria-pressed={period === value}
            onClick={() => setPeriod(value)}
            className={`rounded-lg border px-1 text-xs font-medium ${period === value ? "border-emerald-700 bg-emerald-950 text-emerald-200" : "border-slate-700 bg-slate-900 text-slate-300"}`}
          >
            {label}
          </button>
        ))}
        <label className="relative block min-w-0">
          <span className="sr-only">Period</span>
          <select
            aria-label="Period"
            value={["month", "last"].includes(period) ? "" : period}
            onChange={(e) => setPeriod(e.target.value)}
            className="h-11 w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 pl-2 pr-1 text-base text-slate-300 sm:text-xs"
          >
            <option value="" disabled>
              More periods
            </option>
            <option value="three">Last 3 months</option>
            <option value="year">Year to date</option>
            <option value="twelve">Last 12 months</option>
            <option value="custom">Custom range</option>
          </select>
        </label>
      </div>
      {period === "custom" && (
        <div className="grid gap-2 min-[360px]:grid-cols-2">
          <label className="min-w-0 text-xs text-slate-400">
            From
            <input
              aria-label="From"
              type="date"
              value={custom.start}
              onChange={(e) => setCustom({ ...custom, start: e.target.value })}
              className={field}
            />
          </label>
          <label className="min-w-0 text-xs text-slate-400">
            To
            <input
              aria-label="To"
              type="date"
              value={custom.end}
              onChange={(e) => setCustom({ ...custom, end: e.target.value })}
              className={field}
            />
          </label>
        </div>
      )}
      {invalid ? (
        <p
          role="alert"
          className="rounded-lg border border-amber-800 p-3 text-sm text-amber-200"
        >
          Choose a valid start and end date, with start on or before end.
        </p>
      ) : current?.error ? (
        <ErrorState
          message={current.error}
          retry={() => setRevision((n) => n + 1)}
        />
      ) : !data ? (
        <div className="flow-panel">
          <LoadingRows label="money flow" />
          <LoadingRows label="spending breakdown" />
        </div>
      ) : (
        <>
          <p className="text-xs text-slate-400">
            {flowRangeLabel(data)} · settled transactions
          </p>
          <section
            aria-label="Period totals"
            className="flow-panel border-emerald-800 bg-emerald-950/40"
          >
            <div className="grid grid-cols-2 gap-4">
              <div>
                <p className="text-xs text-slate-300">Income</p>
                <p
                  data-flow-value="income"
                  className="mt-1 text-2xl font-semibold tracking-tight text-emerald-300 tabular-nums"
                >
                  {fmtUsd(data.totals.income)}
                </p>
              </div>
              <div>
                <p className="text-xs text-slate-300">
                  {business ? "Expenses" : "Spent"}
                </p>
                <p
                  data-flow-value="spending"
                  className="mt-1 text-2xl font-semibold tracking-tight tabular-nums"
                >
                  {fmtUsd(data.totals.spending)}
                </p>
              </div>
            </div>
            <div className="mt-3 flex items-center justify-between gap-2 border-t border-emerald-800/70 pt-3 text-sm">
              <span>
                {business ? "Operating profit" : "Saved"}
                {!business && (
                  <span className="ml-2 text-xs text-slate-400">
                    {data.totals.savings_rate === null
                      ? "No income"
                      : `${data.totals.savings_rate}%`}
                  </span>
                )}
              </span>
              <strong
                data-flow-value="saved"
                className={
                  (business ? data.totals.net_profit : data.totals.saved) < 0
                    ? "text-amber-200"
                    : "text-emerald-300"
                }
              >
                {fmtUsd(business ? data.totals.net_profit : data.totals.saved)}
              </strong>
            </div>
          </section>
          {(data.coverage.partial ||
            data.coverage.data_freshness.warnings.length > 0) && (
            <details className="rounded-lg border border-amber-900 bg-amber-950/30 px-3 text-amber-200">
              <summary className="flex min-h-11 cursor-pointer items-center text-xs font-medium">
                {data.coverage.partial
                  ? "Partial history · totals may be incomplete"
                  : "Data freshness notice"}
              </summary>
              <div className="pb-3 text-xs leading-5">
                {data.coverage.partial && (
                  <p>
                    Observed history: {data.coverage.start ?? "unknown"} through{" "}
                    {data.coverage.end ?? "unknown"}.
                  </p>
                )}
                {data.coverage.data_freshness.warnings.map((w) => (
                  <p key={maskMoneyText(w)}>{maskMoneyText(w)}</p>
                ))}
              </div>
            </details>
          )}
          <div
            role="group"
            aria-label="Flow view"
            className="grid grid-cols-2 rounded-xl border border-slate-800 bg-slate-900 p-1"
          >
            {["breakdown", "diagram"].map((value) => (
              <button
                key={value}
                aria-pressed={mode === value}
                onClick={() => setMode(value as "breakdown" | "diagram")}
                className={`rounded-lg text-sm ${mode === value ? "bg-slate-700 font-medium text-slate-100" : "text-slate-400"}`}
              >
                {value === "breakdown" ? "Breakdown" : "Diagram"}
              </button>
            ))}
          </div>
          {mode === "breakdown" ? (
            <>
              <FlowPanel
                title={business ? "Expense breakdown" : "Spending breakdown"}
              >
                {rows!.spending.length ? (
                  <>
                    <ul className="mt-1 divide-y divide-slate-800">
                      {(all ? rows!.spending : rows!.spending.slice(0, 5)).map(
                        (row, i) => (
                          <BreakdownRow key={i} row={row} onOpen={open} />
                        ),
                      )}
                    </ul>
                    {rows!.spending.length > 5 && (
                      <button
                        onClick={() => setAll(!all)}
                        className="mt-1 min-h-11 text-xs font-medium text-emerald-300"
                      >
                        {all
                          ? "Show fewer categories"
                          : `Show all ${rows!.spending.length} categories →`}
                      </button>
                    )}
                    <p className="pb-1 pt-2 text-[11px] text-slate-400">
                      Percentages are of income. Settled amounts, net of
                      refunds.
                    </p>
                  </>
                ) : (
                  <p className="py-4 text-sm text-slate-400">
                    No spending in this period.
                  </p>
                )}
                {rows!.refunds.length > 0 && (
                  <details className="border-t border-slate-700">
                    <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-2 text-xs">
                      <span>
                        Net refund categories ({rows!.refunds.length})
                      </span>
                      <span className="shrink-0 text-emerald-300 tabular-nums">
                        {fmtUsd(
                          rows!.refunds.reduce((n, r) => n + r.amount, 0),
                        )}
                      </span>
                    </summary>
                    <ul className="divide-y divide-slate-800">
                      {rows!.refunds.map((row, i) => (
                        <BreakdownRow key={i} row={row} onOpen={open} />
                      ))}
                    </ul>
                  </details>
                )}
              </FlowPanel>
              {(rows!.movements.length > 0 || business) && (
                <FlowPanel
                  title={
                    business
                      ? "Transfers & owner movements"
                      : "Transfers & investing"
                  }
                >
                  <p className="mt-2 text-xs leading-5 text-slate-400">
                    Separate from {business ? "operating expenses" : "spending"}
                    .
                    {rows!.movements.some((r) => r.flows.includes("investment"))
                      ? " Investing is included in saved."
                      : ""}
                  </p>
                  <ul className="divide-y divide-slate-800">
                    {rows!.movements.map((row, i) => (
                      <BreakdownRow key={i} row={row} onOpen={open} compact />
                    ))}
                  </ul>
                  {business && (
                    <dl className="mt-2 space-y-2 border-t border-slate-700 pt-3 text-xs">
                      {[
                        ["Cashflow net", data.totals.saved],
                        [
                          "Owner contributions",
                          data.totals.owner_contributions,
                        ],
                        ["Retained incl. investing", data.totals.retained],
                      ].map(([label, amount]) => (
                        <div key={label} className="flex justify-between gap-3">
                          <dt>{label}</dt>
                          <dd className="tabular-nums">
                            {fmtUsd(Number(amount))}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </FlowPanel>
              )}
            </>
          ) : (
            <FlowPanel title="Funding, spending & cash">
              {data.links.length === 0 ? (
                <p className="py-4 text-sm text-slate-400">
                  No classified activity in this period.
                </p>
              ) : (
                <>
                  <p className="my-3 text-xs text-slate-400 lg:hidden">
                    Swipe for the full diagram. Breakdown fits your screen.
                  </p>
                  <div
                    className="max-w-full overflow-x-auto rounded-lg bg-slate-950/50"
                    tabIndex={0}
                    aria-label="Scrollable money flow chart"
                  >
                    <Sankey data={data} onSelect={setSelected} onOpen={open} />
                  </div>
                  <div
                    aria-live="polite"
                    className="mt-3 text-xs leading-5 text-slate-400"
                  >
                    {selected && !hidden ? (
                      <>
                        <span className="font-medium text-slate-200">
                          {selected.label}
                        </span>
                        <span className="block">
                          {fmtUsd(selected.amount)} ·{" "}
                          {percent(selected.pct_income)}
                        </span>
                      </>
                    ) : (
                      "Choose a flow for details. Choose a category to view its transactions."
                    )}
                  </div>
                </>
              )}
            </FlowPanel>
          )}
          <details className="flow-panel">
            <summary className="flex min-h-11 cursor-pointer items-center justify-between gap-3 text-xs text-slate-400">
              How these numbers work{" "}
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
            <div className="mt-2 space-y-3 text-xs leading-6 text-slate-400">
              <p>
                Saved = {fmtUsd(data.totals.income)} income −{" "}
                {fmtUsd(data.totals.spending)}{" "}
                {business ? "expenses" : "spending"} −{" "}
                {fmtUsd(data.totals.transfers_out)} transfers out. Unlinked card
                payments ({fmtUsd(data.totals.unlinked_card_payments)}) count as
                spending. Investing ({fmtUsd(data.totals.invested)}) is included
                in saved, not deducted again. Savings rate = saved ÷ income.
              </p>
              <p>
                Internal transfers are excluded. Refunds reduce category
                spending. Unclassified deposits (
                {fmtUsd(data.totals.unclassified_inflows)}) are excluded from
                income and the diagram.
              </p>
              <p>
                The diagram separates investing from cash retained. From savings
                / financing is a funding gap, not an identified withdrawal or
                loan.{" "}
                {business
                  ? "Operating profit excludes owner movements. Retained = saved − owner draws + owner contributions. Contributions are capital, not profit."
                  : ""}
              </p>
            </div>
          </details>
        </>
      )}
    </div>
  );
}
function BreakdownRow({
  row,
  onOpen,
  compact = false,
}: {
  row: FlowRow;
  onOpen: (row: FlowRow) => void;
  compact?: boolean;
}) {
  useBalanceVisibility();
  return (
    <li>
      <button
        aria-label={`View ${row.label} transactions`}
        data-flow-row={row.label}
        onClick={() => onOpen(row)}
        className="block w-full py-3 text-left"
      >
        <span className="flex items-center justify-between gap-3 text-sm">
          <span className="min-w-0 flex-1 leading-5">{row.label}</span>
          <span
            className={`shrink-0 font-medium tabular-nums ${row.amount < 0 ? "text-emerald-300" : ""}`}
          >
            {fmtUsd(row.amount)}
          </span>
          <Chevron />
        </span>
        {!compact && (
          <>
            <span className="mt-1 block text-[11px] text-slate-400">
              {percent(row.pct_income)}
            </span>
            <span className="mt-2 block h-1 overflow-hidden rounded-full bg-slate-700">
              <span
                className="block h-full rounded-full"
                style={{
                  background: color(row),
                  width: `${Math.min(100, Math.abs(row.pct_income ?? 0))}%`,
                }}
              />
            </span>
          </>
        )}
      </button>
    </li>
  );
}

function Sankey({
  data,
  onSelect,
  onOpen,
}: {
  data: MoneyFlow;
  onSelect: (row: FlowRow) => void;
  onOpen: (row: FlowRow) => void;
}) {
  const hidden = useBalanceVisibility();
  const left = data.nodes.filter((n) => n.side === "left"),
    right = data.nodes.filter((n) => n.side === "right");
  const center = data.nodes.find((n) => n.side === "middle")!;
  const total = center.throughput || 1;
  const height = Math.max(380, Math.max(left.length, right.length) * 64 + 80);
  const scale =
    (height - 90 - (Math.max(left.length, right.length) - 1) * 30) / total;
  const positions = new Map<string, { x: number; y: number; h: number }>();
  for (const [rows, x] of [
    [left, 205],
    [right, 755],
  ] as [FlowNode[], number][]) {
    let y = 30;
    for (const n of rows) {
      const h = n.amount * scale;
      positions.set(n.id, { x, y, h });
      y += h + 30;
    }
  }
  positions.set("income", { x: 480, y: 30, h: total * scale });
  let inY = 30,
    outY = 30;
  const short = (s: string) => (s.length > 27 ? s.slice(0, 25) + "…" : s);
  return (
    <svg
      viewBox={`0 0 1000 ${height}`}
      className="block w-full min-w-[850px]"
      role="group"
      aria-label="Income and other funding flowing through total funding to spending, transfers, investing and cash retained"
    >
      {data.links.map((l) => {
        const n = data.nodes.find(
          (n) => n.id === (l.source === "income" ? l.target : l.source),
        )!;
        const source = positions.get(l.source)!,
          target = positions.get(l.target)!;
        const h = l.amount * scale;
        const sy = l.source === "income" ? outY : source.y;
        const ty = l.target === "income" ? inY : target.y;
        if (l.source === "income") outY += h;
        else inY += h;
        const x1 = source.x + 14,
          x2 = target.x,
          mid = (x1 + x2) / 2;
        return (
          <path
            key={`${l.source}:${l.target}`}
            d={`M${x1},${sy} C${mid},${sy} ${mid},${ty} ${x2},${ty} L${x2},${ty + h} C${mid},${ty + h} ${mid},${sy + h} ${x1},${sy + h} Z`}
            fill={color(n)}
            fillOpacity={0.3}
            className="cursor-pointer hover:fill-opacity-70 focus:fill-opacity-70"
            tabIndex={0}
            role="button"
            aria-label={`${n.label}: ${fmtUsd(l.amount)}, ${percent(l.pct_income)}`}
            onMouseEnter={() => onSelect(n)}
            onFocus={() => onSelect(n)}
            onClick={() => onSelect(n)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onSelect(n);
              }
            }}
          >
            {!hidden && <title>
              {n.label}: {fmtUsd(l.amount)} · {percent(l.pct_income)}
            </title>}
          </path>
        );
      })}
      {data.nodes.map((n) => {
        const p = positions.get(n.id)!;
        const middle = n.side === "middle";
        const x =
          n.side === "left" ? 12 : n.side === "right" ? p.x + 24 : p.x - 8;
        const y = middle ? p.y + p.h + 28 : p.y + p.h / 2;
        return (
          <g
            key={n.id}
            tabIndex={0}
            role="button"
            aria-label={`${n.label}: ${fmtUsd(n.amount)}, ${percent(n.pct_income)}`}
            className="cursor-pointer outline-none"
            onMouseEnter={() => onSelect(n)}
            onFocus={() => onSelect(n)}
            onClick={() => onOpen(n)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onOpen(n);
              }
            }}
          >
            {!hidden && <title>
              {n.label}: {fmtUsd(n.amount)} · {percent(n.pct_income)}
            </title>}
            <rect
              x={p.x}
              y={p.y}
              width={14}
              height={Math.max(2, p.h)}
              rx={3}
              fill={color(n)}
            />
            <text
              x={x}
              y={y - 2}
              fill="#e2e8f0"
              fontSize={12}
              textAnchor={middle ? "middle" : "start"}
            >
              {short(n.label)}
            </text>
            <text
              x={x}
              y={y + 14}
              fill="#94a3b8"
              fontSize={11}
              textAnchor={middle ? "middle" : "start"}
            >
              {fmtUsd(n.amount)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
