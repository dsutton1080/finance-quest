import { useEffect, useState } from "react";
import {
  Account,
  Category,
  getAllAccounts,
  getCategories,
  listRules,
  RuleDraft,
  undoChange,
} from "../lib/api";
import { actionsSummary, conditionsSummary, ruleTitle } from "../lib/rules";
import RuleEditor from "./RuleEditor";

export default function Rules() {
  const [rules, setRules] = useState<
    Awaited<ReturnType<typeof listRules>>["rules"]
  >([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [editing, setEditing] = useState<RuleDraft | null>(null);
  const [batch, setBatch] = useState("");
  const [error, setError] = useState("");
  const load = () =>
    listRules()
      .then((r) => setRules(r.rules))
      .catch((e) => setError(String(e)));
  useEffect(() => {
    void load();
    void getAllAccounts()
      .then((r) => setAccounts(r.accounts))
      .catch((e) => setError(String(e)));
    void getCategories()
      .then((r) => setCategories(r.categories))
      .catch((e) => setError(String(e)));
  }, []);
  const labels = Object.fromEntries(categories.map((c) => [c.code, c.label]));
  return (
    <div className="settings-panel space-y-4">
      {error && <p role="alert">{error}</p>}
      {batch && (
        <p role="status">
          Rule saved.{" "}
          <button
            className="min-h-11 text-emerald-300"
            onClick={() =>
              void undoChange(batch)
                .then(() => {
                  setBatch("");
                  return load();
                })
                .catch((e) => setError(String(e)))
            }
          >
            Undo
          </button>
        </p>
      )}
      <button
        className="min-h-11 rounded-lg bg-emerald-700 px-4"
        onClick={() => setEditing({ merchant_normalized: "" })}
      >
        New rule
      </button>
      {!rules.length && (
        <p>
          Rules update matching transactions automatically, past and future.
          Create one from any transaction with Make a rule.
        </p>
      )}
      {rules.map((r) => (
        <button
          key={r.id}
          className="block min-h-11 w-full rounded-lg border border-slate-700 p-4 text-left"
          onClick={() => setEditing(r)}
        >
          <strong>{ruleTitle(r)}</strong>
          <span className="block text-sm text-slate-300">
            {conditionsSummary(r, accounts)}
          </span>
          <span className="block text-sm text-slate-300">
            {actionsSummary(r, labels)}
          </span>
          <span className="block text-sm text-slate-400">
            Matches {r.match_count}
            {r.last_matched_date &&
              ` · last ${new Date(`${r.last_matched_date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" })}`}
          </span>
        </button>
      ))}
      {editing && (
        <RuleEditor
          initial={editing}
          onClose={() => setEditing(null)}
          onChanged={(b) => {
            setEditing(null);
            setBatch(b);
            void load();
          }}
        />
      )}
    </div>
  );
}
