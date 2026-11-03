import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { BUSINESS, getAllTransactions, type PersonScope, type RecapReport, type Transaction } from "../lib/api";
import { displayName, maskMoneyText } from "../lib/display";
import { heatBuckets } from "../lib/heatBuckets";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import Sheet from "./Sheet";
import { Spinner } from "./Card";

const weekdayNames = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const weekdayLongNames = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const spendingFlows = "spending,card_payment_unlinked";

function localToday() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

function fullMoney(value: number) {
  const prefix = value < 0 ? "−" : "";
  return `${prefix}${Math.abs(value).toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 2 })}`;
}

function compactMoney(value: number) {
  const prefix = value < 0 ? "−" : "";
  const absolute = Math.abs(value);
  if (absolute >= 1000) {
    const rounded = (absolute / 1000).toFixed(absolute < 10000 ? 1 : 0).replace(/\.0$/, "");
    return `${prefix}$${rounded}k`;
  }
  if (absolute > 0 && absolute < 1) return `${prefix}<$1`;
  return `${prefix}$${Math.round(absolute)}`;
}

function dateTitle(date: string) {
  return new Date(`${date}T12:00:00`).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

function dateAria(date: string) {
  return new Date(`${date}T12:00:00`).toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
  });
}

function transactionsLink(day: string, view: PersonScope) {
  const params = new URLSearchParams({ start: day, end: day, flows: spendingFlows });
  if (view === BUSINESS) params.set("books", "business");
  else if (view !== null) params.set("person", String(view));
  return `/transactions?${params}`;
}

type Day = RecapReport["daily"][number];

function DaySheet({ day, view, business, onClose }: { day: Day; view: PersonScope; business: boolean; onClose: () => void }) {
  useBalanceVisibility();
  const [transactions, setTransactions] = useState<Transaction[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setTransactions(null);
    setError("");
    getAllTransactions({ start: day.date, end: day.date, flows: spendingFlows, person: view })
      .then((result) => {
        if (active) setTransactions(result.transactions);
      })
      .catch((reason: Error) => {
        if (active) setError(reason.message || "Could not load transactions.");
      });
    return () => { active = false; };
  }, [day.date, view]);

  return (
    <Sheet title={dateTitle(day.date)} onClose={onClose}>
      <p className="mb-3 text-sm text-slate-300">
        {maskMoneyText(`${fullMoney(day.spent)} ${business ? "expenses" : "spent"}`)}
        <span className="text-slate-500"> · {day.count} {day.count === 1 ? "transaction" : "transactions"}</span>
      </p>
      {error ? (
        <p role="alert" className="rounded-lg bg-red-950/40 p-3 text-sm text-red-200">{error}</p>
      ) : !transactions ? (
        <div aria-busy="true" className="py-5"><Spinner /></div>
      ) : (
        <ul aria-label="Day transactions" className="divide-y divide-slate-800">
          {transactions.map((transaction) => (
            <li key={transaction.transaction_id} className="flex min-h-11 items-center justify-between gap-3 py-2 text-sm">
              <span className="min-w-0">
                <span className="block truncate font-medium">{displayName(transaction.display_name || transaction.merchant_name || transaction.name)}</span>
                <span className="block truncate text-xs text-slate-400">{transaction.category_label}</span>
              </span>
              <span className="shrink-0 tabular-nums">{maskMoneyText(fullMoney(transaction.amount))}</span>
            </li>
          ))}
          {!transactions.length && <li className="py-3 text-sm text-slate-400">No settled spending transactions.</li>}
        </ul>
      )}
      <Link className="mt-4 flex min-h-11 items-center text-sm font-medium text-emerald-300" to={transactionsLink(day.date, view)}>
        Open in Transactions
      </Link>
    </Sheet>
  );
}

