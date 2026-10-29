import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import Sheet from "../components/Sheet";
import { ErrorState } from "../components/PageState";
import { useReport } from "../lib/useReport";
import { chargeGroup } from "../lib/pages";
import { useEffect, useRef, useState } from "react";
import {
  BUSINESS,
  confirmStream,
  cancelStream,
  fmtUsd,
  getRecurring,
  ignoreStream,
  RecurringStream,
} from "../lib/api";
import { Spinner } from "../components/Card";
import { Owner, usePeople } from "../lib/people";

const frequencyLabel: Record<string, string> = {
  WEEKLY: "Weekly",
  BIWEEKLY: "Every 2 weeks",
  SEMI_MONTHLY: "Twice a month",
  MONTHLY: "Monthly",
  QUARTERLY: "Quarterly",
  SEMI_ANNUALLY: "Every 6 months",
  ANNUALLY: "Yearly",
  UNKNOWN: "Frequency unknown",
};
const shortDate = (value: string) =>
  new Date(`${value}T12:00:00`).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
  });

const active = (s: RecurringStream) =>
  s.is_active && s.status !== "possibly_cancelled";

export default function Recurring() {
  useBalanceVisibility();
  const { view } = usePeople();
  return <RecurringScope key={String(view)} />;
}
function RecurringScope() {
  useBalanceVisibility();
  const { view } = usePeople();
  const { data, error, retry } = useReport(String(view), () =>
    getRecurring(true, view),
  );
  const [sort, setSort] = useState("due");
  const [selected, setSelected] = useState<RecurringStream | null>(null);
  if (error) return <ErrorState message={error} retry={retry} />;
  if (!data) return <Spinner />;
  const { streams, summary } = data;
  const today = new Date().toLocaleDateString("en-CA");
  const bills = streams.filter((s) => s.user_status !== "ignored");
  const order = (a: RecurringStream, b: RecurringStream) =>
    sort === "cost"
      ? (b.monthly_equivalent ?? 0) - (a.monthly_equivalent ?? 0) ||
        a.merchant_name.localeCompare(b.merchant_name)
      : (a.next_due_date ?? "9999").localeCompare(b.next_due_date ?? "9999") ||
        a.merchant_name.localeCompare(b.merchant_name);
  const rows = (items: RecurringStream[]) => (
    <ul className="divide-y divide-slate-800">
      {[...items].sort(order).map((s) => (
        <li key={s.stream_id}>
          <button
            data-stream-row={s.stream_id}
            aria-label={`Details for ${displayName(s.display_name || s.merchant_name)}`}
            onClick={() => setSelected(s)}
            className="flex min-h-11 w-full items-center gap-2 py-2 text-left"
          >
            <span className="min-w-0 flex-1">
              <span
                className="block truncate text-sm font-medium"
                title={displayName(s.display_name || s.merchant_name)}
              >
                {displayName(s.display_name || s.merchant_name)}
              </span>
              <span className="block text-[11px] text-slate-400">
                {s.next_due_date
                  ? `~${shortDate(s.next_due_date)}`
                  : (frequencyLabel[s.frequency] ?? s.frequency)}
                {(view === null || view === BUSINESS) && (
                  <Owner id={s.person_id} className="ml-2" />
                )}
              </span>
            </span>
            <span className="shrink-0 text-right">
              <span className="block text-sm font-semibold tabular-nums">
                {fmtUsd(s.last_amount ?? s.average_amount)}
              </span>
              <span className="block text-[11px] text-slate-400">
                {frequencyLabel[s.frequency] ?? s.frequency}
              </span>
            </span>
            <span aria-hidden="true" className="text-slate-400">
              ›
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
  const activeBills = bills.filter(active);
  return (
    <div className="compact-page space-y-3">
      <section className="flow-panel">
        <h1 className="text-sm font-semibold">Recurring charges</h1>
        <div className="mt-2 flex items-end justify-between gap-2">
          <div>
            <p className="text-xs text-slate-400">
              Estimated monthly equivalent
            </p>
            <p className="text-3xl font-semibold text-emerald-300">
              {fmtUsd(summary.monthly_equivalent)}
              <span className="text-xs text-slate-400"> /mo</span>
            </p>
            <p className="text-xs text-slate-400">{fmtUsd(summary.monthly_equivalent * 12)} /yr</p>
          </div>
          <p className="text-xs text-slate-400">
            {summary.active_count} active
          </p>
        </div>
        <details>
          <summary className="flex min-h-11 cursor-pointer items-center text-xs text-slate-400">
            About these estimates ⌄
          </summary>
          <p className="pb-2 text-xs text-slate-400">
            Latest charge × frequency. Excludes ignored, inactive, overdue and
            owner movements. {summary.unestimated_count} active charges have no
            estimate (unknown frequency or amount).
          </p>
        </details>
      </section>
      <label className="flex min-h-11 items-center justify-between gap-2 text-xs text-slate-400">
        Upcoming charges
        <select
          aria-label="Sort recurring"
          value={sort}
          onChange={(e) => setSort(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-900 px-2 text-base sm:text-sm"
        >
          <option value="due">Next due</option>
          <option value="cost">Monthly cost</option>
        </select>
      </label>
      {!activeBills.length && (
        <p className="text-sm text-slate-400">No active recurring charges.</p>
      )}
      {[
        "Next 7 days",
        "Later this month",
        "Later",
        "Past projected date",
        "Date unknown",
      ].map((title) => {
        const items = activeBills.filter(
          (s) => chargeGroup(s.next_due_date, today) === title,
        );
        return items.length ? (
          <section key={title} className="flow-panel">
            <h2 className="mb-1 text-xs font-semibold text-slate-400">
              {title} · {items.length}
            </h2>
            {rows(items)}
          </section>
        ) : null;
      })}
      {[
        {
          title: "Inactive or overdue",
          items: bills.filter((s) => !active(s)),
        },
        {
          title: "Ignored",
          items: streams.filter((s) => s.user_status === "ignored"),
        },
      ]
        .filter((g) => g.items.length > 0)
        .map((g) => (
          <details key={g.title} className="flow-panel">
            <summary className="flex min-h-11 cursor-pointer items-center justify-between text-sm">
              <span>
                {g.title} ({g.items.length})
              </span>
              <span aria-hidden="true">⌄</span>
            </summary>
            {g.items.length ? (
              rows(g.items)
            ) : (
              <p className="pb-2 text-xs text-slate-400">None.</p>
            )}
          </details>
        ))}
      {!streams.length && (
        <p className="text-xs text-slate-400">
          Recurring charges appear after a few syncs of history.
        </p>
      )}
      {selected && (
        <Sheet
          title={displayName(selected.display_name || selected.merchant_name)}
          onClose={() => setSelected(null)}
        >
          <StreamDetail
            s={selected}
            showOwner={view === null || view === BUSINESS}
            business={view === BUSINESS}
            onChange={() => {
              setSelected(null);
              retry();
            }}
          />
        </Sheet>
      )}
    </div>
  );
}

function StreamDetail({
  s,
  onChange,
  showOwner,
  business,
}: {
  s: RecurringStream;
  onChange: () => void;
  showOwner: boolean;
  business: boolean;
}) {
  useBalanceVisibility();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showCancel, setShowCancel] = useState(false);
  const [cancelDate, setCancelDate] = useState(
    () => new Date().toLocaleDateString("en-CA"),
  );
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  async function act(ignore: boolean) {
    setBusy(true);
    setError("");
    try {
      await (ignore ? ignoreStream(s.stream_id) : confirmStream(s.stream_id));
      if (live.current) onChange();
    } catch (e) {
      if (live.current) setError((e as Error).message);
    } finally {
      if (live.current) setBusy(false);
    }
  }
  async function actCancel() {
    setBusy(true); setError("");
    try { await cancelStream(s.stream_id, cancelDate); if (live.current) onChange(); }
    catch (e) { if (live.current) setError((e as Error).message); }
    finally { if (live.current) setBusy(false); }
  }
  const button =
    "min-h-11 rounded-lg bg-slate-800 px-3 text-xs font-medium hover:bg-slate-700 disabled:opacity-50";
  return (
    <div className="space-y-3">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <p
            className="truncate font-medium"
            title={displayName(s.merchant_name)}
          >
            {displayName(s.display_name || s.merchant_name)}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            {s.next_due_date
              ? `Next ~${shortDate(s.next_due_date)}`
              : "Next date unknown"}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <p className="font-semibold tabular-nums">
            {fmtUsd(s.last_amount ?? s.average_amount)}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            {frequencyLabel[s.frequency] ?? s.frequency}
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {showOwner && <Owner id={s.person_id} />}
        <span className="rounded-full bg-slate-800 px-2 py-1 text-slate-400">
          {business ? "Business" : "Personal"}
          {business && !s.is_business ? " · personal account" : ""}
        </span>
        <span className="rounded-full bg-slate-800 px-2 py-1 text-slate-400">
          {s.source === "plaid" ? "Plaid" : "Local detection"}
        </span>
        {s.status === "possibly_cancelled" && (
          <span className="rounded-full bg-amber-500/10 px-2 py-1 text-amber-300">
            Possibly cancelled
          </span>
        )}
        {!s.is_active && (
          <span className="rounded-full bg-amber-500/10 px-2 py-1 text-amber-300">
            Inactive
          </span>
        )}
        {s.user_status === "confirmed" && (
          <span className="text-emerald-300">Confirmed</span>
        )}
        {s.charged_after_cancel && <span className="rounded-full bg-red-500/10 px-2 py-1 text-red-300">Charged again after you cancelled</span>}
        {s.flow?.startsWith("owner_") && (
          <span className="text-slate-400">{s.flow.replaceAll("_", " ")}</span>
        )}
      </div>
      {s.price_increased === 1 && (
        <div className="rounded-lg bg-amber-500/10 px-3 py-2 text-xs text-amber-200">
          <p className="font-medium">Price up {s.price_increase_pct}%</p>
          <p className="mt-1">
            {fmtUsd(s.previous_amount)} → {fmtUsd(s.last_amount)} per charge
          </p>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-slate-500">
          Last {s.last_date ? shortDate(s.last_date) : "unknown"}
        </p>
        <div className="flex gap-2">
          {s.user_status === "detected" && (
            <button
              disabled={busy}
              onClick={() => void act(false)}
              className={`${button} text-emerald-300`}
            >
              Confirm
            </button>
          )}
          <button
            disabled={busy}
            onClick={() => void act(s.user_status !== "ignored")}
            className={`${button} text-slate-300`}
          >
            {s.user_status === "ignored" ? "Restore" : "Ignore"}
          </button>
          {s.user_status === "cancelled" ? (
            <button disabled={busy} onClick={() => void act(false)} className={`${button} text-emerald-300`}>Mark active</button>
          ) : <button disabled={busy} onClick={() => setShowCancel(true)} className={`${button} text-amber-300`}>Cancelled</button>}
        </div>
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-300">
          {error}
        </p>
      )}
      {showCancel && (
        <Sheet title="Cancel subscription" onClose={() => !busy && setShowCancel(false)}>
          <div className="space-y-4">
            <label className="block text-sm text-slate-300">
              Cancellation date
              <input
                type="date"
                value={cancelDate}
                onChange={(e) => setCancelDate(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-800 px-3 text-base"
              />
            </label>
            <div className="flex gap-2">
              <button disabled={busy} onClick={() => setShowCancel(false)} className={`${button} flex-1`}>Cancel</button>
              <button disabled={busy} onClick={() => void actCancel()} className="min-h-11 flex-1 rounded-lg bg-amber-700 px-3 text-sm font-medium disabled:opacity-50">Confirm cancellation</button>
            </div>
          </div>
        </Sheet>
      )}
    </div>
  );
}
