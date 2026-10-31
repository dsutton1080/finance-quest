import { useEffect, useState } from "react";
import { ApiError, ChangeBatch, getChanges, undoChange } from "../lib/api";
import Sheet from "./Sheet";
import { SettingsPanel, buttonClass } from "./SettingsUI";

function relativeTime(value: string) {
  const date = new Date(value.endsWith("Z") || /[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`);
  const seconds = Math.max(0, (Date.now() - date.getTime()) / 1000);
  if (!Number.isFinite(seconds)) return value;
  if (seconds < 60) return "Just now";
  const [amount, unit] = seconds < 3600 ? [seconds / 60, "minute"] : seconds < 86400 ? [seconds / 3600, "hour"] : [seconds / 86400, "day"];
  const n = Math.floor(amount as number);
  return `${n} ${unit}${n === 1 ? "" : "s"} ago`;
}

export default function RecentChanges() {
  const [batches, setBatches] = useState<ChangeBatch[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [conflicts, setConflicts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState<ChangeBatch | null>(null);
  async function load(before?: string) {
    setLoading(true); setError("");
    try {
      const page = await getChanges(20, before);
      setBatches(current => before ? [...current, ...page.batches] : page.batches);
      setCursor(page.next_cursor);
    } catch { setError("Could not load recent changes. Please try again."); }
    finally { setLoading(false); }
  }
  useEffect(() => { void load(); }, []);
  async function reverse(batch: ChangeBatch) {
    setConfirming(null);
    setBusy(true);
    try { await undoChange(batch.batch_id); setConflicts({}); await load(); }
    catch (e) { setConflicts(current => ({ ...current, [batch.batch_id]: e instanceof ApiError && e.status === 409 ? "Changed again since — undo the newer change first." : "Could not update this change. Please try again." })); }
    finally { setBusy(false); }
  }
  return <SettingsPanel>
    {error && <p role="alert" className="text-sm text-red-400">{error} <button onClick={() => void load()} className="underline">Retry</button></p>}
    {!loading && !error && batches.length === 0 && <p className="text-sm text-slate-400">No recent changes yet.</p>}
    <ul className="divide-y divide-slate-700">
      {batches.map(batch => <li key={batch.batch_id} data-testid="change-batch" data-batch-id={batch.batch_id} className="py-4 first:pt-0">
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400"><span className="rounded-full bg-slate-700 px-2 py-1 text-slate-100">{batch.actor === "agent" ? "Assistant" : "You"}</span><time dateTime={batch.created_at}>{relativeTime(batch.created_at)}</time>{batch.undone && <span>Undone</span>}</div>
        <ul className="mt-2 space-y-1 text-sm">{batch.items.slice(0, 2).map((item, i) => <li key={i}>{item.summary}</li>)}</ul>
        {batch.items.length > 2 && <details className="mt-1 text-sm"><summary className="cursor-pointer text-emerald-400">{batch.items.length - 2} more</summary><ul>{batch.items.slice(2).map((item, i) => <li key={i}>{item.summary}</li>)}</ul></details>}
        {!batch.undone && <button disabled={busy} className={`${buttonClass} mt-2`} onClick={() => setConfirming(batch)}>{batch.source === "undo" ? "Redo" : "Undo"}</button>}
        {conflicts[batch.batch_id] && <p role="alert" className="mt-2 text-sm text-amber-400">{conflicts[batch.batch_id]}</p>}
      </li>)}
    </ul>
    {loading && <p className="text-sm text-slate-400">Loading changes…</p>}
    {cursor && !loading && <button className={`${buttonClass} mt-3`} onClick={() => void load(cursor)}>Load more</button>}
    {confirming && <Sheet title={`${confirming.source === "undo" ? "Redo" : "Undo"} this change?`} onClose={() => setConfirming(null)}>
      <p className="text-sm text-slate-300">{confirming.items[0]?.summary}</p>
      <div className="mt-4 flex justify-end gap-2">
        <button className={buttonClass} onClick={() => setConfirming(null)}>Cancel</button>
        <button className={buttonClass} onClick={() => void reverse(confirming)}>{confirming.source === "undo" ? "Redo" : "Undo"}</button>
      </div>
    </Sheet>}
  </SettingsPanel>;
}
