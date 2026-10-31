import Sheet from "../components/Sheet";
import { installAskViewport } from "../lib/askViewport";
import { formatMoney, maskMoneyText } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import Icon from "../components/Icon";
import { EmptyState } from "../components/PageState";
import { usePageError } from "../components/PageState";
import {
  FormEvent,
  KeyboardEvent,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  BUSINESS,
  Proposal, proposalAction, ApiError,
  ChatMessage,
  ChatSummary,
  deleteConversation,
  getConversation,
  getConversations,
  streamChat,
} from "../lib/api";
import { Owner, usePeople } from "../lib/people";

// Chat with the local Qwen finance agent — the same agent, prompt and
// read-only tools as `opencode --agent finance`. One model slot on the
// server, so a question asked while another is running waits its turn.

type Turn = ChatMessage & {
  pending?: boolean;
  status?: string;
  error?: string;
};

const TOOL_LABELS: Record<string, string> = {
  business_profit_and_loss: "business profit & loss",
  financial_snapshot: "balances & overview",
  investing_and_saving: "investing & saving",
  cashflow: "monthly cashflow",
  spending_by_category: "spending by category",
  search_transactions: "transactions",
  recurring_bills: "recurring bills",
  budget_status: "budgets",
  recent_activity: "recent email activity",
  affordability_check: "affordability",
};

function toolLabel(name: string, args?: Record<string, unknown>) {
  const who = typeof args?.person === "string" ? ` (${args.person})` : "";
  return (TOOL_LABELS[name] ?? name.replaceAll("_", " ")) + who;
}

