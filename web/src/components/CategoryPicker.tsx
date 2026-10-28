import { displayName } from "../lib/display";
import { usePageError } from "./PageState";
import Sheet from "./Sheet";
import { useEffect, useState } from "react";
import { getCategories, patchCategory, Transaction } from "../lib/api";
import type { Category } from "../lib/api";

export default function CategoryPicker({
  txn,
  onClose,
  onSaved,
  categories: suppliedCategories,
}: {
  txn: Transaction;
  onClose: () => void;
  onSaved: () => void;
  categories?: Category[];
}) {
  const reportError = usePageError();
  const [loadedCategories, setLoadedCategories] = useState<{ code: string; label: string }[]>([]);
  const categories = suppliedCategories ?? loadedCategories;
  const [selected, setSelected] = useState(txn.effective_category);
  const [applyToMerchant, setApplyToMerchant] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!suppliedCategories) getCategories().then((r) => setLoadedCategories(r.categories)).catch(reportError);
  }, [suppliedCategories, reportError]);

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
    <Sheet title="Categorize" onClose={onClose}>
      <div>
        <p className="mb-4 truncate text-sm text-slate-400">
          {displayName(txn.merchant_name ?? txn.name)}
        </p>

        <select
          value={selected}
          onChange={(e) => setSelected(e.target.value)}
          aria-label="Transaction category"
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
              disabled={busy || (selected === txn.effective_category && !applyToMerchant)}
              className="rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              Save
            </button>
          </div>
        </div>
      </div>
    </Sheet>
  );
}
