import { maskMoneyText } from "../lib/display";
import Sheet from "../components/Sheet";
import { useReport } from "../lib/useReport";
import { ErrorState } from "../components/PageState";
import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { FormEvent, useState } from "react";
import {
  addContribution,
  BUSINESS,
  fmtUsd,
  getAllAccounts,
  getGoals,
  Goal,
  GoalDraft,
  removeContribution,
  removeGoal,
  saveGoal,
} from "../lib/api";
import { GoalProgress } from "../components/GoalProgress";
import { Owner, usePeople } from "../lib/people";
import { Card, ErrorNote, Spinner } from "../components/Card";
import { EmptyState } from "../components/PageState";

const field =
  "mt-1 block w-full min-w-0 rounded-lg border border-slate-700 bg-slate-800 p-2 text-base sm:text-sm";
const button =
  "min-h-11 rounded-lg bg-slate-800 px-3 text-sm hover:bg-slate-700 disabled:opacity-50";
const today = () => new Date().toLocaleDateString("en-CA");

export default function Goals() {
  useBalanceVisibility();

  const { view, people } = usePeople();
  const business = view === BUSINESS;

  const [revision, setRevision] = useState(0);
  const [editing, setEditing] = useState<number | undefined>();
  const [showForm, setShowForm] = useState(false);
  const blank = (): GoalDraft => ({
    name: "",
    person_id: business || view === null ? null : view,
    books: business ? "business" : "personal",
    target_amount: 0,
    target_date: null,
    source: "manual",
    account_ids: [],
  });
  const [draft, setDraft] = useState<GoalDraft>(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const report = useReport(`${view}:${revision}`, () => getGoals(view));
  const accountReport = useReport("accounts", () => getAllAccounts());
  const goals = report.data?.goals;
  const accounts = accountReport.data?.accounts ?? [];
  const [detailsId, setDetailsId] = useState<number | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [detailSnapshot, setDetailSnapshot] = useState<Goal>();
  const details =
    detailsId === null
      ? undefined
      : (goals?.find((g) => g.id === detailsId) ?? detailSnapshot);
  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await fn();
      setRevision((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  function edit(g?: Goal) {
    setConfirmDelete(false);
    setError("");
    setEditing(g?.id);
    setDraft(
      g
        ? {
            name: g.name,
            person_id: g.person_id,
            books: g.books,
            target_amount: g.target_amount,
            target_date: g.target_date,
            source: g.source,
            account_ids: g.account_ids,
          }
        : blank(),
    );
    setShowForm(true);
  }
  function save(e: FormEvent) {
    e.preventDefault();
    void run(async () => {
      await saveGoal(draft, editing);
      setShowForm(false);
    });
  }
  const eligible = accounts.filter(
    (a) =>
      !a.hidden &&
      Boolean(a.is_business) === business &&
      (draft.person_id === null || a.person_id === draft.person_id),
  );

  return (
    <div className="compact-page space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold">Goals</h1>
          <p className="mt-1 text-sm text-slate-400">
            Save toward what matters.
          </p>
        </div>
        <button disabled={busy} className={button} onClick={() => edit()}>
          Add goal
        </button>
      </div>
      {error && <ErrorNote message={error} />}
      {showForm && (
        <Sheet
          title={editing ? "Edit goal" : "New goal"}
          onClose={() => setShowForm(false)}
        >
          {error && <ErrorNote message={error} />}
          <form onSubmit={save} className="space-y-3">
            <label className="block text-sm text-slate-300">
              Goal name
              <input
                aria-label="Goal name"
                required
                maxLength={80}
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                className={field}
              />
            </label>
            <label className="block text-sm text-slate-300">
              Owner
              <select
                aria-label="Goal owner"
                value={draft.person_id ?? "shared"}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    person_id:
                      e.target.value === "shared"
                        ? null
                        : Number(e.target.value),
                    account_ids: [],
                  })
                }
                className={field}
              >
                {!business &&
                  people
                    .filter((p) => view === null || p.id === view)
                    .map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                {(business || view === null) && (
                  <option value="shared">
                    {business ? "Shared business" : "Shared household"}
                  </option>
                )}
              </select>
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="min-w-0 text-sm text-slate-300">
                Target amount
                <input
                  aria-label="Target amount"
                  type="number"
                  inputMode="decimal"
                  min="0.01"
                  step="0.01"
                  required
                  value={draft.target_amount || ""}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      target_amount: Number(e.target.value),
                    })
                  }
                  className={field}
                />
              </label>
              <label className="min-w-0 text-sm text-slate-300">
                Target date (optional)
                <input
                  aria-label="Target date"
                  type="date"
                  value={draft.target_date ?? ""}
                  onChange={(e) =>
                    setDraft({ ...draft, target_date: e.target.value || null })
                  }
                  className={field}
                />
              </label>
            </div>
            <label className="block text-sm text-slate-300">
              Progress source
              <select
                aria-label="Progress source"
                value={draft.source}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    source: e.target.value as GoalDraft["source"],
                    account_ids: [],
                  })
                }
                className={field}
              >
                <option value="manual">Manual contributions</option>
                <option value="accounts">Linked account balances</option>
              </select>
            </label>
            {draft.source === "accounts" && accountReport.error && (
              <ErrorState
                message={accountReport.error}
                retry={accountReport.retry}
              />
            )}
            {draft.source === "accounts" &&
              !accountReport.data &&
              !accountReport.error && <Spinner />}
            {draft.source === "accounts" && accountReport.data && (
              <fieldset className="rounded-lg border border-slate-700 p-3">
                <legend className="text-sm">Linked accounts</legend>
                {eligible.map((a) => (
                  <label
                    key={a.account_id}
                    className="flex items-center gap-3 py-2 text-sm"
                  >
                    <input
                      type="checkbox"
                      checked={draft.account_ids.includes(a.account_id)}
                      onChange={(e) =>
                        setDraft({
                          ...draft,
                          account_ids: e.target.checked
                            ? [...draft.account_ids, a.account_id]
                            : draft.account_ids.filter(
                                (id) => id !== a.account_id,
                              ),
                        })
                      }
                    />
                    <span className="min-w-0 break-words">
                      {displayName(a.name)} ····{a.mask} ·{" "}
                      {fmtUsd(a.current_balance)}
                    </span>
                  </label>
                ))}
                {!eligible.length && (
                  <EmptyState>No eligible accounts for this owner.</EmptyState>
                )}
                <p className="text-xs text-slate-400">
                  Balances are summed; credit and loans subtract. Linking the
                  same account to several goals does not reserve funds.
                </p>
              </fieldset>
            )}
            <div className="flex gap-2">
              <button disabled={busy} className={`${button} bg-emerald-700`}>
                Save goal
              </button>
              <button
                type="button"
                className={button}
                onClick={() => setShowForm(false)}
              >
                Cancel
              </button>
            </div>
            {editing && (
              <div className="border-t border-slate-700 pt-3">
                {confirmDelete ? (
                  <div role="alert">
                    <p className="text-sm">
                      Delete this goal and its contribution log?
                    </p>
                    <div className="mt-2 flex gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        className={`${button} text-red-200`}
                        onClick={() =>
                          void run(async () => {
                            await removeGoal(editing);
                            setShowForm(false);
                          })
                        }
                      >
                        Confirm deletion
                      </button>
                      <button
                        type="button"
                        className={button}
                        onClick={() => setConfirmDelete(false)}
                      >
                        Keep goal
                      </button>
                    </div>
                  </div>
                ) : (
                  <button
                    type="button"
                    className={`${button} text-red-200`}
                    onClick={() => setConfirmDelete(true)}
                  >
                    Delete goal
                  </button>
                )}
              </div>
            )}
          </form>
        </Sheet>
      )}
      {report.error && (
        <ErrorState message={report.error} retry={report.retry} />
      )}
      {!goals && !report.error && (
        <Card>
          <Spinner />
        </Card>
      )}
      {goals && !goals.length && (
        <Card>
          <EmptyState>
            No goals in this view yet. Add one to start tracking progress.
          </EmptyState>
        </Card>
      )}
      {goals?.map((g) => (
        <Card
          key={g.id}
          title={g.name}
          action={
            <span className="text-xs text-slate-400">
              {g.person_id ? (
                <Owner id={g.person_id} />
              ) : business ? (
                "Shared business"
              ) : (
                "Shared household"
              )}
            </span>
          }
        >
          <GoalProgress goal={g} expanded={false} />
          <div className="mt-1 flex flex-wrap justify-end gap-2">
            <button
              disabled={busy}
              aria-label={`Edit ${g.name}`}
              className="min-h-11 rounded-lg px-3 text-sm text-emerald-300"
              onClick={() => edit(g)}
            >
              Edit
            </button>
            <button
              aria-label={`Progress details for ${g.name}`}
              className="min-h-11 rounded-lg px-3 text-sm text-emerald-300"
              onClick={() => {
                setDetailSnapshot(g);
                setDetailsId(g.id);
              }}
            >
              {g.source === "manual"
                ? "Contributions & history"
                : "Progress details"}
            </button>
          </div>
        </Card>
      ))}
      {details && (
        <Sheet
          title={`${details.name} progress`}
          onClose={() => setDetailsId(null)}
        >
          {error && <ErrorNote message={error} />}
          {report.error ? (
            <ErrorState message={report.error} retry={report.retry} />
          ) : !goals ? (
            <Spinner />
          ) : (
            <GoalProgress goal={details} expanded />
          )}
          <p className="mt-3 text-xs text-slate-400">
            {details.source === "manual"
              ? "Manual contributions"
              : "Linked account balances"}
          </p>
          {details.source === "manual" && (
            <>
              <ContributionForm goal={details} busy={busy} run={run} />
              <h3 className="mt-4 text-sm font-medium">History</h3>
              {!details.contributions.length && (
                <EmptyState>No contributions yet.</EmptyState>
              )}
              <ul className="divide-y divide-slate-800">
                {goals &&
                  details.contributions.map((c) => (
                    <li
                      key={c.id}
                      className="flex items-start justify-between gap-2 py-2 text-sm"
                    >
                      <span className="min-w-0 break-words">
                        {c.date} · {fmtUsd(c.amount)}
                        {c.note && (
                          <span className="block text-xs text-slate-400">
                            {maskMoneyText(c.note)}
                          </span>
                        )}
                      </span>
                      <button
                        disabled={busy}
                        aria-label={`Remove contribution ${fmtUsd(c.amount)} on ${c.date}`}
                        className={`${button} text-red-200`}
                        onClick={() =>
                          void run(() => removeContribution(details.id, c.id))
                        }
                      >
                        Remove
                      </button>
                    </li>
                  ))}
              </ul>
            </>
          )}
        </Sheet>
      )}
      <p className="text-xs text-slate-400">
        On track compares progress with a straight line from goal creation to
        its target date. Monthly saving divides the remaining amount by whole
        months left (rounded up); overdue goals show the outstanding amount.
        Together includes both people and shared household goals.
      </p>
    </div>
  );
}
function ContributionForm({
  goal,
  busy,
  run,
}: {
  goal: Goal;
  busy: boolean;
  run: (fn: () => Promise<unknown>) => Promise<void>;
}) {
  useBalanceVisibility();
  const [amount, setAmount] = useState("");
  const [when, setWhen] = useState(today);
  const [note, setNote] = useState("");
  return (
    <form
      className="mt-4 space-y-2 border-t border-slate-800 pt-3"
      onSubmit={(e) => {
        e.preventDefault();
        void run(async () => {
          await addContribution(goal.id, Number(amount), when, note);
          setAmount("");
          setNote("");
        });
      }}
    >
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="min-w-0 text-xs text-slate-400">
          Contribution amount
          <input
            aria-label={`Contribution amount for ${goal.name}`}
            required
            type="number"
            inputMode="decimal"
            min="0.01"
            step="0.01"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            className={field}
          />
        </label>
        <label className="min-w-0 text-xs text-slate-400">
          Date
          <input
            aria-label={`Contribution date for ${goal.name}`}
            type="date"
            required
            max={today()}
            value={when}
            onChange={(e) => setWhen(e.target.value)}
            className={field}
          />
        </label>
      </div>
      <label className="block text-xs text-slate-400">
        Note (optional)
        <input
          aria-label={`Contribution note for ${goal.name}`}
          maxLength={200}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          className={field}
        />
      </label>
      <button disabled={busy} className={button}>
        Add contribution
      </button>
    </form>
  );
}
