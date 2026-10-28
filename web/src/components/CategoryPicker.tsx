import { displayName } from "../lib/display";
import { usePageError } from "./PageState";
import { useEffect, useState } from "react";
import { getCategories, patchCategory, Transaction } from "../lib/api";

export default function CategoryPicker({
  txn,
  onClose,
  onSaved,
}: {
  txn: Transaction;
  onClose: () => void;
  onSaved: () => void;
}) {
  const reportError = usePageError();
  const [categories, setCategories] = useState<{ code: string; label: string }[]>([]);
  const [selected, setSelected] = useState(txn.effective_category);
  const [applyToMerchant, setApplyToMerchant] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getCategories().then((r) => setCategories(r.categories)).catch(reportError);
  }, []);

  async function save(category: string | null) {
    setBusy(true);
    setError(null);
    try {
      await patchCategory(txn.transaction_id, category, applyToMerchant);
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-20 flex items-center justify-center bg-black/60 p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-sm rounded-xl border border-slate-700 bg-slate-900 p-5"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="mb-1 font-semibold">Categorize</h3>
        <p className="mb-4 truncate text-sm text-slate-400">
          {displayName(txn.merchant_name ?? txn.name)}
        </p>

        <select
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
          className="mb-3 w-full rounded-md border border-slate-700 bg-slate-800 px-2 py-1.5 text-base sm:text-sm"
        >
          {categories.map((c) => (
            <option key={c.code} value={c.code}>
              {c.label}
            </option>
          ))}
        </select>

        <label className="mb-4 flex items-center gap-2 text-sm text-slate-300">
          <input
            type="checkbox"
            checked={applyToMerchant}
            onChange={(e) => setApplyToMerchant(e.target.checked)}
          />
          Always use for this merchant
        </label>

        {error && <p className="mb-3 text-xs text-red-400">{error}</p>}

        <div className="flex justify-between gap-2">
          {txn.category_override && (
            <button
              onClick={() => save(null)}
              disabled={busy}
              className="rounded-md px-3 py-1.5 text-sm text-slate-400 hover:bg-slate-800"
            >
              Clear override
            </button>
          )}
          <div className="ml-auto flex gap-2">
            <button
              onClick={onClose}
              className="rounded-md px-3 py-1.5 text-sm text-slate-400 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              onClick={() => save(selected)}
              disabled={busy}
              className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              Save
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
