import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { fmtUsd, NetWorthPoint } from "../lib/api";
export default function NetWorthSpark({series}: {series: NetWorthPoint[]}) {
  useBalanceVisibility();
  const vals=series.map(p=>p.net),lo=Math.min(...vals),hi=Math.max(...vals),range=hi-lo || 1;
  const path=series.map((p,i)=>`${i ? "L" : "M"}${8+i*284/Math.max(1,series.length-1)},${128-(p.net-lo)/range*112}`).join(" ");
  return <div><svg viewBox="0 0 300 144" className="block w-full" role="img" aria-label={`Net worth for consistent accounts: ${fmtUsd(vals[0])} to ${fmtUsd(vals[vals.length-1])}`}><path d={path} fill="none" stroke="#6ee7b7" strokeWidth="2" vectorEffect="non-scaling-stroke"/></svg><p className="text-xs text-slate-400">{series[0]?.date} – {series[series.length-1]?.date} · Change {fmtUsd(vals[vals.length-1]-vals[0])}</p></div>;
}