export default function Ask() {
  useBalanceVisibility();
  const reportError = usePageError();
  const { me, view, person, people } = usePeople();
  const [convs, setConvs] = useState<ChatSummary[]>([]);
  const [convId, setConvId] = useState<number | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [input, setInput] = useState(() => new URLSearchParams(window.location.search).get("q") || "");
  const [busy, setBusy] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const nearBottom = useRef(true);
  const [showLatest, setShowLatest] = useState(false);
  const alive = useRef(true);
  const openRequest = useRef(0);
  function latest() {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
    nearBottom.current = true;
    setShowLatest(false);
  }
  useEffect(() => {
    const node = textareaRef.current;
    if (node) {
      node.style.height = "auto";
      node.style.height = `${Math.min(node.scrollHeight, 144)}px`;
    }
  }, [input]);
  useEffect(installAskViewport, []);
  useEffect(() => {
    let frame = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (nearBottom.current) latest();
      });
    });
    if (scrollRef.current) observer.observe(scrollRef.current);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, []);

  const viewName =
    view === BUSINESS
      ? "the business"
      : view === null
        ? "us"
        : (person(view)?.name ?? "me");
  const loadConvs = useCallback(() => {
    getConversations()
      .then((r) => {
        if (alive.current) setConvs(r.conversations);
      })
      .catch((e) => {
        if (alive.current) reportError(e);
      });
  }, []);
  useEffect(loadConvs, [loadConvs]);
  useEffect(() => {
    if (nearBottom.current) latest();
  }, [turns]);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      openRequest.current++;
      abortRef.current?.abort();
    };
  }, []);

  async function open(id: number) {
    if (busy) return;
    setShowHistory(false);
    const request = ++openRequest.current;
    try {
      const c = await getConversation(id);
      if (!alive.current || request !== openRequest.current) return;
      nearBottom.current = true;
      setConvId(id);
      setTurns(c.messages);
      setProposals(c.proposals);
    } catch (e) {
      if (alive.current && request === openRequest.current) reportError(e);
    }
  }

  function newChat() {
    if (busy) return;
    openRequest.current++;
    nearBottom.current = true;
    setShowLatest(false);
    setConvId(null);
    setTurns([]);
    setProposals([]);
    setShowHistory(false);
  }

  async function remove(id: number) {
    if (!window.confirm("Delete this conversation?")) return;
    await deleteConversation(id);
    if (id === convId) newChat();
    loadConvs();
  }

  async function send(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    openRequest.current++;
    nearBottom.current = true;
    setShowLatest(false);
    setInput("");
    setBusy(true);
    setTurns((t) => [
      ...t,
      { role: "user", content: message, tools: [] },
      {
        role: "assistant",
        content: "",
        tools: [],
        pending: true,
        status: "Waiting for the model…",
      },
    ]);
    const patch = (fn: (t: Turn) => Turn) =>
      setTurns((all) => all.map((t, i) => (i === all.length - 1 ? fn(t) : t)));
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      await streamChat(
        {
          message,
          conversation_id: convId,
          asker_id: me,
          view_person_id: view === BUSINESS ? null : view,
          books: view === BUSINESS ? "business" : "personal",
        },
        (e) => {
          if (e.event === "meta") setConvId(e.data.conversation_id);
          else if (e.event === "status")
            patch((t) => ({ ...t, status: e.data.text }));
          else if (e.event === "tool")
            patch((t) => ({
              ...t,
              tools: [...t.tools, e.data.name],
              status: `Looking up ${toolLabel(e.data.name, e.data.args)}…`,
            }));
          else if (e.event === "proposal") {
            setProposals((p) => [...p, e.data]);
            patch((t) => ({ ...t, tool_call_ids: [...(t.tool_call_ids ?? []), e.data.tool_call_id] }));
          }
          else if (e.event === "delta")
            patch((t) => ({
              ...t,
              content: t.content + e.data.text,
              status: undefined,
            }));
          else if (e.event === "error")
            patch((t) => ({ ...t, error: e.data.message }));
        },
        ctrl.signal,
      );
    } catch (err) {
      if (!ctrl.signal.aborted)
        patch((t) => ({
          ...t,
          error: err instanceof Error ? err.message : String(err),
        }));
    } finally {
      patch((t) => ({ ...t, pending: false, status: undefined }));
      setBusy(false);
      abortRef.current = null;
      loadConvs();
    }
  }

  async function act(path: string, id?: number) {
    setActionBusy(true); setActionError("");
    try {
      const result = await proposalAction(path);
      const results = result.results ?? [result];
      setProposals((all) => all.map((p) => {
        const r = results.find((x: any) => x.id === p.id);
        if (path.includes("/undo") && p.id === id) return { ...p, undone: true };
        return r ? { ...p, ...r } : p;
      }));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && id != null && path.endsWith("/apply"))
        setProposals((all) => all.map((p) => p.id === id ? { ...p, status: "stale" } : p));
      else setActionError(e instanceof Error ? e.message : String(e));
    } finally { setActionBusy(false); }
  }
  function impact(p: Proposal) {
    const x = p.impact;
    const parts = [];
    const count = x.txn_count ?? x.affected?.count ?? x.count;
    const amount = x.total_amount ?? x.affected?.amount ?? x.amount;
    if (count != null) parts.push(`${count} ${count === 1 ? "transaction" : "transactions"}`);
    if (amount != null) parts.push(formatMoney(Number(amount)));
    if (x.currently_differ != null) parts.push(`${x.currently_differ} changing`);
    if (x.already_reviewed != null) parts.push(`${x.already_reviewed} already reviewed`);
    if (p.kind === "fact") parts.push("Save to household facts");
    if (x.category_after) parts.push(`${Object.keys(x.by_category_before ?? x.categories_before ?? {}).join(", ") || "Category"} → ${x.category_after}`);
    if (x.other_transactions_affected?.count) parts.push(`also changes ${x.other_transactions_affected.count} other ${(x.merchant_keys ?? []).join(", ")} transactions`);
    return parts.join(" · ");
  }
  function onSubmit(e: FormEvent) {
    e.preventDefault();
    send(input);
  }
  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send(input);
    }
  }

  const other = people.find((p) => p.id !== me)?.name ?? "my partner";
  const suggestions =
    view === BUSINESS
      ? [
          "Show business profit and loss this month",
          "What are our business expenses by category this year?",
          "Show owner draws and contributions this year",
        ]
      : view === null
        ? [
            "How are we doing this month?",
            "What recurring bills do we have, and whose are they?",
            "Compare our spending by category last month",
            "Can we afford a $3,000 trip in the spring?",
          ]
        : [
            `How is ${viewName} doing this month?`,
            `Show all of ${viewName}'s spending by category this month`,
            `What subscriptions does ${viewName} pay for?`,
            `Can ${view === me ? "I" : viewName} afford a $900 phone?`,
          ];

  const history = (
    <>
      <button
        onClick={newChat}
        disabled={busy}
        className="mb-3 w-full rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
      >
        + New chat
      </button>
      {convs.length === 0 ? (
        <EmptyState>No conversations yet.</EmptyState>
      ) : (
        <ul className="max-h-[60vh] space-y-1 overflow-y-auto text-sm">
          {convs.map((c) => (
            <li
              key={c.id}
              className={`group flex items-center gap-1 rounded-md ${c.id === convId ? "bg-slate-800" : "hover:bg-slate-800/60"}`}
            >
              <button
                onClick={() => open(c.id)}
                className="min-w-0 flex-1 px-2 py-1.5 text-left"
              >
                <span className="block truncate">{maskMoneyText(c.title)}</span>
                <Owner id={c.person_id} />
              </button>
              <button
                onClick={() => remove(c.id)}
                aria-label={`Delete “${maskMoneyText(c.title)}”`}
                className="px-2 text-xs text-slate-500 hover:text-red-300"
              >
                <Icon name="close" className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );

  return (
    <div className="ask-page grid min-h-0 gap-3 lg:grid-cols-[16rem_1fr]">
      <aside className="hidden min-h-0 overflow-y-auto rounded-xl border border-slate-800 bg-slate-900 p-3 lg:block">
        {history}
      </aside>
      {showHistory && (
        <Sheet title="Chat history" onClose={() => setShowHistory(false)}>
          {history}
        </Sheet>
      )}

      <section className="relative flex min-h-0 flex-col overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-800 px-4 py-2 text-xs text-slate-400">
          <span>
            Finance agent (Qwen, local) · asking as{" "}
            {me ? (
              <Owner id={me} />
            ) : (
              <span>someone — pick your profile in Settings</span>
            )}
          </span>
          <button
            onClick={() => setShowHistory((s) => !s)}
            className="rounded px-2 py-1 hover:bg-slate-800 lg:hidden"
          >
            {showHistory ? "Hide history" : "History"}
          </button>
        </div>

        <div
          ref={scrollRef}
          data-chat-scroll
          onScroll={(e) => {
            const node = e.currentTarget;
            nearBottom.current =
              node.scrollHeight - node.scrollTop - node.clientHeight < 80;
            setShowLatest(!nearBottom.current);
          }}
          className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-3"
          aria-live="polite"
        >
          {turns.length === 0 && (
            <div className="py-6 text-center">
              <p className="text-slate-300">
                Ask about {view === null ? "your household's" : `${viewName}'s`}{" "}
                money.
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Name a person (“show all of {other}'s…”) or say “we/us” for
                both. Answers use synced bank data; suggested fixes only apply when you tap Apply.
              </p>
              <div className="mx-auto mt-4 flex max-w-xl flex-wrap justify-center gap-2">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    onClick={() => send(s)}
                    className="rounded-full border border-slate-700 px-3 py-1.5 text-sm text-slate-300 hover:bg-slate-800"
                  >
                    {maskMoneyText(s)}
                  </button>
                ))}
              </div>
            </div>
          )}
          {proposals.filter((p) => p.status === "pending").length >= 2 && (
            <button disabled={actionBusy} onClick={() => act(`/chat/conversations/${convId}/proposals/apply-all`)} className="rounded bg-emerald-700 px-3 py-2 text-sm">Apply all ({proposals.filter((p) => p.status === "pending").length})</button>
          )}
          {actionError && <p role="alert" className="text-sm text-red-300">{actionError}</p>}
          {turns.map((t, i) =>
            t.role === "user" ? (
              <div key={i} className="flex justify-end">
                <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-emerald-700/40 px-4 py-2 text-sm">
                  {maskMoneyText(t.content)}
                </p>
              </div>
            ) : (
              <div key={i} className="max-w-full">
                {t.tools.length > 0 && (
                  <p className="mb-1 text-xs text-slate-500">
                    Checked:{" "}
                    {Array.from(new Set(t.tools))
                      .map((n) => toolLabel(n))
                      .join(", ")}
                  </p>
                )}
                {t.content && (
                  <div className="md text-sm leading-relaxed">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>
                      {maskMoneyText(t.content)}
                    </ReactMarkdown>
                  </div>
                )}
                {proposals.filter((p) => t.tool_call_ids?.includes(p.tool_call_id) || (!turns.some((turn) => turn.tool_call_ids?.includes(p.tool_call_id)) && i === turns.map((turn) => turn.role).lastIndexOf("assistant"))).map((p) => (
                  <div key={p.id} className="mt-3 rounded-lg border border-slate-700 bg-slate-800 p-3 text-sm" aria-live="polite">
                    <p className="font-medium">{p.title}</p><p className="mt-1 text-slate-300">{maskMoneyText(impact(p))}</p>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      {p.status === "pending" ? <><button disabled={actionBusy} onClick={() => act(`/proposals/${p.id}/apply`, p.id)} className="rounded bg-emerald-700 px-3 py-2 disabled:opacity-50">Apply</button><button disabled={actionBusy} onClick={() => act(`/proposals/${p.id}/dismiss`, p.id)} className="rounded border border-slate-600 px-3 py-2 disabled:opacity-50">Dismiss</button></> : p.status === "applied" ? <><span>{p.undone ? "Undone" : "Applied"}</span>{!p.undone && p.batch_id && <button disabled={actionBusy} onClick={() => act(`/changes/${p.batch_id}/undo`, p.id)} className="underline">Undo</button>}</> : <span>{p.status === "stale" ? "Out of date — ask again" : "Dismissed"}</span>}
                    </div>
                  </div>
                ))}
                {t.pending && t.status && (
                  <p className="animate-pulse text-sm text-slate-400">
                    {maskMoneyText(t.status)}
                  </p>
                )}
                {t.error && (
                  <p className="mt-1 rounded-md border border-red-800 bg-red-950/50 px-3 py-2 text-sm text-red-300">
                    {maskMoneyText(t.error)}
                  </p>
                )}
              </div>
            ),
          )}
        </div>

        {showLatest && (
          <button
            type="button"
            onClick={latest}
            className="absolute bottom-24 left-1/2 z-[2] -translate-x-1/2 rounded-full border border-emerald-700 bg-slate-800 px-4 text-xs text-emerald-200 shadow-lg"
          >
            Jump to latest ↓
          </button>
        )}
        <form
          onSubmit={onSubmit}
          className="sticky bottom-0 flex shrink-0 items-end gap-2 border-t border-slate-800 p-3"
        >
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKey}
            rows={1}
            placeholder={`Ask about ${viewName === "us" ? "our" : `${viewName}'s`} finances…`}
            aria-label="Message"
            className="max-h-36 min-h-11 min-w-0 flex-1 resize-none rounded-md border border-slate-700 bg-slate-800 px-3 py-2 text-base"
          />
          {busy ? (
            <button
              type="button"
              onClick={() => abortRef.current?.abort()}
              className="rounded-md bg-slate-700 px-4 py-2 text-sm font-medium hover:bg-slate-600"
            >
              Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="rounded-md bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              Send
            </button>
          )}
        </form>
      </section>
    </div>
  );
}
