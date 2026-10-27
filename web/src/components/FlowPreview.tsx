import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BUSINESS, fmtUsd, getMoneyFlow, liveGuard, MoneyFlow, PersonScope } from "../lib/api";
import { usePeople } from "../lib/people";
import { Card, ErrorNote, Spinner } from "./Card";

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export function flowPeriod(period: string, now = new Date()) {
  const y = now.getFullYear(), m = now.getMonth();
  if (period === "last") return { start: iso(new Date(y, m - 1, 1)), end: iso(new Date(y, m, 0)) };
  if (period === "three") return { start: iso(new Date(y, m - 2, 1)), end: iso(now) };
  if (period === "year") return { start: iso(new Date(y, 0, 1)), end: iso(now) };
  if (period === "twelve") return { start: iso(new Date(y, m - 11, 1)), end: iso(now) };
  return { start: iso(new Date(y, m, 1)), end: iso(now) };
}
const defaultPeriod = () => new Date().getDate() < 7 ? "last" : "month";
function useFlow(start: string, end: string, view: PersonScope) {
  const [result, setResult] = useState<{ key: string; data?: MoneyFlow; error?: string }>();
  const key = `${view}:${start}:${end}`;
  useEffect(() => {
    const g = liveGuard();
    if (start && end && start <= end) getMoneyFlow(start, end, view)
      .then(g.ok((data) => setResult({ key, data })))
      .catch(g.ok((e: Error) => setResult({ key, error: e.message })));
    return g.stop;
  }, [start, end, view, key]);
  return result?.key === key ? result : undefined;
}


export default function FlowPreview() {
  useBalanceVisibility();
  const { view } = usePeople();
  const range = flowPeriod(defaultPeriod());
  const result = useFlow(range.start, range.end, view);
  const t = result?.data?.totals;
  return <Card title="Money flow" action={<Link to="/flow" className="shrink-0 text-sm text-emerald-300">Explore →</Link>}>
    <p className="mb-3 text-xs text-slate-500">{range.start} – {range.end}</p>
    {result?.error ? <ErrorNote message={result.error}/> : !t ? <Spinner /> : <>
      <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        {[["Income", t.income], [view === BUSINESS ? "Expenses" : "Spending", t.spending], [view === BUSINESS ? "Cashflow net" : "Saved incl. investing", t.saved], ...(view === BUSINESS ? [["Operating profit", t.net_profit]] : [["Invested", t.invested]])].map(([label, value]) =>
          <div key={label}><p className="text-xs text-slate-400">{label}</p><p className="break-words font-semibold tabular-nums">{fmtUsd(Number(value))}</p></div>)}
      </div>
      <p className="mt-3 text-xs text-slate-400">{view === BUSINESS ? "Cashflow net" : "Saved"} = income − {view === BUSINESS ? "expenses" : "spending"} − {fmtUsd(t.transfers_out)} transfers out. Unlinked card payments are included in {view === BUSINESS ? "expenses" : "spending"}; investing is included in saved.</p>
      {result?.data?.coverage.partial && <p className="mt-2 text-xs text-amber-300">Partial synced coverage</p>}
    </>}
  </Card>;
}
