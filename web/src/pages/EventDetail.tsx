import { undoChange } from "../lib/api";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import Sheet from "../components/Sheet";
import TransactionDetail from "../components/TransactionDetail";
import TransactionRow, { Amount } from "../components/TransactionRow";
import { Card, ErrorNote, Spinner } from "../components/Card";
import { EmptyState, ErrorState } from "../components/PageState";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useReport } from "../lib/useReport";
import { usePeople } from "../lib/people";
import { displayName } from "../lib/display";
import { eventTransactionRequest } from "../lib/events";
import {
  BUSINESS,
  deleteEvent,
  EventDetail as EventData,
  EventSummary,
  fmtUsd,
  getCategories,
  getEvent,
  getEvents,
  getAllTransactions,
  tagEventTransactions,
  setEventSettlementPeople,
  Transaction,
} from "../lib/api";
import { addDays, dateRangeLabel, dayLabel } from "../lib/dates";
import { EventForm } from "./Events";

export default function EventDetail() {
  useBalanceVisibility();
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [revision, setRevision] = useState(0);
  const reload = () => setRevision((n) => n + 1);
  const event = useReport(`event:${id}:${revision}`, () => getEvent(id));
  const txns = useReport(`event-txns:${id}:${revision}`, () =>
    getAllTransactions({ event_id: id }),
  );
  const categories = useReport("categories", () => getCategories(null));
  const [detail, setDetail] = useState<Transaction | null>(null);
  const [ruleBatch, setRuleBatch] = useState("");
  const [ruleError, setRuleError] = useState("");
  const [editing, setEditing] = useState(false);
  const adding = params.get("add") === "1";
  const setAdding = (on: boolean) =>
    setParams(on ? { add: "1" } : {}, { replace: true });

  if (event.error)
    return (
      <div className="compact-page space-y-3">
        <BackLink />
        <ErrorState message={event.error} retry={event.retry} />
      </div>
    );
  if (!event.data) return <Spinner />;
  const e = event.data;

  return (
    <div className="compact-page space-y-3">
      <BackLink />
      {ruleBatch && <p role="status" className="text-sm">Rule saved. <button className="min-h-11 text-emerald-300" onClick={() => void undoChange(ruleBatch).then(() => { setRuleBatch(""); reload(); }).catch(e => setRuleError(String(e)))}>Undo</button></p>}
      {ruleError && <p role="alert" className="text-red-300">{ruleError}</p>}
      <header className="flex items-start gap-3">
        <span
          aria-hidden="true"
          className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-slate-800 text-2xl"
        >
          {e.emoji || e.name.charAt(0).toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <h1 className="break-words text-xl font-semibold">{e.name}</h1>
          <p className="text-sm text-slate-400">
            {dateRangeLabel(e.start_date, e.end_date)}
          </p>
        </div>
        <button
          onClick={() => setEditing(true)}
          className="min-h-11 shrink-0 rounded-lg px-3 text-sm text-emerald-300"
        >
          Edit
        </button>
      </header>

      <Card>
        <Totals e={e} />
        <button
          onClick={() => setAdding(true)}
          className="mt-4 min-h-12 w-full rounded-lg bg-emerald-700 text-sm font-medium"
        >
          Add transactions
        </button>
      </Card>

      {e.by_category.length > 0 && <Breakdown e={e} />}
      <Settlement e={e} onChanged={reload} />

      <Card title="Transactions">
        {txns.error ? (
          <ErrorState message={txns.error} retry={txns.retry} />
        ) : !txns.data ? (
          <Spinner />
        ) : txns.data.transactions.length === 0 ? (
          <EmptyState>
            Nothing tagged yet. Tap Add transactions to pick from{" "}
            {dateRangeLabel(e.start_date, e.end_date)}.
          </EmptyState>
        ) : (
          <div className="divide-y divide-slate-800">
            {txns.data.transactions.map((t) => (
              <TransactionRow
                key={t.transaction_id}
                t={t}
                together
                showDate
                compactCategory
                categories={categories.data?.categories}
                onClick={() => setDetail(t)}
                onRecategorized={reload}
              />
            ))}
          </div>
        )}
      </Card>

      {detail && (
        <TransactionDetail
          txn={detail}
          categories={categories.data?.categories ?? []}
          onClose={() => setDetail(null)}
          onRuleSaved={batch => { setRuleBatch(batch); setDetail(null); reload(); }}
          onSaved={() => {
            setDetail(null);
            reload();
          }}
        />
      )}
      {adding && (
        <AddTransactions
          event={e}
          onClose={() => setAdding(false)}
          onSaved={() => {
            setAdding(false);
            reload();
          }}
        />
      )}
      {editing && (
        <EventForm
          title="Edit event"
          id={e.id}
          initial={e}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false);
            reload();
          }}
          extra={
            <DeleteEvent
              e={e}
              onDeleted={() => navigate("/events", { replace: true })}
            />
          }
        />
      )}
    </div>
  );
}