export default function SpendingCalendar({
  daily,
  weekdays,
  month,
  view,
  business,
}: Pick<RecapReport, "daily" | "weekdays" | "month"> & { view: PersonScope; business: boolean }) {
  useBalanceVisibility();
  const [selected, setSelected] = useState<Day | null>(null);
  const bucket = useMemo(() => heatBuckets(daily.map((day) => day.spent)), [daily]);
  const highestAverage = Math.max(...weekdays.map((day) => day.avg), 0);
  const highestWeekday = highestAverage > 0
    ? weekdays.reduce((best, day) => day.avg > best.avg ? day : best, weekdays[0])
    : null;
  const firstWeekday = new Date(`${month}-01T12:00:00`).getDay();
  const today = localToday();

  return (
    <section className="flow-panel" aria-label="Spending calendar">
      <div className="mb-3 flex items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold">Daily {business ? "expenses" : "spending"}</h2>
        <span className="text-xs text-slate-400">
          {new Date(`${month}-01T12:00:00`).toLocaleDateString("en-US", { month: "long", year: "numeric" })}
        </span>
      </div>
      <div className="grid grid-cols-7 gap-1" aria-label="Weekday average spending">
        {weekdays.map((day) => {
          const percentage = highestAverage ? Math.max(8, (day.avg / highestAverage) * 100) : 0;
          const isHighest = highestWeekday?.weekday === day.weekday;
          return (
            <div key={day.weekday} className="min-w-0 text-center">
              <span className="block text-[11px] text-slate-400">{weekdayNames[day.weekday]}</span>
              <span className="mt-1 flex h-7 items-end rounded-sm bg-slate-950 px-1">
                <i
                  aria-hidden="true"
                  className={`block w-full rounded-sm ${isHighest ? "bg-orange-400" : "bg-slate-600"}`}
                  style={{ height: `${percentage}%` }}
                />
              </span>
              <span className="mt-0.5 block truncate text-[11px] tabular-nums text-slate-300">{maskMoneyText(compactMoney(day.avg))}</span>
            </div>
          );
        })}
      </div>
      {highestWeekday && (
        <p className="mt-2 text-xs text-orange-200">
          {weekdayLongNames[highestWeekday.weekday]}s cost the most · avg {maskMoneyText(compactMoney(highestWeekday.avg))}
        </p>
      )}
      <div role="group" aria-label="Daily spending calendar" className="mt-3 grid grid-cols-7 gap-1">
        {Array.from({ length: firstWeekday }, (_, index) => <div key={`blank-${index}`} aria-hidden="true" />)}
        {daily.map((day) => {
          const future = day.date > today;
          const level = bucket(day.spent);
          const color = day.spent < 0
            ? "border border-dashed border-slate-500 bg-slate-800 text-slate-100"
            : level === 5 ? "bg-orange-400 text-slate-950"
              : level === 4 ? "bg-orange-600 text-white"
                : level === 3 ? "bg-orange-800 text-orange-50"
                  : level === 2 ? "bg-orange-900 text-orange-100"
                    : level === 1 ? "bg-orange-950 text-orange-200"
                      : "bg-slate-950 text-slate-600";
          if (future) return <div key={day.date} aria-hidden="true" className="min-h-11 rounded-md bg-slate-950/40" />;
          return (
            <button
              key={day.date}
              type="button"
              data-spending-date={day.date}
              data-spent={day.spent}
              aria-label={maskMoneyText(`${dateAria(day.date)}: ${fullMoney(day.spent)} spent, ${day.count} ${day.count === 1 ? "transaction" : "transactions"}`)}
              onClick={() => setSelected(day)}
              className={`relative flex min-h-11 min-w-0 flex-col justify-between rounded-md p-1 text-left text-[11px] font-medium transition hover:ring-1 hover:ring-orange-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-300 ${color}`}
            >
              <span>{Number(day.date.slice(-2))}</span>
              {day.spent !== 0 && <span className="self-end tabular-nums">{maskMoneyText(compactMoney(day.spent))}</span>}
            </button>
          );
        })}
      </div>
      {selected && <DaySheet day={selected} view={view} business={business} onClose={() => setSelected(null)} />}
    </section>
  );
}
