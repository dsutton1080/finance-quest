import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { usePageError } from "./PageState";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { BUSINESS, fmtUsd, getGoals, getRecap, Goal, liveGuard, RecapReport } from "../lib/api";
import { usePeople } from "../lib/people";
import { Card, Spinner } from "./Card";
import { GoalProgress } from "./GoalProgress";
import { EmptyState } from "./PageState";
export function DashboardHighlights() {
  useBalanceVisibility();
  const reportError = usePageError();
  const {view}=usePeople();const [data,setData]=useState<{goals:Goal[];recap:RecapReport}|null>(null);
  useEffect(()=>{const g=liveGuard();Promise.all([getGoals(view),getRecap(undefined,view)]).then(g.ok(([a,r])=>setData({goals:a.goals,recap:r}))).catch(g.ok(reportError));return g.stop;},[view]);
  if(!data)return <Spinner/>;
  return <div className="grid gap-4 lg:grid-cols-2"><Card title="Goals" action={<Link className="inline-flex min-h-11 items-center text-sm text-emerald-300" to="/goals">Manage →</Link>}>{!data.goals.length ? <EmptyState>Add a goal to track your next milestone.</EmptyState> : <div className="space-y-4">{data.goals.slice(0,2).map(g=><div key={g.id}><h3 className="mb-2 text-sm font-medium">{g.name}</h3><GoalProgress goal={g}/></div>)}</div>}</Card><Card title={`Recap · ${data.recap.month}`} action={<Link className="inline-flex min-h-11 items-center text-sm text-emerald-300" to="/recap">Explore →</Link>}><dl className="space-y-2 text-sm">{[["Income",data.recap.totals.income],[view===BUSINESS ? "Expenses" : "Spending",data.recap.totals.spending],[view===BUSINESS ? "Cashflow net" : "Saved incl. investing",data.recap.totals.saved]].map(([k,v])=><div key={k} className="flex flex-wrap justify-between gap-2"><dt className="text-slate-300">{k}</dt><dd className="font-medium">{fmtUsd(Number(v))}</dd></div>)}</dl><p className="mt-3 text-xs text-slate-400">Last complete month · {data.recap.totals.savings_rate===null ? "No income denominator" : `${data.recap.totals.savings_rate}% savings rate`}. Saved subtracts transfers out.</p>{data.recap.coverage.partial && <p className="mt-2 text-xs text-amber-200">Partial bank coverage.</p>}</Card></div>;
}
