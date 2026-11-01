import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Category, CleanupItem, fmtUsd, getAllTransactions, getCategories, getCleanup, getHealth, getSuggestions, Health, patchBusiness, patchCategory, patchReviewed, putFlowRule, RuleSuggestion, Transaction } from '../lib/api';
import { Owner, usePeople } from '../lib/people';
import TransactionDetail from '../components/TransactionDetail';
import RuleEditor from '../components/RuleEditor';
import { ruleDraft, RuleDraft, undoChange } from '../lib/api';
import { displayName } from '../lib/display';

const reasons: Record<string,string> = {rule_flagged: "Flagged by your rules",other_inflow:"Money came in but we couldn't tell if it's income or a transfer", unmatched_transfer:'Looks like a transfer but no matching account movement', external_transfer_out:"Money left to an account we don't track", peer_payment:'Payment to a person — what was it for?', uncategorized:'This transaction needs a category', large_unreviewed:'Large purchase not yet reviewed'};
const currentMonth = () => new Date().toLocaleDateString('en-CA', {year:'numeric',month:'2-digit'});
export default function Cleanup() {
  const {view} = usePeople();
  const [params,setParams] = useSearchParams();
  const requested = params.get('month') || '';
  const month = /^\d{4}-(0[1-9]|1[0-2])$/.test(requested) ? requested : currentMonth();
  const monthName = new Date(`${month}-01T12:00:00`).toLocaleDateString('en-US',{month:'long',year:'numeric'});
  const [items,setItems] = useState<CleanupItem[] | null>(null), [index,setIndex] = useState(0), [health,setHealth] = useState<Health | null>(null);
  const [suggestions,setSuggestions] = useState<RuleSuggestion[]>([]), [showRules,setShowRules] = useState(false), [detail,setDetail] = useState<Transaction | null>(null), [categories,setCategories] = useState<Category[]>([]), [error,setError] = useState(''), [busy,setBusy] = useState(false);
  const [rule, setRule] = useState<RuleDraft | null>(null);
  const [ruleBatch,setRuleBatch] = useState('');
  const [skipped,setSkipped] = useState<CleanupItem[]>([]);
  const [cardTransaction,setCardTransaction] = useState<Transaction | null>(null);
  const touch = useRef<number | null>(null);
  useEffect(() => { let active=true; setItems(null); setIndex(0); setSkipped([]); setShowRules(false); setError(''); Promise.all([getCleanup(month,view),getHealth(month,view),getCategories(view)]).then(([q,h,c]) => {if(active){setItems(q.items);setHealth(h);setCategories(c.categories);}}).catch(e => {if(active)setError(e.message)}); return () => {active=false}; },[month,view]);
  const item = items?.[index];
  useEffect(() => {
    let active = true;
    setCardTransaction(null);
    if (item) getAllTransactions({start:item.date,end:item.date,person:view}).then(rows => {
      if (active) setCardTransaction(rows.transactions.find(t => t.transaction_id === item.transaction_id) || null);
    }).catch(() => {});
    return () => { active = false; };
  }, [item, view]);
  async function advance(review:boolean) { if (!item || busy) return; setBusy(true); setError(''); try { if(review) await patchReviewed(item.transaction_id,true); else setSkipped(n=>[...n,item]); const next=index+1; setIndex(next); const h=await getHealth(month,view); setHealth(h); if(next%5===0 || next===items?.length) {const s=await getSuggestions(view); const supported=s.suggestions.filter(x=>x.kind==='flow_rule'); if(supported.length){setSuggestions(supported);setShowRules(true)}} } catch(e) {setError(e instanceof Error ? e.message : String(e))} finally {setBusy(false)} }
  async function fix() {if (!item) return; setBusy(true); try { const rows=await getAllTransactions({start:item.date,end:item.date,person:view}); const t=rows.transactions.find(t=>t.transaction_id===item.transaction_id); if(t)setDetail(t); else setError('Transaction could not be found.'); } catch(e){setError(String(e))} finally{setBusy(false)} }
  async function createRule(s:RuleSuggestion) {setBusy(true); try {if(s.kind==='flow_rule') await putFlowRule(s.key,String(s.value)); else {const rows=await getAllTransactions({search:s.merchant,person:view}); const t=rows.transactions.find(t => (t.merchant_name || t.name).toLowerCase()===s.merchant.toLowerCase()); if(!t) throw new Error('Could not find a transaction for this merchant'); if(s.kind==='merchant_rule') await patchCategory(t.transaction_id,String(s.value),true); else await patchBusiness(t.transaction_id,Boolean(s.value),true); } setSuggestions(a=>a.filter(x=>x!==s));} catch(e){setError(String(e))} finally{setBusy(false)} }
  function shift(n:number) {const d=new Date(`${month}-01T12:00:00`); d.setMonth(d.getMonth()+n); setParams({month:`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`});}
  return <div className="mx-auto max-w-xl space-y-4"><header><h1 className="text-2xl font-bold">Clean up {monthName}</h1><div className="mt-3 flex items-center justify-between gap-2"><button className="min-h-11 rounded bg-slate-800 px-3" onClick={()=>shift(-1)} aria-label="Previous month">←</button><span>Score: {health?.score ?? '…'} · {items?.length ? `${Math.min(index+1,items.length)} of ${items.length}` : '0 of 0'}{items?.length === 200 && ' · Showing first 200'}</span><button className="min-h-11 rounded bg-slate-800 px-3" onClick={()=>shift(1)} aria-label="Next month">→</button></div></header>
  {ruleBatch && <p role="status">Rule saved. <button className="min-h-11 text-emerald-300" onClick={() => void undoChange(ruleBatch).then(() => {setRuleBatch(''); return getCleanup(month, view)}).then(q => {setItems(q.items); setIndex(0)}).catch(e => setError(String(e)))}>Undo</button></p>}
  {error && <p role="alert" className="text-red-300">{error}</p>}
  {showRules ? <section className="dash-card space-y-3"><h2 className="text-xl font-semibold">Make it a rule?</h2>{suggestions.map(s=><div key={`${s.kind}-${s.key}`} className="border-t border-slate-700 pt-3"><p className="font-semibold">{s.merchant} · {s.label}</p><p className="text-sm text-slate-300">Would also change {s.other_txns_affected.count} transactions ({fmtUsd(s.other_txns_affected.abs)})</p><button disabled={busy} className="mt-2 min-h-11 rounded bg-emerald-700 px-3" onClick={()=>createRule(s)}>Create rule</button></div>)}<button className="min-h-11 rounded bg-slate-800 px-3" onClick={()=>setShowRules(false)}>Not now</button></section> : item ? <section className="dash-card space-y-3" onTouchStart={e=>{touch.current=e.touches[0].clientX}} onTouchEnd={e=>{if(touch.current!==null){const dx=e.changedTouches[0].clientX-touch.current; if(Math.abs(dx)>80) void advance(dx>0); touch.current=null}}}><h2 className="break-words text-xl font-semibold">{displayName(item.merchant)}</h2><p className="text-2xl font-semibold">{fmtUsd(item.amount)}</p><p className="text-sm text-slate-300">{item.date}{cardTransaction && <> · {displayName(cardTransaction.account_name)} · <Owner id={cardTransaction.person_id} /></>}</p><p>{reasons[item.reason] || 'Not reviewed yet'}</p><p className="text-sm text-slate-300">Category: {item.category.label} · Counts as: {item.flow_label} · {item.effective_business ? 'Business' : 'Personal'}</p><div className="flex flex-wrap gap-2"><button disabled={busy} className="min-h-11 rounded bg-emerald-700 px-4" onClick={()=>advance(true)}>Looks right</button><button disabled={busy} className="min-h-11 rounded bg-slate-700 px-4" onClick={fix}>Fix</button><button disabled={busy} className="min-h-11 rounded bg-slate-800 px-4" onClick={()=>advance(false)}>Skip</button><button className="min-h-11 rounded bg-slate-800 px-4" onClick={() => void ruleDraft(item.transaction_id).then(setRule).catch(e => setError(String(e)))}>Make a rule for similar</button></div></section> : items && <section className="dash-card"><h2 className="text-xl font-semibold">{skipped.length ? `All caught up — ${skipped.length} skipped` : `All caught up for ${monthName}`}</h2><p className="my-2">Score: {health?.score}</p>{items.length === 200 && <p className="my-2 text-sm text-slate-300">Showing first 200. More transactions may be waiting in the queue.</p>}{skipped.length > 0 && <button className="my-2 mr-3 min-h-11 rounded bg-slate-700 px-3" onClick={()=>{setItems(skipped);setSkipped([]);setIndex(0)}}>Review skipped</button>}<Link className="text-emerald-300 underline" to="/settings?section=changes">Undo anything</Link></section>}
  <Link className="inline-block min-h-11 py-3 text-emerald-300 underline" to={`/ask?q=${encodeURIComponent(`Help me clean up ${monthName}`)}`}>Ask the assistant</Link>
  {rule && <RuleEditor initial={rule} lockedMerchant onClose={() => setRule(null)} onChanged={(batch) => { setRuleBatch(batch); setRule(null); void Promise.all([getCleanup(month, view), getHealth(month, view)]).then(([q, h]) => { setItems(q.items); setHealth(h); setIndex(0); }).catch(e => setError(String(e))); }} />}
  {detail && <TransactionDetail txn={detail} categories={categories} onClose={()=>setDetail(null)} onRuleSaved={batch=>{setRuleBatch(batch); setDetail(null); void advance(true)}} onSaved={()=>{setDetail(null); void advance(true)}} />}</div>;
}
