import Sheet from "../components/Sheet";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useReport } from "../lib/useReport";
import { ErrorState } from "../components/PageState";
import { EmptyState } from "../components/PageState";
import { useCallback, useState } from "react";
import {
  BUSINESS,
  Budget,
  deleteBudget,
  fmtUsd,
  getBudgets,
  getCategories,
  putBudget,
} from "../lib/api";
import { BusinessSpending } from "./BusinessDashboard";
import { Card, ErrorNote, Spinner } from "../components/Card";
import { BudgetBar } from "../components/BudgetBar";
import BudgetTransactions from "../components/BudgetTransactions";
import { usePeople } from "../lib/people";

function paceNote(b: Budget) {
  if (b.projected_spend == null) return null;
  if (b.projected_exceed_date) return `On pace for ${fmtUsd(b.projected_spend)} · over by ~${new Date(`${b.projected_exceed_date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" })}`;
  return `On pace for ${fmtUsd(b.projected_spend)}`;
}

function monthShift(month: string, delta: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export default function Budgets() {
  useBalanceVisibility();
  const { view } = usePeople();
  return view === BUSINESS ? (
    <BusinessSpending />
  ) : (
    <PersonalBudgets key={String(view)} />
  );
}

function PersonalBudgets() {
  useBalanceVisibility();
  const { view, person, people } = usePeople();
  const together = view === null;
  const thisMonth = new Date().toLocaleDateString("en-CA").slice(0, 7);
  const [month, setMonth] = useState(thisMonth);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [newCat, setNewCat] = useState("");
  const [newLimit, setNewLimit] = useState("");
  const [opened, setOpened] = useState<Budget | null>(null);

  const [revision, setRevision] = useState(0);
  const load = useCallback(() => setRevision((n) => n + 1), []);

  const {
    data,
    error: loadError,
    retry,
  } = useReport(`${view}:${month}:${revision}`, async () => ({
    ...(await getBudgets(month, view)),
    scope: view,
  }));

  const categoryReport = useReport(String(view), () => getCategories(view));
  const categories = categoryReport.data?.categories ?? [];

  const owner = view;

  const budgetedCats = new Set(data?.budgets.map((b) => b.category));

  async function add() {
    const limit = parseFloat(newLimit);
    if (owner === null || !newCat || !Number.isFinite(limit) || limit <= 0)
      return;
    setBusy(true);
    setError("");
    try {
      await putBudget(newCat, limit, owner);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return;
    } finally {
      setBusy(false);
    }
    setAdding(false);
    setNewCat("");
    setNewLimit("");
    load();
  }

  return (
    <div className="compact-page space-y-3">
      {error && <ErrorNote message={error} />}
      <Card
        title={`${together ? "Household budgets" : `${person(view)?.name ?? ""}'s budgets`} — ${month}`}
        action={
          <div className="flex gap-1 text-sm">
            <button
              aria-label="Previous month"
              onClick={() => setMonth(monthShift(month, -1))}
              className="rounded-md px-2 py-1 text-slate-400 hover:bg-slate-800"
            >
              ←
            </button>
            {month !== thisMonth && (
              <button
                onClick={() => setMonth(thisMonth)}
                className="rounded-md px-2 py-1 text-slate-400 hover:bg-slate-800"
              >
                Today
              </button>
            )}
            <button
              aria-label="Next month"
              onClick={() => setMonth(monthShift(month, 1))}
              disabled={month >= thisMonth}
              className="rounded-md px-2 py-1 text-slate-400 hover:bg-slate-800 disabled:opacity-30"
            >
              →
            </button>
          </div>
        }
      >
        {loadError ? (
          <ErrorState message={loadError} retry={retry} />
        ) : !data ? (
          <div aria-busy="true">
            <Spinner />
            <p role="status" className="text-xs text-slate-400">
              Updating budgets…
            </p>
          </div>
        ) : data.budgets.length === 0 ? (
          <EmptyState>No budgets set yet.</EmptyState>
        ) : (
          <div className="space-y-2">
            {data.budgets.map((b) => (
              <div key={b.category} className="group relative">
                <button
                  aria-label={`${b.label} transactions`}
                  onClick={() => setOpened(b)}
                  className="-mx-2 block w-[calc(100%+1rem)] rounded-lg px-2 py-2 text-left hover:bg-slate-800/60 active:bg-slate-800"
                >
                  <BudgetBar
                    b={b}
                    chevron
                    split={
                      together && b.by_person
                        ? b.by_person
                            .map(
                              (x) =>
                                `${person(x.person_id)?.name ?? "?"} ${fmtUsd(x.monthly_limit)}`,
                            )
                            .join(" · ")
                        : undefined
                    }
                  />
                  {paceNote(b) && <p className={`mt-1 text-xs ${b.projected_exceed_date ? "text-amber-200" : "text-slate-400"}`}>{paceNote(b)}</p>}
                </button>
                {!together && (
                  <BudgetControls
                    budget={b}
                    owner={owner as number}
                    load={load}
                  />
                )}
              </div>
            ))}
          </div>
        )}
        {data && (
          <p className="mt-4 border-t border-slate-800 pt-3 text-sm text-slate-400">
            Unbudgeted spending: {fmtUsd(data.unbudgeted_spend)}
          </p>
        )}
      </Card>
      {opened && (
        <BudgetTransactions
          budget={
            data?.budgets.find((b) => b.category === opened.category) ?? opened
          }
          month={month}
          view={view}
          onClose={() => setOpened(null)}
          onChanged={load}
        />
      )}

      {together ? (
        <p className="text-sm text-slate-500">
          Together adds up everyone's budgets and spending. To add or remove a
          budget, switch to {people.map((p) => p.name).join(" or ")}'s tab.
        </p>
      ) : (
        <div>
          <button
            disabled={!data || busy}
            className="min-h-11 rounded-lg bg-emerald-700 px-4 text-sm"
            onClick={() => {
              setError("");
              setAdding(true);
            }}
          >
            Add budget
          </button>
          {adding && (
            <Sheet
              title={`Add a budget for ${person(view)?.name ?? ""}`}
              onClose={() => setAdding(false)}
            >
              {error && <ErrorNote message={error} />}
              {categoryReport.error && (
                <ErrorState
                  message={categoryReport.error}
                  retry={categoryReport.retry}
                />
              )}
              {!categoryReport.data && !categoryReport.error && <Spinner />}
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void add();
                }}
                className="space-y-3"
              >
                <select
                  disabled={!categoryReport.data}
                  value={newCat}
                  onChange={(e) => setNewCat(e.target.value)}
                  aria-label="Category"
                  className="w-full min-w-0 rounded-md border border-slate-700 bg-slate-800 px-2 py-1.5 text-base sm:w-auto sm:text-sm"
                >
                  <option value="">Choose category…</option>
                  {categories
                    .filter((c) => !budgetedCats.has(c.code))
                    .map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.label} ({fmtUsd(c.month_spend)} this month)
                      </option>
                    ))}
                </select>
                <input
                  type="number"
                  inputMode="decimal"
                  min="0.01"
                  step="0.01"
                  placeholder="Monthly limit"
                  value={newLimit}
                  onChange={(e) => setNewLimit(e.target.value)}
                  aria-label="Monthly limit"
                  className="w-36 min-w-0 flex-1 rounded-md border border-slate-700 bg-slate-800 px-2 py-1.5 text-base sm:flex-none sm:text-sm"
                />
                <button
                  disabled={busy || !newCat || !(Number(newLimit) > 0)}
                  className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500"
                >
                  {busy ? "Saving…" : "Add budget"}
                </button>
              </form>
            </Sheet>
          )}
        </div>
      )}
    </div>
  );
}

