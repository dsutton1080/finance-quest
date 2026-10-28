import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import Sheet from "../components/Sheet";
import { ErrorNote, Spinner } from "../components/Card";
import { EmptyState, ErrorState } from "../components/PageState";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useReport } from "../lib/useReport";
import {
  EventDraft,
  EventSummary,
  fmtUsd,
  getEvents,
  saveEvent,
} from "../lib/api";
import { dateRangeLabel, householdDay } from "../lib/dates";

const field =
  "mt-1 block w-full min-w-0 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2.5 text-base";
const EMOJI = ["✈️", "🏖️", "🏔️", "🚗", "💍", "🎄", "🎉", "🏠"];

export default function Events() {
  useBalanceVisibility();
  const navigate = useNavigate();
  const report = useReport("events", () => getEvents());
  const [creating, setCreating] = useState(false);
  const today = householdDay();
  const events = report.data?.events ?? [];
  const current = events.filter((e) => e.end_date >= today);
  const past = events.filter((e) => e.end_date < today);

  return (
    <div className="compact-page space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Events</h1>
        <button
          onClick={() => setCreating(true)}
          className="min-h-11 rounded-lg bg-emerald-700 px-4 text-sm font-medium"
        >
          New event
        </button>
      </div>
      {report.error ? (
        <ErrorState message={report.error} retry={report.retry} />
      ) : !report.data ? (
        <Spinner />
      ) : events.length === 0 ? (
        <EmptyState>
          Group a trip, wedding or move into one event to see what it really
          cost. Spending still counts toward your monthly budgets.
        </EmptyState>
      ) : (
        <>
          <EventList title="Upcoming & current" events={current} />
          <EventList title="Past" events={past} />
        </>
      )}
      {creating && (
        <EventForm
          title="New event"
          onClose={() => setCreating(false)}
          onSaved={(id) => navigate(`/events/${id}?add=1`)}
        />
      )}
    </div>
  );
}

function EventList({ title, events }: { title: string; events: EventSummary[] }) {
  if (!events.length) return null;
  return (
    <section>
      <h2 className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-400">
        {title}
      </h2>
      <ul className="space-y-2">
        {events.map((e) => (
          <li key={e.id}>
            <EventCard e={e} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function EventCard({ e }: { e: EventSummary }) {
  useBalanceVisibility();
  const pct = e.target_amount ? (e.net / e.target_amount) * 100 : null;
  return (
    <Link
      to={`/events/${e.id}`}
      className="block rounded-xl border border-slate-800 bg-slate-900 p-4 active:bg-slate-800"
    >
      <div className="flex items-center gap-3">
        <span
          aria-hidden="true"
          className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-slate-800 text-xl"
        >
          {e.emoji || e.name.charAt(0).toUpperCase()}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{e.name}</span>
          <span className="block text-xs text-slate-400">
            {dateRangeLabel(e.start_date, e.end_date)}
          </span>
        </span>
        <span className="shrink-0 text-right">
          <span className="block font-semibold tabular-nums">{fmtUsd(e.net)}</span>
          <span className="block text-xs text-slate-400">
            {e.count} transaction{e.count === 1 ? "" : "s"}
          </span>
        </span>
      </div>
      {pct !== null && (
        <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-800">
          <div
            className={`h-full ${pct > 100 ? "bg-red-500" : "bg-emerald-400"}`}
            style={{ width: `${Math.min(100, pct)}%` }}
          />
        </div>
      )}
    </Link>
  );
}

/** Create or edit an event; `extra` slots in actions such as Delete. */
export function EventForm({
  title,
  initial,
  id,
  onClose,
  onSaved,
  extra,
}: {
  title: string;
  initial?: EventDraft;
  id?: number;
  onClose: () => void;
  onSaved: (id: number) => void;
  extra?: React.ReactNode;
}) {
  const today = householdDay();
  // Copy only the editable fields: the API rejects summary fields like `net`.
  const [draft, setDraft] = useState<EventDraft>(() =>
    initial
      ? {
          name: initial.name,
          emoji: initial.emoji,
          start_date: initial.start_date,
          end_date: initial.end_date,
          target_amount: initial.target_amount,
        }
      : { name: "", emoji: "", start_date: today, end_date: today, target_amount: null },
  );
  const [target, setTarget] = useState(
    initial?.target_amount ? String(initial.target_amount) : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (patch: Partial<EventDraft>) => setDraft((d) => ({ ...d, ...patch }));
  const targetValue = target.trim() ? Number(target) : null;
  const valid =
    draft.name.trim() &&
    draft.start_date &&
    draft.end_date &&
    draft.start_date <= draft.end_date &&
    (targetValue === null || targetValue > 0);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (!valid) return;
    setBusy(true);
    setError("");
    try {
      const r = await saveEvent({ ...draft, target_amount: targetValue }, id);
      onSaved(r.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <Sheet title={title} onClose={() => !busy && onClose()}>
      {error && <ErrorNote message={error} />}
      <form onSubmit={submit} className="space-y-4">
        <label className="block text-sm">
          Name
          <input
            value={draft.name}
            maxLength={60}
            placeholder="Denver trip"
            onChange={(e) => set({ name: e.target.value })}
            className={field}
          />
        </label>
        <fieldset>
          <legend className="text-sm">Icon</legend>
          <div className="mt-1 grid grid-cols-4 gap-2">
            {EMOJI.map((em) => (
              <button
                type="button"
                key={em}
                aria-label={`Icon ${em}`}
                aria-pressed={draft.emoji === em}
                onClick={() => set({ emoji: draft.emoji === em ? "" : em })}
                className={`grid h-11 w-full place-items-center rounded-full text-xl ${draft.emoji === em ? "bg-emerald-700 ring-2 ring-emerald-300" : "bg-slate-800"}`}
              >
                {em}
              </button>
            ))}
          </div>
        </fieldset>
        <div className="grid grid-cols-2 gap-3">
          <label className="block min-w-0 text-sm">
            Starts
            <input
              type="date"
              value={draft.start_date}
              onChange={(e) =>
                set({
                  start_date: e.target.value,
                  end_date:
                    draft.end_date < e.target.value ? e.target.value : draft.end_date,
                })
              }
              className={field}
            />
          </label>
          <label className="block min-w-0 text-sm">
            Ends
            <input
              type="date"
              value={draft.end_date}
              min={draft.start_date}
              onChange={(e) => set({ end_date: e.target.value })}
              className={field}
            />
          </label>
        </div>
        <label className="block text-sm">
          Target (optional)
          <input
            type="number"
            inputMode="decimal"
            min="0.01"
            step="0.01"
            placeholder="2000"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            className={field}
          />
        </label>
        <button
          disabled={busy || !valid}
          className="min-h-12 w-full rounded-lg bg-emerald-700 text-sm font-medium disabled:opacity-50"
        >
          {busy ? "Saving…" : id ? "Save changes" : "Create event"}
        </button>
      </form>
      {extra}
    </Sheet>
  );
}
