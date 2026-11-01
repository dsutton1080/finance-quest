import { useEffect, useState } from "react";
import {
  Account,
  Category,
  RuleDraft,
  RulePreview,
  FLOW_LABELS,
  createRule,
  updateRule,
  deleteRule,
  previewRule,
  getAllAccounts,
  getCategories,
  fmtUsd,
} from "../lib/api";
import Sheet from "./Sheet";
import { changeLabel } from "../lib/rules";

const input =
  "min-h-11 w-full min-w-0 rounded-lg border border-slate-700 bg-slate-800 px-3 text-base";
export default function RuleEditor({
  initial,
  lockedMerchant = false,
  onClose,
  onChanged,
}: {
  initial: RuleDraft;
  lockedMerchant?: boolean;
  onClose: () => void;
  onChanged: (batch: string) => void;
}) {
  const [draft, setDraft] = useState(initial);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [preview, setPreview] = useState<RulePreview | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [amount, setAmount] = useState(
    initial.amount_min == null && initial.amount_max == null
      ? "any"
      : initial.amount_min === initial.amount_max
        ? "exact"
        : "between",
  );
  const change = (patch: Partial<RuleDraft>) => {
    setPreview(null);
    setDraft((d) => ({ ...d, ...patch }));
  };
  useEffect(() => {
    getAllAccounts()
      .then((r) => setAccounts(r.accounts))
      .catch((e) => setError(String(e)));
    getCategories()
      .then((r) => setCategories(r.categories))
      .catch((e) => setError(String(e)));
  }, []);
  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      previewRule(draft)
        .then((p) => {
          if (active) {
            setPreview(p);
            setError("");
          }
        })
        .catch((e) => {
          if (active) {
            setPreview(null);
            setError(e instanceof Error ? e.message : String(e));
          }
        });
    }, 300);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [draft]);
  async function save(remove = false) {
    setBusy(true);
    try {
      const result =
        remove && draft.id
          ? await deleteRule(draft.id)
          : draft.id
            ? await updateRule(draft.id, draft)
            : await createRule(draft);
      onChanged(result.batch_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }
  return (
    <Sheet title={draft.id ? "Edit rule" : "New rule"} onClose={onClose}>
      <div className="space-y-4">
        <label className="block text-sm">
          Name (optional)
          <input
            className={input}
            value={draft.name ?? ""}
            onChange={(e) => change({ name: e.target.value })}
          />
        </label>
        <h3 className="font-semibold">Match</h3>
        <label className="block text-sm">
          Merchant
          <input
            className={input}
            readOnly={lockedMerchant}
            value={draft.merchant_normalized}
            onChange={(e) => change({ merchant_normalized: e.target.value })}
          />
        </label>
        <label className="block text-sm">
          Amount
          <select
            className={input}
            value={amount}
            onChange={(e) => {
              const v = e.target.value;
              setAmount(v);
              change(
                v === "exact"
                  ? { amount_max: draft.amount_min ?? null }
                  : v === "any"
                    ? { amount_min: null, amount_max: null }
                    : {},
              );
            }}
          >
            <option value="any">Any amount</option>
            <option value="exact">Exactly</option>
            <option value="between">Between</option>
          </select>
        </label>
        {amount !== "any" && (
          <label className="block text-sm">
            {amount === "exact" ? "Exact amount" : "Minimum amount"}
            <input
              className={input}
              type="number"
              min="0"
              step="0.01"
              value={draft.amount_min ?? ""}
              onChange={(e) => {
                const n = e.target.value === "" ? null : Number(e.target.value);
                change({
                  amount_min: n,
                  ...(amount === "exact" ? { amount_max: n } : {}),
                });
              }}
            />
          </label>
        )}
        {amount === "between" && (
          <label className="block text-sm">
            Maximum amount
            <input
              className={input}
              type="number"
              min="0"
              step="0.01"
              value={draft.amount_max ?? ""}
              onChange={(e) =>
                change({
                  amount_max:
                    e.target.value === "" ? null : Number(e.target.value),
                })
              }
            />
          </label>
        )}
        <fieldset>
          <legend className="text-sm">Direction</legend>
          <div className="flex gap-2">
            {([['out', 'Money out'], ['in', 'Money in'], ['', 'Either']] as const).map(([value, label]) => (
              <label key={value} className={`flex min-h-11 min-w-0 flex-1 items-center justify-center gap-1 rounded-lg border px-1 text-sm ${(draft.direction ?? '') === value ? 'border-emerald-400 bg-emerald-900' : 'border-slate-700 bg-slate-800'}`}>
                <input type="radio" name="rule-direction" checked={(draft.direction ?? '') === value} onChange={() => change({ direction: value || null, flow: null })} />{label}
              </label>
            ))}
          </div>
        </fieldset>
        <label className="block text-sm">
          Account
          <select
            className={input}
            value={draft.account_id ?? ""}
            onChange={(e) => change({ account_id: e.target.value || null })}
          >
            <option value="">Any account</option>
            {accounts.map((a) => (
              <option key={a.account_id} value={a.account_id}>
                {a.name}
                {a.mask ? ` ····${a.mask}` : ""}
              </option>
            ))}
          </select>
        </label>
        <h3 className="font-semibold">Then</h3>
        <label className="block text-sm">
          Category
          <select
            className={input}
            value={draft.category ?? ""}
            onChange={(e) => change({ category: e.target.value || null })}
          >
            <option value="">Don't change</option>
            {categories.map((c) => (
              <option key={c.code} value={c.code}>
                {c.label}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm">
          Counts as
          <select
            className={input}
            value={draft.flow ?? ""}
            onChange={(e) => change({ flow: e.target.value || null })}
          >
            <option value="">Don't change</option>
            {Object.entries(FLOW_LABELS)
              .filter(
                ([k]) =>
                  ["spending", "internal"].includes(k) ||
                  !draft.direction ||
                  (draft.direction === "in"
                    ? ["income", "other_inflow"].includes(k)
                    : ["investment", "external_transfer_out"].includes(k)),
              )
              .map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
          </select>
        </label>
        <label className="block text-sm">
          Business / Personal
          <select
            className={input}
            value={
              draft.is_business == null
                ? ""
                : String(Boolean(draft.is_business))
            }
            onChange={(e) =>
              change({
                is_business:
                  e.target.value === "" ? null : e.target.value === "true",
              })
            }
          >
            <option value="">Don't change</option>
            <option value="true">Business</option>
            <option value="false">Personal</option>
          </select>
        </label>
        <label className="block text-sm">
          Review
          <select
            className={input}
            value={draft.review ?? ""}
            onChange={(e) =>
              change({
                review: (e.target.value || null) as RuleDraft["review"],
              })
            }
          >
            <option value="">Don't change</option>
            <option value="mark_reviewed">Mark as reviewed</option>
            <option value="needs_review">Flag for review</option>
          </select>
        </label>
        <details className="text-sm">
          <summary className="flex min-h-11 cursor-pointer items-center text-slate-300">Advanced</summary>
          <label className="block text-sm">Priority
            <input className={input} type="number" step="1" value={draft.priority ?? 0} onChange={e => change({priority: Number(e.target.value)})} />
            <span className="mt-1 block text-xs text-slate-400">When rules overlap, the higher number wins.</span>
          </label>
        </details>
        {error && (
          <p role="alert" className="text-sm text-red-300">
            {error}
          </p>
        )}
        {preview && (
          <div aria-live="polite" className="space-y-2 text-sm">
            <p>
              Applies to {preview.match_count} past transaction
              {preview.match_count === 1 ? "" : "s"} (
              {fmtUsd(preview.total_abs)})
            </p>
            <p>
              {Object.entries({
                category: preview.changes.category,
                "counts as": preview.changes.flow,
                business: preview.changes.business,
                review: preview.changes.review,
              })
                .map(([label, count]) => `${count} ${label}`)
                .join(" · ")}
            </p>
            {preview.overridden_count > 0 && (
              <p>{preview.overridden_count} have manual edits that will win.</p>
            )}
            {preview.sample.slice(0, 5).map((s) => (
              <div
                key={s.transaction_id}
                className="border-t border-slate-700 py-2 break-words"
              >
                {new Date(`${s.date}T12:00:00`).toLocaleDateString("en-US", {
                  month: "short",
                  day: "numeric",
                })}{" "}
                · {s.merchant} · {fmtUsd(Math.abs(s.amount))}
                {(
                  [
                    "category",
                    "flow",
                    "effective_business",
                    "effectively_reviewed",
                  ] as const
                )
                  .filter((k) => s.before[k] !== s.after[k])
                  .map((k) => (
                    <p key={k}>
                      {
                        {
                          category: "Category",
                          flow: "Counts as",
                          effective_business: "Books",
                          effectively_reviewed: "Review",
                        }[k]
                      }
                      :{" "}
                      {changeLabel(
                        k,
                        s.before[k],
                        Object.fromEntries(
                          categories.map((c) => [c.code, c.label]),
                        ),
                      )}{" "}
                      →{" "}
                      {changeLabel(
                        k,
                        s.after[k],
                        Object.fromEntries(
                          categories.map((c) => [c.code, c.label]),
                        ),
                      )}
                    </p>
                  ))}
              </div>
            ))}
          </div>
        )}
        <div className="flex gap-2">
          {draft.id && (
            <button
              className="min-h-11 rounded-lg bg-red-800 px-4"
              disabled={busy}
              onClick={() => {
                if (window.confirm("Delete this rule?")) void save(true);
              }}
            >
              Delete rule
            </button>
          )}
          <button
            className="ml-auto min-h-11 rounded-lg bg-emerald-700 px-4"
            disabled={busy || !!error || !preview}
            onClick={() => void save()}
          >
            Save rule
          </button>
        </div>
      </div>
    </Sheet>
  );
}