function BudgetControls({
  budget,
  owner,
  load,
}: {
  budget: Budget;
  owner: number;
  load: () => void;
}) {
  useBalanceVisibility();
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [limit, setLimit] = useState(String(budget.monthly_limit));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await fn();
      setEditing(false);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="mt-1 flex justify-end">
      <button
        aria-label={`Edit ${budget.label} budget`}
        disabled={busy}
        onClick={() => {
          setLimit(String(budget.monthly_limit));
          setConfirming(false);
          setError("");
          setEditing(true);
        }}
        className="min-h-11 rounded-lg px-3 text-sm text-emerald-300"
      >
        Edit
      </button>
      {editing && (
        <Sheet
          title={`Edit ${budget.label} budget`}
          onClose={() => setEditing(false)}
        >
          {error && <ErrorNote message={error} />}
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              void run(() => putBudget(budget.category, Number(limit), owner));
            }}
          >
            <label className="block text-sm text-slate-300">
              Monthly limit
              <input
                aria-label={`Limit for ${budget.label}`}
                type="number"
                inputMode="decimal"
                required
                min="0.01"
                step="0.01"
                value={limit}
                onChange={(e) => setLimit(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-600 bg-slate-800 p-2"
              />
            </label>
            <div className="flex gap-2">
              <button
                disabled={busy}
                className="rounded-lg bg-emerald-700 px-4"
              >
                Save limit
              </button>
              <button
                type="button"
                onClick={() => setEditing(false)}
                className="rounded-lg bg-slate-800 px-4"
              >
                Cancel
              </button>
            </div>
            <div className="border-t border-slate-700 pt-3">
              {confirming ? (
                <div role="alert">
                  <p className="text-sm text-slate-300">
                    Remove this budget? Transactions stay in place.
                  </p>
                  <div className="mt-2 flex gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void run(() => deleteBudget(budget.category, owner))
                      }
                      className="rounded-lg bg-red-900 px-3"
                    >
                      Confirm removal
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirming(false)}
                      className="rounded-lg bg-slate-800 px-3"
                    >
                      Keep budget
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setConfirming(true)}
                  className="rounded-lg px-3 text-red-200"
                >
                  Remove budget
                </button>
              )}
            </div>
          </form>
        </Sheet>
      )}
    </div>
  );
}