function Settlement({ e, onChanged }: { e: EventData; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const people = e.settlement?.people ?? [];
  const names = new Map(people.map((p) => [p.id, p.name]));
  const copy = async () => {
    const lines = [e.name, dateRangeLabel(e.start_date, e.end_date), `Total: ${fmtUsd(e.settlement.total)}`,
      ...people.map((p) => `${p.name}: paid ${fmtUsd(p.paid)}${p.included ? `, share ${fmtUsd(p.share)}` : " (not splitting)"}`),
      ...e.settlement.transfers.map((t) => `${names.get(t.from_person_id)} owes ${names.get(t.to_person_id)} ${fmtUsd(t.amount)}`)];
    const text = lines.join("\n");
    try { await navigator.clipboard.writeText(text); } catch { const el = document.createElement("textarea"); el.value = text; document.body.append(el); el.select(); document.execCommand("copy"); el.remove(); }
  };
  if (!people.length) return null;
  return <Card title="Settle up">
    <p className="mb-3 text-xs text-slate-400">Split personal event costs equally. Business-book charges are excluded.</p>
    <div className="space-y-2">
      {people.map((p) => <label key={p.id} className="flex min-h-11 cursor-pointer items-center justify-between gap-2 text-sm">
        <span className="flex min-h-11 items-center"><input className="mr-2 size-5" type="checkbox" checked={p.included} disabled={busy} onChange={async () => { setBusy(true); try { await setEventSettlementPeople(e.id, people.filter((x) => x.included).map((x) => x.id).filter((id) => p.included ? id !== p.id : true).concat(p.included ? [] : [p.id])); onChanged(); } finally { setBusy(false); } }} />{p.name}</span>
        <span className="text-slate-400">paid {fmtUsd(p.paid)} · share {p.included ? fmtUsd(p.share) : "—"}</span>
      </label>)}
    </div>
    {e.settlement.business_paid !== 0 && <p className="mt-3 text-xs text-slate-400">Business books: {fmtUsd(e.settlement.business_paid)} (not split)</p>}
    <div className="mt-3 space-y-1 text-sm">{e.settlement.transfers.length ? e.settlement.transfers.map((t, i) => <p key={i}>{names.get(t.from_person_id)} owes <strong>{names.get(t.to_person_id)} {fmtUsd(t.amount)}</strong></p>) : <p className="text-slate-400">Evenly settled.</p>}</div>
    <button onClick={() => void copy()} className="mt-3 min-h-11 rounded-lg bg-slate-800 px-3 text-sm">Copy summary</button>
  </Card>;
}

function BackLink() {
  return (
    <Link
      to="/events"
      className="-ml-2 inline-flex min-h-11 items-center px-2 text-sm text-slate-400"
    >
      ← Events
    </Link>
  );
}

function Totals({ e }: { e: EventData }) {
  useBalanceVisibility();
  const pct = e.target_amount ? (e.net / e.target_amount) * 100 : null;
  return (
    <div>
      <p className="text-sm text-slate-400">Total cost</p>
      <p className="text-3xl font-semibold tabular-nums">{fmtUsd(e.net)}</p>
      <p className="mt-1 text-sm text-slate-400">
        {e.reimbursed > 0 &&
          `${fmtUsd(e.spent)} spent − ${fmtUsd(e.reimbursed)} paid back`}
        {e.reimbursed > 0 && e.pending > 0 && " · "}
        {e.pending > 0 && `${fmtUsd(e.pending)} pending`}
      </p>
      {pct !== null && e.target_amount && (
        <div className="mt-3">
          <div className="mb-1 flex justify-between text-xs text-slate-400">
            <span>Target {fmtUsd(e.target_amount)}</span>
            <span className={pct > 100 ? "text-red-300" : ""}>
              {pct > 100
                ? `${fmtUsd(e.net - e.target_amount)} over`
                : `${fmtUsd(e.target_amount - e.net)} left`}
            </span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-slate-800">
            <div
              className={`h-full ${pct > 100 ? "bg-red-500" : "bg-emerald-400"}`}
              style={{ width: `${Math.min(100, pct)}%` }}
            />
          </div>
        </div>
      )}
    </div>
  );
}

function Breakdown({ e }: { e: EventData }) {
  useBalanceVisibility();
  const { person } = usePeople();
  const max = Math.max(...e.by_category.map((c) => c.amount), 1);
  return (
    <Card title="Where it went">
      <ul className="space-y-3">
        {e.by_category.map((c) => (
          <li key={c.category} className="text-sm">
            <div className="mb-1 flex justify-between gap-3">
              <span className="min-w-0 truncate">{c.label}</span>
              <span className="shrink-0 tabular-nums">{fmtUsd(c.amount)}</span>
            </div>
            <div className="h-1.5 rounded-full bg-slate-800">
              <div
                className="h-1.5 rounded-full bg-sky-400"
                style={{ width: `${(c.amount / max) * 100}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
      {e.by_person.length > 1 && (
        <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-800 pt-3">
          {e.by_person.map((p) => (
            <span
              key={p.person_id}
              className="inline-flex items-center gap-1.5 rounded-full bg-slate-800 px-3 py-1 text-xs"
            >
              <i
                className="h-2 w-2 rounded-full"
                style={{ background: person(p.person_id)?.color }}
              />
              {person(p.person_id)?.name ?? "?"} {fmtUsd(p.amount)}
            </span>
          ))}
        </div>
      )}
    </Card>
  );
}

function DeleteEvent({ e, onDeleted }: { e: EventSummary; onDeleted: () => void }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <div className="mt-5 border-t border-slate-800 pt-4">
      {error && <ErrorNote message={error} />}
      {confirming ? (
        <div className="space-y-2">
          <p className="text-sm text-slate-300">
            Delete “{e.name}”? Its {e.count} transaction
            {e.count === 1 ? "" : "s"} stay in your history, just untagged.
          </p>
          <div className="grid grid-cols-2 gap-2">
            <button
              onClick={() => setConfirming(false)}
              className="min-h-11 rounded-lg bg-slate-800 text-sm"
            >
              Keep
            </button>
            <button
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  await deleteEvent(e.id);
                  onDeleted();
                } catch (err) {
                  setError(err instanceof Error ? err.message : String(err));
                  setBusy(false);
                }
              }}
              className="min-h-11 rounded-lg bg-red-800 text-sm"
            >
              {busy ? "Deleting…" : "Delete"}
            </button>
          </div>
        </div>
      ) : (
        <button
          onClick={() => setConfirming(true)}
          className="min-h-11 w-full rounded-lg text-sm text-red-300"
        >
          Delete event
        </button>
      )}
    </div>
  );
}

/** Movement that can belong to a trip: purchases, refunds and paybacks —
 *  not card payments or transfers between your own accounts. */
const taggable = (t: Transaction) =>
  t.flow !== "internal" &&
  !t.flow?.startsWith("owner_") &&
  t.display_label !== "Card payment";

/** Checklist of everything dated within the event (optionally the 30 days
 *  before, for flights and hotels booked ahead). Travel is pre-checked. */
function AddTransactions({
  event: e,
  onClose,
  onSaved,
}: {
  event: EventData;
  onClose: () => void;
  onSaved: () => void;
}) {
  useBalanceVisibility();
  const [early, setEarly] = useState(false);
  const [query, setQuery] = useState("");
  const { view, person, businessLabel } = usePeople();
  const start = early ? addDays(e.start_date, -30) : e.start_date;
  // Scoped to the person tab in the header, like every other list.
  const report = useReport(`tag:${e.id}:${start}:${view}`, () =>
    getAllTransactions(eventTransactionRequest(e, start, view)),
  );
  const whose =
    view === BUSINESS
      ? `${businessLabel} transactions`
      : view === null
        ? "Everyone's personal transactions"
        : person(view)
          ? `${person(view)!.name}'s transactions`
          : "your transactions";
  const others = useReport("events", () => getEvents());
  const otherName = (id: number) =>
    others.data?.events.find((x) => x.id === id)?.name ?? "another event";
  const rows = useMemo(
    () => (report.data?.transactions ?? []).filter(taggable),
    [report.data],
  );
  // Explicit choices override the defaults (tagged here, or untagged travel).
  const [choices, setChoices] = useState<Record<string, boolean>>({});
  const initial = (t: Transaction) =>
    t.event_id === e.id ||
    (t.event_id === null &&
      t.effective_category === "TRAVEL" &&
      t.date >= e.start_date);
  const checked = (t: Transaction) => choices[t.transaction_id] ?? initial(t);
  const add = rows.filter((t) => checked(t) && t.event_id !== e.id);
  const remove = rows.filter((t) => !checked(t) && t.event_id === e.id);
  const q = query.trim().toLowerCase();
  const visible = q
    ? rows.filter((t) =>
        `${t.display_name} ${t.name} ${t.merchant_name ?? ""}`
          .toLowerCase()
          .includes(q),
      )
    : rows;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const byDay = new Map<string, Transaction[]>();
  for (const t of visible) byDay.set(t.date, [...(byDay.get(t.date) ?? []), t]);

  async function save() {
    setBusy(true);
    setError("");
    try {
      await tagEventTransactions(
        e.id,
        add.map((t) => t.transaction_id),
        remove.map((t) => t.transaction_id),
      );
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  const changes = add.length + remove.length;
  return (
    <Sheet title={`Add to ${e.name}`} onClose={() => !busy && onClose()}>
      <div className="space-y-3">
        <input
          type="search"
          value={query}
          onChange={(ev) => setQuery(ev.target.value)}
          placeholder="Search merchants"
          aria-label="Search merchants"
          className="block w-full rounded-lg border border-slate-700 bg-slate-800 px-3 py-2.5 text-base"
        />
        <label className="flex min-h-11 items-center gap-3 text-sm">
          <input
            type="checkbox"
            checked={early}
            onChange={(ev) => setEarly(ev.target.checked)}
            className="h-5 w-5 accent-emerald-500"
          />
          Include the 30 days before (flights, hotels booked ahead)
        </label>
        <p className="text-xs text-slate-400">
          Showing {whose}. Switch the tab at the top to add someone else's.
        </p>
      </div>
      {error && <ErrorNote message={error} />}
      {report.error ? (
        <ErrorState message={report.error} retry={report.retry} />
      ) : !report.data ? (
        <Spinner />
      ) : visible.length === 0 ? (
        <EmptyState>
          {q ? "No matching transactions." : "No transactions in these dates yet."}
        </EmptyState>
      ) : (
        <div className="mt-2">
          {[...byDay].map(([day, list]) => (
            <section key={day}>
              <h3 className="sticky top-0 z-[1] bg-slate-900 py-1.5 text-xs font-medium text-slate-400">
                {dayLabel(day)}
              </h3>
              {list.map((t) => (
                <label
                  key={t.transaction_id}
                  className="flex min-h-14 cursor-pointer items-center gap-3 border-b border-slate-800 py-2"
                >
                  <input
                    type="checkbox"
                    checked={checked(t)}
                    onChange={(ev) =>
                      setChoices((c) => ({
                        ...c,
                        [t.transaction_id]: ev.target.checked,
                      }))
                    }
                    className="h-5 w-5 shrink-0 accent-emerald-500"
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">
                      {displayName(t.display_name || t.merchant_name || t.name)}
                    </span>
                    <span className="block truncate text-[11px] text-slate-400">
                      {t.display_label}
                      {t.pending ? " · Pending" : ""}
                      {t.event_id !== null && t.event_id !== e.id && (
                        <span className="text-amber-200">
                          {" "}
                          · In {otherName(t.event_id)}
                        </span>
                      )}
                    </span>
                  </span>
                  <span className="shrink-0 text-sm">
                    <Amount t={t} />
                  </span>
                </label>
              ))}
            </section>
          ))}
        </div>
      )}
      {/* Pinned over the sheet's safe-area padding so rows never show beneath it. */}
      <div
        className="sticky z-10 -mx-4 mt-3 border-t border-slate-800 bg-slate-900 px-4 pt-3"
        style={{
          bottom: "calc(-20px - env(safe-area-inset-bottom, 0px))",
          paddingBottom: "calc(12px + env(safe-area-inset-bottom, 0px))",
        }}
      >
        <button
          disabled={busy || changes === 0}
          onClick={() => void save()}
          className="min-h-12 w-full rounded-lg bg-emerald-700 text-sm font-medium disabled:opacity-50"
        >
          {busy
            ? "Saving…"
            : changes === 0
              ? "No changes"
              : [
                  add.length && `Add ${add.length}`,
                  remove.length && `remove ${remove.length}`,
                ]
                  .filter(Boolean)
                  .join(", ")
                  .replace(/^r/, "R")}
        </button>
      </div>
    </Sheet>
  );
}
