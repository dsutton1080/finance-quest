import { useEffect, useState } from "react";
import { deleteFlowRule, FLOW_LABELS, FlowRule, getFlowRules, putFlowRule } from "../lib/api";
import { displayName } from "../lib/display";
import Sheet from "./Sheet";

export default function FlowRules() {
  const [rules, setRules] = useState<FlowRule[] | null>(null);
  const [deleting, setDeleting] = useState<FlowRule | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() { try { setRules(await getFlowRules()); setError(""); } catch (e) { setError(String(e)); } }
  useEffect(() => { void load(); }, []);
  async function change(action: () => Promise<unknown>) { setBusy(true); try { await action(); setDeleting(null); await load(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); } }
  return <div className="settings-panel space-y-4">
    {error && <p role="alert" className="text-sm text-red-300">{error}</p>}
    {!rules ? <p>Loading…</p> : rules.length === 0 ? <p className="text-sm text-slate-400">No counts-as rules yet.</p> : rules.map(rule => <div key={rule.merchant_normalized} className="space-y-2 border-b border-slate-800 pb-4">
      <p className="break-words font-medium">{displayName(rule.merchant_normalized)}</p>
      <div className="flex gap-2"><select aria-label={`Counts as for ${rule.merchant_normalized}`} disabled={busy} value={rule.flow} onChange={e => void change(() => putFlowRule(rule.merchant_normalized, e.target.value))} className="min-h-11 min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-800 px-3 text-base">{Object.entries(FLOW_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><button disabled={busy} onClick={() => setDeleting(rule)} className="min-h-11 rounded-lg bg-slate-800 px-3 text-sm">Delete</button></div>
    </div>)}
    {deleting && <Sheet title="Delete counts-as rule?" onClose={() => setDeleting(null)}><p className="mb-4 text-sm">Delete the rule for {displayName(deleting.merchant_normalized)}?</p><div className="flex justify-end gap-2"><button className="min-h-11 px-3" onClick={() => setDeleting(null)}>Cancel</button><button disabled={busy} className="min-h-11 rounded-lg bg-red-700 px-3" onClick={() => void change(() => deleteFlowRule(deleting.merchant_normalized))}>Delete rule</button></div></Sheet>}
  </div>;
}
