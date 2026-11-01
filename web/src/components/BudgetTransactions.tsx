import { undoChange } from "../lib/api";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useReport } from "../lib/useReport";
import {
  Budget,
  fmtUsd,
  getCategories,
  getAllTransactions,
  PersonScope,
  Transaction,
} from "../lib/api";
import { monthBounds, monthLabel } from "../lib/dates";
import { Spinner } from "./Card";
import { EmptyState, ErrorState } from "./PageState";
import Sheet from "./Sheet";
import TransactionDetail from "./TransactionDetail";
import TransactionRow from "./TransactionRow";

/** Budget "spent" counts only these settled flows (refunds net them). */
const COUNTED = ["spending", "card_payment_unlinked"];

/** Bottom sheet listing the transactions behind one budget bar for a month.
 *  Tapping a row swaps to its detail sheet so a miscategorized charge can be
 *  fixed in place; the budget refreshes after any save. */
export default function BudgetTransactions({
  budget,
  month,
  view,
  onClose,
  onChanged,
}: {
  budget: Budget;
  month: string;
  view: PersonScope;
  onClose: () => void;
  onChanged: () => void;
}) {
  useBalanceVisibility();
  const [start, end] = monthBounds(month);
  const [revision, setRevision] = useState(0);
  const [detail, setDetail] = useState<Transaction | null>(null);
  const [ruleBatch, setRuleBatch] = useState("");
  const [ruleError, setRuleError] = useState("");
  const report = useReport(
    `${budget.category}:${month}:${view}:${revision}`,
    () =>
      getAllTransactions({
        category: budget.category,
        start,
        end,
        person: view,
      }),
  );
  const categories = useReport(String(view), () => getCategories(view));
  const together = view === null;
  const rows = report.data?.transactions ?? [];
  const counted = rows.filter((t) => !t.pending && COUNTED.includes(t.flow ?? ""));
  const pending = rows.filter((t) => t.pending);
  const other = rows.filter((t) => !t.pending && !COUNTED.includes(t.flow ?? ""));
  const title = `${budget.label} · ${monthLabel(month)}`;

  if (detail)
    return (
      <TransactionDetail
        txn={detail}
        categories={categories.data?.categories ?? []}
        onClose={() => setDetail(null)}
        onRuleSaved={batch => { setRuleBatch(batch); setDetail(null); setRevision(n => n + 1); onChanged(); }}
        onSaved={() => {
          setDetail(null);
          setRevision((n) => n + 1);
          onChanged();
        }}
      />
    );

  const group = (label: string, list: Transaction[], note?: string) =>
    list.length > 0 && (
      <section className="mt-4">
        <h3 className="text-xs font-medium uppercase tracking-wide text-slate-400">
          {label}
        </h3>
        {note && <p className="mt-0.5 text-xs text-slate-500">{note}</p>}
        <div className="mt-1 divide-y divide-slate-800">
          {list.map((t) => (
            <TransactionRow
              key={t.transaction_id}
              t={t}
              together={together}
              showDate
              compactCategory
              categories={categories.data?.categories}
              onClick={() => setDetail(t)}
              onRecategorized={() => {
                setRevision((n) => n + 1);
                onChanged();
              }}
            />
          ))}
        </div>
      </section>
    );

  return (
    <Sheet title={title} onClose={onClose}>
      <div>
        {ruleBatch && <p role="status" className="text-sm">Rule saved. <button className="min-h-11 text-emerald-300" onClick={() => void undoChange(ruleBatch).then(() => { setRuleBatch(""); setRevision(n => n + 1); onChanged(); }).catch(e => setRuleError(String(e)))}>Undo</button></p>}
        {ruleError && <p role="alert" className="text-red-300">{ruleError}</p>}
        <p className="text-3xl font-semibold tabular-nums">
          {fmtUsd(report.data ? report.data.summary.spent : budget.spent)}
        </p>
        <p className="mt-1 text-sm text-slate-400">
          of {fmtUsd(budget.monthly_limit)} ·{" "}
          {budget.remaining < 0
            ? `${fmtUsd(-budget.remaining)} over`
            : `${fmtUsd(budget.remaining)} left`}
          {report.data &&
            ` · ${counted.length} transaction${counted.length === 1 ? "" : "s"}`}
        </p>
      </div>
      {report.error ? (
        <ErrorState message={report.error} retry={report.retry} />
      ) : !report.data ? (
        <Spinner />
      ) : rows.length === 0 ? (
        <EmptyState>No {budget.label.toLowerCase()} transactions this month.</EmptyState>
      ) : (
        <>
          {group("Counted", counted)}
          {group("Pending", pending, "Not counted until they settle.")}
          {group(
            "Not counted",
            other,
            "In this category but treated as a transfer, income or payment.",
          )}
        </>
      )}
      <Link
        to={`/transactions?${new URLSearchParams({ category: budget.category, start, end })}`}
        className="mt-5 flex min-h-11 items-center justify-center rounded-lg bg-slate-800 text-sm font-medium text-emerald-300"
      >
        Open in Transactions →
      </Link>
    </Sheet>
  );
}
