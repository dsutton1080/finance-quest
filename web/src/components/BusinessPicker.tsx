import { displayName } from "../lib/display";
import { useState } from "react";
import { patchBusiness, Transaction } from "../lib/api";

export default function BusinessPicker({ txn, onClose, onSaved }: { txn: Transaction; onClose: () => void; onSaved: () => void }) {
  const [selected, setSelected] = useState(String(txn.effective_business));
  const [merchant, setMerchant] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save(clear = false) {
    setBusy(true); setError(null);
    try { await patchBusiness(txn.transaction_id, clear ? null : selected === "true", merchant); onSaved(); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false); }
  }
  return <div className="fixed inset-0 z-30 flex items-center justify-center bg-black/60 p-4" onClick={onClose}>
    <div role="dialog" aria-modal="true" aria-labelledby="businessPickerTitle" className="w-full max-w-sm rounded-xl border border-slate-700 bg-slate-900 p-5" onClick={(e) => e.stopPropagation()}>
      <h3 id="businessPickerTitle" className="font-semibold">Business or personal</h3><p className="my-2 truncate text-sm text-slate-400">{displayName(txn.merchant_name || txn.name)}</p>
      <select aria-label="Transaction books" value={selected} onChange={(e) => setSelected(e.target.value)} className="w-full rounded-md border border-slate-700 bg-slate-800 px-2 py-2 text-base sm:text-sm"><option value="true">Business</option><option value="false">Personal</option></select>
      <label className="my-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={merchant} onChange={(e) => setMerchant(e.target.checked)} />Apply to merchant (always use this)</label>
      <p className="mb-3 text-xs text-slate-400">Current source: {txn.business_provenance}. A transaction override wins over merchant rules and the account default. Personal views exclude business accounts.</p>
      {txn.flow?.startsWith("owner_") && <p className="mb-3 text-xs text-amber-300">This is a matched owner movement. It appears only in Business and is excluded from profit and personal spending.</p>}
      {error && <p role="alert" className="mb-3 text-sm text-red-400">{error}</p>}
      <div className="flex flex-wrap justify-end gap-2 text-sm"><button disabled={busy} onClick={() => save(true)} className="rounded-md px-2 py-2 text-slate-400">{merchant ? "Clear merchant rule" : "Use default"}</button><button onClick={onClose} className="rounded-md px-2 py-2">Cancel</button><button disabled={busy} onClick={() => save()} className="rounded-md bg-emerald-600 px-3 py-2">Save</button></div>
    </div>
  </div>;
}
