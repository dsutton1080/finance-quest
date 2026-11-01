import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { useEffect, useState } from "react";
import { ruleTitle } from "../lib/rules";
import {
  Category,
  fmtUsd,
  getEvents,
  patchBusiness,
  patchCategory,
  patchFlow,
  FLOW_LABELS,
  patchReviewed,
  setTransactionEvent,
  Transaction,
} from "../lib/api";
import { useReport } from "../lib/useReport";
import { Owner } from "../lib/people";
import Sheet from "./Sheet";
import RuleEditor from "./RuleEditor";
import { ruleDraft, listRules, RuleDraft } from "../lib/api";

const source = (value: string) =>
  ({
    override: "Transaction override",
    rule: "Rule",
    plaid: "Bank category",
    none: "Uncategorized",
    account: "Account default",
  })[value] || value;
export default function TransactionDetail({
  txn: t,
  categories,
  onClose,
  onSaved,
  onRuleSaved,
}: {
  txn: Transaction;
  categories: Category[];
  onClose: () => void;
  onSaved: () => void;
  onRuleSaved?: (batch: string) => void;
}) {
  useBalanceVisibility();
  const [rule, setRule] = useState<RuleDraft | null>(null);
  const [rules, setRules] = useState<RuleDraft[]>([]);
  useEffect(() => {
    if (t.category_rule_id || t.business_rule_id || t.flow_rule_id || t.review_rule_id) {
      void listRules().then(result => setRules(result.rules)).catch(() => {});
    }
  }, [t.category_rule_id, t.business_rule_id, t.flow_rule_id, t.review_rule_id]);
  const titleFor = (id: number | null) => {
    const found = rules.find(r => r.id === id);
    return found ? ruleTitle(found) : 'Rule';
  };
  async function openRule(id?: number | null) { try { if (id) { const found = rules.find(r => r.id === id); if (found) setRule(found); } else setRule(await ruleDraft(t.transaction_id)); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } }
  const [category, setCategory] = useState(t.effective_category),
    [categoryMerchant, setCategoryMerchant] = useState(false);
  const [business, setBusiness] = useState(String(t.effective_business)),
    [businessMerchant, setBusinessMerchant] = useState(false);
  const [flow, setFlow] = useState(t.flow_override ?? ""), [flowMerchant, setFlowMerchant] = useState(false);
  const [eventId, setEventId] = useState(String(t.event_id ?? ""));
  const events = useReport("events", () => getEvents());
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const field =
    // 16px text: smaller inputs make iOS zoom the page on focus.
    "w-full min-w-0 rounded-lg border border-slate-700 bg-slate-800 px-3 text-base";
  async function save(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }
  if (rule) return <RuleEditor initial={rule} lockedMerchant={!rule.id} onClose={() => setRule(null)} onChanged={batch => { setRule(null); onRuleSaved ? onRuleSaved(batch) : onSaved(); }} />;
  return (
    <Sheet
      title="Transaction details"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <div className="mb-5">
        <h3 className="break-words text-xl font-semibold">
          {displayName(t.merchant_name || t.name)}
        </h3>
        <p className="mt-1 text-2xl font-semibold tabular-nums">
          {t.amount < 0 ? "+" : t.amount > 0 ? "−" : ""}
          {fmtUsd(Math.abs(t.amount))}
        </p>
        <p className="mt-1 text-sm text-slate-400">
          {t.display_label}
          {t.pending ? " · Pending" : ""}
        </p>
      </div>
      <dl className="txn-details mb-5 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2 text-sm">
        <dt>Original name</dt>
        <dd className="break-words">{displayName(t.name)}</dd>
        <dt>Date</dt>
        <dd>
          {t.date}
          {t.datetime ? (
            <span className="block">
              {new Date(t.datetime).toLocaleString()}
            </span>
          ) : (
            <span className="block text-xs text-slate-400">
              Time not supplied by bank
            </span>
          )}
        </dd>
        <dt>Account</dt>
        <dd className="break-words">
          {displayName(t.account_name)}
          {t.mask ? ` ····${t.mask}` : ""}
        </dd>
        <dt>Owner</dt>
        <dd>
          <Owner id={t.person_id} />
        </dd>
        <dt>Status</dt>
        <dd>{t.pending ? "Pending · may change before posting" : "Settled"}</dd>
        <dt>Category</dt>
        <dd>
          {t.category_label}
          {t.category_rule_id && <button className="block min-h-11 text-emerald-300" onClick={() => void openRule(t.category_rule_id)}>Set by rule: {titleFor(t.category_rule_id)}</button>}
          <span className="block text-xs text-slate-400">
            {t.category_rule_id ? "Rule" : source(t.category_provenance)}
          </span>
        </dd>
        <dt>Books</dt>
        <dd>
          {t.effective_business ? "Business" : "Personal"}
          {t.business_rule_id && <button className="block min-h-11 text-emerald-300" onClick={() => void openRule(t.business_rule_id)}>Set by rule: {titleFor(t.business_rule_id)}</button>}
          <span className="block text-xs text-slate-400">
            {t.business_rule_id ? "Rule" : source(t.business_provenance)} · account defaults to{" "}
            {t.is_business ? "Business" : "Personal"}
          </span>
        </dd>
      </dl>
      {t.flow?.startsWith("owner_") && (
        <p className="mb-4 text-sm text-slate-400">
          Matched owner movement, excluded from income and spending.
        </p>
      )}
      {t.review_rule && <p>{t.review_rule === "mark_reviewed" ? "Marked reviewed by rule" : "Flagged for review by rule"}: {titleFor(t.review_rule_id)}</p>}
      <button
        disabled={busy}
        onClick={() => save(() => patchReviewed(t.transaction_id, !t.reviewed_at))}
        className="mb-5 min-h-11 w-full rounded-lg bg-slate-800 px-3 text-sm text-slate-200"
      >
        {t.reviewed_at ? "Mark as needs review" : "Mark reviewed"}
      </button>
      <fieldset
        disabled={busy || !events.data}
        className="mb-5 space-y-3 border-t border-slate-700 pt-4"
      >
        <legend className="pr-2 font-medium">Event</legend>
        <div className="flex gap-2">
          <select
            aria-label="Transaction event"
            value={eventId}
            onChange={(e) => setEventId(e.target.value)}
            className={`${field} min-h-11 flex-1`}
          >
            <option value="">None</option>
            {events.data?.events.map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.emoji ? `${ev.emoji} ` : ""}
                {ev.name}
              </option>
            ))}
          </select>
          <button
            disabled={eventId === String(t.event_id ?? "")}
            onClick={() =>
              save(() =>
                setTransactionEvent(
                  t.transaction_id,
                  eventId ? Number(eventId) : null,
                ),
              )
            }
            className="min-h-11 shrink-0 rounded-lg bg-emerald-700 px-3 text-sm disabled:opacity-50"
          >
            Save
          </button>
        </div>
        {events.data?.events.length === 0 && (
          <p className="text-xs text-slate-400">
            Create an event (a trip, wedding…) under More → Events.
          </p>
        )}
      </fieldset>
      <fieldset
        disabled={busy}
        className="space-y-3 border-t border-slate-700 pt-4"
      >
        <legend className="pr-2 font-medium">Change category</legend>
        <label className="block text-sm">
          Category
          <select
            aria-label="Transaction category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className={`${field} mt-1`}
          >
            {categories.map((c) => (
              <option key={c.code} value={c.code}>
                {c.label}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={categoryMerchant}
            onChange={(e) => setCategoryMerchant(e.target.checked)}
          />
          Apply category to merchant
        </label>
        <div className="flex flex-wrap justify-end gap-2">
          <button
            onClick={() =>
              save(() =>
                patchCategory(t.transaction_id, category, categoryMerchant),
              )
            }
            className="rounded-lg bg-emerald-700 px-3 text-sm"
          >
            Save category
          </button>
          {t.category_override && (
            <button
              className="rounded-lg bg-slate-800 px-3 text-sm"
              onClick={() =>
                save(() => patchCategory(t.transaction_id, null, false))
              }
            >
              Clear category override
            </button>
          )}
        </div>
      </fieldset>
      <fieldset disabled={busy} className="mt-5 space-y-3 border-t border-slate-700 pt-4">
        <legend className="pr-2 font-medium">Counts as</legend>
        {t.flow_rule_id && <button className="min-h-11 text-emerald-300" onClick={() => void openRule(t.flow_rule_id)}>Set by rule: {titleFor(t.flow_rule_id)}</button>}
        <p className="text-sm text-slate-400">{t.flow_label} · {({auto: "Automatic", override: "Your choice", rule: t.flow_rule_id ? "Rule" : "Merchant rule"})[t.flow_source]}</p>
        <label className="block text-sm">Counts as
          <select aria-label="Counts as" value={flow} onChange={e => setFlow(e.target.value)} className={`${field} mt-1 min-h-11`}>
            <option value="">Automatic</option>
            {Object.entries(FLOW_LABELS).filter(([key]) => ["spending", "internal"].includes(key) || (t.amount < 0 ? ["income", "other_inflow"].includes(key) : t.amount > 0 && ["investment", "external_transfer_out"].includes(key))).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={flowMerchant} onChange={e => setFlowMerchant(e.target.checked)} />Apply to all {displayName(t.merchant_name || t.name)}</label>
        <button className="min-h-11 rounded-lg bg-emerald-700 px-3 text-sm" onClick={() => save(() => patchFlow(t.transaction_id, flow || null, flowMerchant))}>Save counts as</button>
      </fieldset>
      <fieldset
        disabled={busy}
        className="mt-5 space-y-3 border-t border-slate-700 pt-4"
      >
        <legend className="pr-2 font-medium">Business or personal</legend>
        <label className="block text-sm">
          Books
          <select
            aria-label="Transaction books"
            value={business}
            onChange={(e) => setBusiness(e.target.value)}
            className={`${field} mt-1`}
          >
            <option value="false">Personal</option>
            <option value="true">Business</option>
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={businessMerchant}
            onChange={(e) => setBusinessMerchant(e.target.checked)}
          />
          Apply books to merchant
        </label>
        <p className="text-xs text-slate-400">
          Personal views exclude business accounts and business transactions. A
          transaction override wins over a merchant rule.
        </p>
        <div className="flex flex-wrap justify-end gap-2">
          <button
            className="rounded-lg bg-slate-800 px-3 text-sm"
            onClick={() =>
              save(() =>
                patchBusiness(t.transaction_id, null, businessMerchant),
              )
            }
          >
            {businessMerchant
              ? "Clear merchant rule"
              : "Use account / merchant default"}
          </button>
          <button
            className="rounded-lg bg-emerald-700 px-3 text-sm"
            onClick={() =>
              save(() =>
                patchBusiness(
                  t.transaction_id,
                  business === "true",
                  businessMerchant,
                ),
              )
            }
          >
            Save books
          </button>
        </div>
      </fieldset>
      <button className="mt-5 min-h-11 rounded-lg bg-slate-800 px-4" onClick={() => void openRule()}>Make a rule</button>
      {busy && (
        <p role="status" className="mt-3 text-sm">
          Saving…
        </p>
      )}
      {error && (
        <p role="alert" className="mt-3 text-sm text-red-300">
          {error}
        </p>
      )}
    </Sheet>
  );
}
