import { useEffect, useState } from 'react';
import { deleteFact, Fact, Facts, getFacts, saveFact } from '../lib/api';
import Sheet from './Sheet';
import { SettingsPanel, buttonClass } from './SettingsUI';

export default function HouseholdFacts() {
  const [data, setData] = useState<Facts | null>(null);
  const [text, setText] = useState('');
  const [person, setPerson] = useState('');
  const [editing, setEditing] = useState<string | undefined>();
  const [deleting, setDeleting] = useState<Fact | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function load() { try { setData(await getFacts()); } catch { setError('Could not load facts.'); } }
  useEffect(() => { void load(); }, []);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try { await saveFact({person_id: person ? Number(person) : null, text}, editing); setText(''); setPerson(''); setEditing(undefined); await load(); }
    catch { setError('Could not save fact. Please try again.'); } finally { setBusy(false); }
  }
  async function remove() {
    if (!deleting) return; setBusy(true); setError('');
    try { await deleteFact(deleting.fact_id); setDeleting(null); await load(); }
    catch { setError('Could not delete fact. Please try again.'); } finally { setBusy(false); }
  }
  return <SettingsPanel>
    {error && <p role="alert" className="text-red-400">{error}</p>}
    {!data ? <p>Loading facts…</p> : <>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm">About<select className="mt-1 block w-full rounded bg-slate-800 p-2" value={person} onChange={e => setPerson(e.target.value)}>{data.groups.map(g => <option key={g.name} value={g.person_id ?? ''}>{g.name}</option>)}</select></label>
        <label className="block text-sm">Fact<textarea required maxLength={500} className="mt-1 block w-full rounded bg-slate-800 p-2" value={text} onChange={e => setText(e.target.value)} /></label>
        <button disabled={busy} className={buttonClass}>{editing ? 'Save fact' : 'Add fact'}</button>{editing && <button type="button" className={`${buttonClass} ml-2`} onClick={() => {setEditing(undefined); setText('');}}>Cancel edit</button>}
      </form>
      {data.groups.map(g => <section key={g.name} className="mt-5"><h3 className="font-medium">{g.name}</h3><ul>{g.facts.map(f => <li key={f.fact_id} className="border-b border-slate-700 py-3"><p className="whitespace-pre-wrap break-words text-sm">{f.text}</p><div className="mt-2 flex gap-2"><button className={buttonClass} onClick={() => {setEditing(f.fact_id); setText(f.text); setPerson(f.person_id?.toString() ?? '');}}>Edit</button><button className={buttonClass} onClick={() => setDeleting(f)}>Delete</button></div></li>)}</ul></section>)}
      {data.legacy_notes && <section className="mt-5"><h3 className="font-medium">From notes file</h3><pre className="mt-2 whitespace-pre-wrap break-words text-sm text-slate-300">{data.legacy_notes}</pre></section>}
    </>}
    {deleting && <Sheet title="Delete this fact?" onClose={() => setDeleting(null)}><p className="break-words">{deleting.text}</p><div className="mt-4 flex gap-2"><button className={buttonClass} onClick={() => setDeleting(null)}>Cancel</button><button disabled={busy} className={buttonClass} onClick={() => void remove()}>Delete fact</button></div></Sheet>}
  </SettingsPanel>;
}
