import { formatMoney } from "./display";
// Default to the host that served this page (works on any LAN IP or hostname).
// Override with VITE_API_BASE_URL at build time for cross-origin deploys.
// Empty-string env vars (from unset .env entries) must fall through to the
// runtime default — `??` would treat "" as a real value.
const ENV_API_BASE = import.meta.env.VITE_API_BASE_URL;

function sameHost(port: number): string {
  if (typeof window === "undefined") return `http://localhost:${port}`;
  return `${window.location.protocol}//${window.location.hostname}:${port}`;
}

// Over https (the tailnet address that phone notifications need), the API is
// served on the same origin under /api, so the page never mixes in plain http.
function defaultBase(): string {
  if (typeof window !== "undefined" && window.location.protocol === "https:") return `${window.location.origin}/api`;
  return sameHost(8441);
}

export const API_BASE =
  ENV_API_BASE && ENV_API_BASE.length > 0 ? ENV_API_BASE : defaultBase();

// A person ID scopes personal books; null = Together; BUSINESS = shared books.
export const BUSINESS = -1;
export type PersonScope = number | null;
function scoped(path: string, person: PersonScope): string {
  if (person == null) return path;
  if (person === BUSINESS) return `${path}${path.includes("?") ? "&" : "?"}books=business`;
  return `${path}${path.includes("?") ? "&" : "?"}person=${person}`;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  try {
    const r = await fetch(`${API_BASE}${path}`, {
      headers: { "Content-Type": "application/json" },
      signal: AbortSignal.timeout(20000),
      ...init,
    });
    if (!r.ok) {
      let detail = `${init?.method ?? "GET"} ${path} failed: ${r.status}`;
      try { const body = await r.json(); if (body.detail) detail = typeof body.detail === "string" ? body.detail : "Please check the entered values."; } catch { /* keep HTTP status */ }
      throw new ApiError(detail, r.status);
    }
    return await r.json();
  } catch (e) {
    throw e;
  }
}

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export type ChangeItem = { entity_type: string; entity_id: string; field: string; old: unknown; new: unknown; summary: string };
export type ChangeBatch = { batch_id: string; created_at: string; actor: "user" | "agent"; source: string; undone: boolean; undo_of: string | null; items: ChangeItem[] };
export type ChangesPage = { batches: ChangeBatch[]; next_cursor: string | null };
export const getChanges = (limit = 20, before?: string) => req<ChangesPage>(`/changes?${new URLSearchParams({ limit: String(limit), ...(before ? { before } : {}) })}`);
export const undoChange = (batchId: string) => req<{ batch_id: string; undo_of: string }>(`/changes/${encodeURIComponent(batchId)}/undo`, { method: "POST" });

// ---------- types ----------

export type Account = {
  account_id: string;
  item_id: string;
  name: string;
  official_name: string | null;
  mask: string | null;
  type: string;
  subtype: string | null;
  currency: string;
  current_balance: number | null;
  available_balance: number | null;
  credit_limit: number | null;
  balance_updated_at: string | null;
  hidden: number;
  is_business: number;
  institution_name: string | null;
  item_status: string;
  person_id: number;
};

export type Person = { id: number; name: string; color: string };

export type Transaction = {
  display_name: string;
  transaction_id: string;
  account_id: string;
  account_name: string;
  mask: string | null;
  person_id: number;
  amount: number;
  date: string;
  name: string;
  merchant_name: string | null;
  pending: number;
  pfc_primary: string | null;
  category_override: string | null;
  effective_category: string;
  is_business: number;
  datetime: string | null;
  category_label: string;
  display_label: string;
  effective_business: boolean;
  business_override: number | null;
  business_provenance: string;
  flow: string | null;
  flow_override: string | null;
  flow_source: "override" | "rule" | "auto";
  flow_label: string;
  category_provenance: "override" | "rule" | "plaid" | "none";
  event_id: number | null;
  category_rule_id: number | null;
  business_rule_id: number | null;
  flow_rule_id: number | null;
  review_rule_id: number | null;
  review_rule: "mark_reviewed" | "needs_review" | null;
  effectively_reviewed: boolean;
  reviewed_at: string | null;
};

export type RecurringSummary = { monthly_equivalent: number; active_count: number; unestimated_count: number };

export type RecurringStream = {
  display_name: string;
  monthly_equivalent: number | null;
  is_business: number;
  flow: string | null;
  stream_id: string;
  source: "plaid" | "heuristic";
  merchant_name: string;
  description: string | null;
  frequency: string;
  average_amount: number | null;
  last_amount: number | null;
  previous_amount: number | null;
  last_date: string | null;
  next_due_date: string | null;
  is_active: number;
  status: "active" | "possibly_cancelled" | "due_date_unknown";
  price_increased: number;
  price_increase_pct: number | null;
  user_status: "detected" | "confirmed" | "ignored" | "cancelled";
  cancelled_at: string | null;
  charged_after_cancel: boolean;
  person_id: number | null;
};

export type Budget = {
  category: string;
  label: string;
  monthly_limit: number;
  spent: number;
  remaining: number;
  pct: number | null;
  by_person: { person_id: number; monthly_limit: number }[] | null;
  projected_spend: number | null;
  projected_exceed_date: string | null;
};
export type SafeToSpend = { payday: string | null; through: string; fallback: boolean; cash: number; spending_account_count: number; has_checking_account: boolean; upcoming_bills: { merchant_name: string; next_due_date: string; amount: number }[]; bills_total: number; budget_remaining: number; safe_to_spend: number; days: number; per_day: number };

export type Category = { code: string; label: string; month_spend: number };

export type NetWorthPoint = {
  date: string;
  assets: number;
  liabilities: number;
  net: number;
};

export type Item = {
  item_id: string;
  institution_id: string | null;
  institution_name: string | null;
  person_id: number;
  environment: string;
  status: string;
  error_code: string | null;
  accounts: number;
  last_sync_at: string | null;
  last_sync_status: string | null;
};

// ---------- calls ----------

export const getPeople = () => req<{ people: Person[] }>("/people");
export const putPerson = (id: number, name: string, color: string) =>
  req<Person>(`/people/${id}`, { method: "PUT", body: JSON.stringify({ name, color }) });

export const getAccounts = (person: PersonScope = null) =>
  req<{ accounts: Account[] }>(scoped("/accounts", person));
export const getAllAccounts = () => req<{ accounts: Account[] }>("/accounts?include_all=true");
export const getItems = () => req<{ items: Item[] }>("/items");
export const getCategories = (person: PersonScope = null) =>
  req<{ categories: Category[] }>(scoped("/categories", person));
export const getNetWorth = (days: number, person: PersonScope = null) =>
  req<{ series: NetWorthPoint[]; history_start: string | null; as_of: string; window_start: string; snapshot_quality: { date: string; kind: "missing" | "partial"; account_count: number; expected_account_count: number }[]; comparable_series: NetWorthPoint[]; coverage_changes: { date: string; note: string; kind: string }[]; comparable_account_count: number; current_account_count: number; comparable_change: number | null; comparison_note: string }>(scoped(`/networth?days=${days}`, person));
export const getBudgets = (month?: string, person: PersonScope = null) =>
  req<{ month: string; budgets: Budget[]; unbudgeted_spend: number }>(
    scoped(`/budgets${month ? `?month=${month}` : ""}`, person),
  );
export const getSafeToSpend = (person: PersonScope = null) => req<SafeToSpend>(scoped("/safe-to-spend", person));
export const getRecurring = (includeIgnored = false, person: PersonScope = null) =>
  req<{ streams: RecurringStream[]; summary: RecurringSummary }>(
    scoped(`/recurring?include_ignored=${includeIgnored}`, person),
  );
export const setItemOwner = (itemId: string, personId: number) =>
  req(`/items/${itemId}/owner`, { method: "PATCH", body: JSON.stringify({ person_id: personId }) });
export const setAccountOwner = (accountId: string, personId: number) =>
  req(`/accounts/${accountId}/owner`, { method: "PATCH", body: JSON.stringify({ person_id: personId }) });

export type TransactionsResult = { transactions: Transaction[]; summary: {count: number; spent: number; income: number; pending_count: number}; days: Record<string, number>; has_more: boolean; next_cursor: string | null };

export function getTransactions(params: {
  start?: string;
  end?: string;
  account_id?: string;
  category?: string;
  categories?: string;
  flows?: string;
  search?: string;
  limit?: number;
  offset?: number;
  cursor?: string;
  pending?: boolean;
  uncategorized?: boolean;
  needs_review?: boolean;
  income?: boolean;
  this_month?: boolean;
  person?: PersonScope;
  event_id?: number;
  any_books?: boolean;
}) {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (k === "person" && v === BUSINESS) qs.set("books", "business");
    else if (v !== undefined && v !== null && v !== "") qs.set(k, String(v));
  }
  return req<TransactionsResult>(`/transactions?${qs}`);
}

/** Every matching transaction, following the cursor page by page. */
export async function getAllTransactions(
  params: Omit<Parameters<typeof getTransactions>[0], "cursor" | "offset" | "limit">,
): Promise<TransactionsResult> {
  const first = await getTransactions({ ...params, limit: 500 });
  const transactions = [...first.transactions];
  let cursor = first.next_cursor;
  while (cursor) {
    const page = await getTransactions({ ...params, limit: 500, cursor });
    transactions.push(...page.transactions);
    cursor = page.next_cursor;
  }
  return { ...first, transactions, has_more: false, next_cursor: null };
}

export const patchCategory = (
  id: string,
  category: string | null,
  applyToMerchant: boolean,
) =>
  req(`/transactions/${id}/category`, {
    method: "PATCH",
    body: JSON.stringify({ category, apply_to_merchant: applyToMerchant }),
  });
export const patchReviewed = (id: string, reviewed: boolean) =>
  req<{transaction_id:string; reviewed:boolean; batch_id:string}>(`/transactions/${id}/reviewed`, { method: "PATCH", body: JSON.stringify({ reviewed }) });

export const putBudget = (category: string, monthlyLimit: number, person: number) =>
  req(`/budgets/${category}?person=${person}`, {
    method: "PUT",
    body: JSON.stringify({ monthly_limit: monthlyLimit }),
  });
export const deleteBudget = (category: string, person: number) =>
  req(`/budgets/${category}?person=${person}`, { method: "DELETE" });

export const confirmStream = (id: string) =>
  req(`/recurring/${id}/confirm`, { method: "POST" });
export const ignoreStream = (id: string) =>
  req(`/recurring/${id}/ignore`, { method: "POST" });
export const cancelStream = (id: string, cancelDate?: string) =>
  req(`/recurring/${id}/cancel`, { method: "PATCH", body: JSON.stringify({ cancel_date: cancelDate || null }) });

export const createLinkToken = (itemId?: string) =>
  req<{ link_token: string; update_mode: boolean }>("/link/token", {
    method: "POST",
    body: JSON.stringify({ item_id: itemId ?? null }),
  });
export const exchangePublicToken = (publicToken: string, personId: number) =>
  req("/link/exchange", {
    method: "POST",
    body: JSON.stringify({ public_token: publicToken, person_id: personId }),
  });

/** Drop responses that arrive after the effect that requested them was
 *  superseded (e.g. a slow User 1 request landing after switching to User 2). */
export function liveGuard() {
  let live = true;
  return {
    ok: <T,>(f: (v: T) => void) => (v: T) => { if (live) f(v); },
    stop: () => { live = false; },
  };
}

// ---------- chat ----------

export type ChatSummary = { id: number; person_id: number | null; title: string; updated_at: string };
export type ChatMessage = { role: "user" | "assistant"; content: string; tools: string[]; tool_call_ids?: string[] };
export type Proposal = { id: number; kind: string; title: string; impact: Record<string, any>; status: "pending" | "applied" | "dismissed" | "stale"; tool_call_id: string; batch_id?: number; undone?: boolean };
export const proposalAction = (path: string) => req<any>(path, { method: "POST" });
export const getConversations = () => req<{ conversations: ChatSummary[] }>("/chat/conversations");
export const getConversation = (id: number) =>
  req<ChatSummary & { messages: ChatMessage[]; proposals: Proposal[] }>(`/chat/conversations/${id}`);
export const deleteConversation = (id: number) =>
  req(`/chat/conversations/${id}`, { method: "DELETE" });

export type ChatEvent =
  | { event: "meta"; data: { conversation_id: number } }
  | { event: "status"; data: { text: string } }
  | { event: "tool"; data: { name: string; args: Record<string, unknown> } }
  | { event: "proposal"; data: Proposal }
  | { event: "delta"; data: { text: string } }
  | { event: "done"; data: Record<string, never> }
  | { event: "error"; data: { message: string } };

/** POST /chat and hand each server-sent event to `onEvent` as it arrives. */
export async function streamChat(
  body: { message: string; conversation_id: number | null; asker_id: number | null; view_person_id: number | null; books?: "personal" | "business" },
  onEvent: (e: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await fetch(`${API_BASE}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.body) {
    let detail = `chat failed: ${r.status}`;
    try { detail = (await r.json()).detail ?? detail; } catch { /* keep default */ }
    throw new Error(detail);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let event = "", data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (event) onEvent({ event, data: data ? JSON.parse(data) : {} } as ChatEvent);
    }
  }
}

export const deleteItem = (itemId: string) =>
  req(`/items/${itemId}`, { method: "DELETE" });

export const syncNow = () => req("/sync", { method: "POST" });
export const refreshBalances = () =>
  req("/refresh/balances", { method: "POST" });
export const snapshotNow = () => req("/snapshot", { method: "POST" });

export const fmtUsd = formatMoney;
export type ExpenseCategory = { category: string; label: string; amount: number };
export type ProfitAndLoss = {
  start: string; end: string; income: number; expenses: number; net_profit: number;
  owner_draws: number; owner_contributions: number; expenses_by_category: ExpenseCategory[];
  unclassified_inflows: number; external_transfers_out: number;
  data_freshness: { balances_as_of: string | null; transactions_synced_through: string | null; warnings: string[] };
};
export const getAppSettings = () => req<{ business_label: string }>("/settings");
export const putBusinessLabel = (business_label: string) => req("/settings/business", { method: "PUT", body: JSON.stringify({ business_label }) });
export const setAccountBusiness = (id: string, is_business: boolean) => req(`/accounts/${id}/business`, { method: "PATCH", body: JSON.stringify({ is_business }) });
export const patchBusiness = (id: string, is_business: boolean | null, apply_to_merchant: boolean) =>
  req(`/transactions/${id}/business`, { method: "PATCH", body: JSON.stringify({ is_business, apply_to_merchant }) });
export const getProfitAndLoss = (start: string, end: string) => req<ProfitAndLoss>(`/business/profit-and-loss?${new URLSearchParams({ start, end })}`);
export const taxCsvUrl = (start: string, end: string) => `${API_BASE}/business/tax-report.csv?${new URLSearchParams({ start, end })}`;


export type FlowRow = {
  label: string; amount: number; pct_income: number | null;
  categories: string[]; flows: string[]; kind: string;
};
export type FlowNode = FlowRow & { id: string; side: "left" | "middle" | "right"; throughput?: number };
export type MoneyFlow = {
  start: string; end: string; books: string;
  nodes: FlowNode[];
  links: { source: string; target: string; amount: number; pct_income: number | null }[];
  breakdown: FlowRow[];
  totals: { income: number; spending: number; saved: number; unlinked_card_payments: number; cash_retained: number; savings_rate: number | null;
    transfers_out: number; invested: number; owner_draws: number; owner_contributions: number;
    retained: number; net_profit: number; unclassified_inflows: number };
  coverage: { start: string | null; end: string | null; partial: boolean;
    data_freshness: { warnings: string[]; transactions_synced_through: string | null } };
};
export function getMoneyFlow(start: string, end: string, person: PersonScope = null) {
  return req<MoneyFlow>(scoped(`/flow?${new URLSearchParams({ start, end })}`, person));
}


export type Goal = { projected_date?: string | null; id: number; name: string; person_id: number | null; owner: string | null; books: "personal" | "business"; target_amount: number; target_date: string | null; source: "manual" | "accounts"; account_ids: string[]; progress: number | null; pct: number | null; remaining: number | null; required_monthly: number | null; on_track: boolean | null; status: string; coverage_note: string | null; contributions: {id: number; amount: number; date: string; note: string}[] };
export type GoalDraft = Pick<Goal, "name" | "person_id" | "books" | "target_amount" | "target_date" | "source" | "account_ids">;
export const getGoals = (person: PersonScope = null) => req<{goals: Goal[]}>(scoped("/goals", person));
export const saveGoal = (body: GoalDraft, id?: number) => req<{id: number}>(id ? `/goals/${id}` : "/goals", {method: id ? "PUT" : "POST", body: JSON.stringify(body)});
export const removeGoal = (id: number) => req(`/goals/${id}`, {method: "DELETE"});
export const addContribution = (id: number, amount: number, date: string, note: string) => req(`/goals/${id}/contributions`, {method: "POST", body: JSON.stringify({amount,date,note})});
export const removeContribution = (goal: number, id: number) => req(`/goals/${goal}/contributions/${id}`, {method: "DELETE"});
export type RecapReport = {month: string; totals: MoneyFlow["totals"]; prior_totals: MoneyFlow["totals"]; deltas: Record<string,number|null>; daily: {date: string; spent: number; count: number; top_category: string | null}[]; weekdays: {weekday: number; total: number; avg: number; days: number}[]; top_categories: {key: string; label: string; amount: number; prior: number; delta: number}[]; top_merchants: RecapReport["top_categories"]; unusual_charges: {transaction_id: string; date: string; merchant: string; amount: number; reason: string}[]; budgets: {person_id: number; category: string; label: string; limit: number; spent: number; met: boolean}[]; goals: Goal[]; new_recurring: {stream_id: string; merchant: string; amount: number}[]; price_increases: {stream_id: string; merchant: string; amount: number; price_increase_pct: number}[]; coverage: MoneyFlow["coverage"]; prior_coverage: MoneyFlow["coverage"]; notes: string[] };
export const getRecap = (month?: string, person: PersonScope = null) => req<RecapReport>(scoped(`/recap${month ? `?month=${month}` : ""}`, person));
export type AlertPreference = { person_id: number; name: string; topic: string; connection: boolean; sync_failure: boolean; bills: boolean; unusual: boolean; budgets: boolean; recap: boolean; push_devices: number };
export const getAlertSettings = () => req<{server_url: string; app_url: string | null; preferences: AlertPreference[]}>("/alerts/settings");
export const generateTopic = () => req<{topic: string}>("/alerts/topic", {method: "POST"});
export const saveAlertPreference = (p: AlertPreference) => { const {person_id, name: _name, push_devices: _devices, ...body} = p; return req(`/alerts/settings/${person_id}`, {method: "PUT", body: JSON.stringify(body)}); };
export const testAlert = (id: number) => req<{sent: boolean; via: "push" | "ntfy"}>(`/alerts/test/${id}`, {method: "POST"});
export type PurchaseSharing = { person_id: number; recipient_id: number | null; fast_food: boolean; groceries: boolean; extra_fast_food: string[]; extra_groceries: string[]; enabled_at: string | null };
export const getPurchaseSharing = () => req<{sharing: PurchaseSharing[]}>("/alerts/purchase-sharing");
export const savePurchaseSharing = (s: PurchaseSharing) => { const {person_id, enabled_at: _since, ...body} = s; return req<PurchaseSharing>(`/alerts/purchase-sharing/${person_id}`, {method: "PUT", body: JSON.stringify(body)}); };
export const getPushKey = () => req<{public_key: string}>("/alerts/push/key", {cache: "no-store"});
export const subscribePush = (id: number, sub: PushSubscriptionJSON) => req<{push_devices: number}>(`/alerts/push/${id}`, {method: "POST", body: JSON.stringify(sub)});
export const unsubscribePush = (id: number, endpoint: string) => req<{push_devices: number}>(`/alerts/push/${id}`, {method: "DELETE", body: JSON.stringify({endpoint})});

export type DashboardSections = {
  hero: { net_worth: number | null; cash_balance: number | null; card_balances: number | null; invested: number | null; profit: number | null; cash_fallback_count: number; missing_balance_count: number; split: {person_id: number; net: number | null}[] } & Pick<Awaited<ReturnType<typeof getNetWorth>>, 'comparable_series' | 'comparable_change' | 'comparison_note' | 'comparable_account_count' | 'current_account_count'>;
  month: {current: MoneyFlow; prior: MoneyFlow; day: number; days: number; prior_month: string};
  upcoming: {streams: RecurringStream[]; total: number; unestimated_count: number; today: string; end: string};
  budgets: Awaited<ReturnType<typeof getBudgets>>;
  recent: TransactionsResult;
  accounts: {accounts: Account[]};
  goals: {goals: Goal[]};
};
export type DashboardSection = keyof DashboardSections;
export type DashboardResult = {as_of: string; sections: Partial<DashboardSections>; errors: Partial<Record<DashboardSection, string>>};
export const getDashboard = (person: PersonScope, section?: DashboardSection) => req<DashboardResult>(scoped(`/dashboard${section ? `?sections=${section}` : ''}`, person));


// ---------- events ----------

export type EventDraft = { name: string; emoji: string; start_date: string; end_date: string; target_amount: number | null };
export type EventSummary = EventDraft & { id: number; count: number; spent: number; reimbursed: number; net: number; pending: number };
export type EventDetail = EventSummary & {
  by_category: { category: string; label: string; amount: number }[];
  by_person: { person_id: number; amount: number }[];
  settlement: { total: number; business_paid: number; people: {id: number; name: string; color: string; paid: number; share: number; included: boolean}[]; transfers: {from_person_id: number; to_person_id: number; amount: number}[] };
};
export const getEvents = () => req<{ events: EventSummary[] }>("/events");
export const getEvent = (id: number) => req<EventDetail>(`/events/${id}`);
export const saveEvent = (body: EventDraft, id?: number) =>
  req<{ id: number }>(id ? `/events/${id}` : "/events", { method: id ? "PUT" : "POST", body: JSON.stringify(body) });
export const deleteEvent = (id: number) => req(`/events/${id}`, { method: "DELETE" });
export const tagEventTransactions = (id: number, add: string[], remove: string[] = []) =>
  req(`/events/${id}/transactions`, { method: "POST", body: JSON.stringify({ add, remove }) });
export const setTransactionEvent = (transactionId: string, eventId: number | null) =>
  req(`/transactions/${transactionId}/event`, { method: "PATCH", body: JSON.stringify({ event_id: eventId }) });
export const setEventSettlementPeople = (id: number, people: number[]) =>
  req(`/events/${id}/settlement-people`, { method: "PUT", body: JSON.stringify({ people }) });

export type Fact = { fact_id: string; person_id: number | null; text: string };
export type Facts = { groups: { person_id: number | null; name: string; facts: Fact[] }[]; legacy_notes: string };
export const getFacts = () => req<Facts>('/facts');
export const saveFact = (value: {person_id: number | null; text: string}, id?: string) => req('/facts' + (id ? `/${encodeURIComponent(id)}` : ''), {method: id ? 'PUT' : 'POST', body: JSON.stringify(value)});
export const deleteFact = (id: string) => req(`/facts/${encodeURIComponent(id)}`, {method: 'DELETE'});

export const FLOW_LABELS: Record<string, string> = { spending: "Spending", income: "Income", other_inflow: "Other money in", internal: "Transfer between own accounts", investment: "Investment", external_transfer_out: "Transfer out" };
export const patchFlow = (id: string, flow: string | null, applyToMerchant: boolean) => req<{transaction_id:string; flow:string|null; batch_id:string}>(`/transactions/${encodeURIComponent(id)}/flow`, { method: "PATCH", body: JSON.stringify({ flow, apply_to_merchant: applyToMerchant }) });
export type FlowRule = { merchant_normalized: string; flow: string };
export const getFlowRules = () => req<FlowRule[]>("/flow-rules");
export const putFlowRule = (key: string, flow: string) => req(`/flow-rules/${encodeURIComponent(key)}`, { method: "PUT", body: JSON.stringify({flow}) });
export const deleteFlowRule = (key: string) => req(`/flow-rules/${encodeURIComponent(key)}`, { method: "DELETE" });

export type Health = {txn_count:number; score:number; previous_month_score:number; reviewed:{pct_by_amount:number}; issues:Record<string,{count:number;abs:number}>};
export type CleanupItem = {transaction_id:string; date:string; merchant:string; display_name?:string; merchant_key:string; amount:number; reason:string; category:{code:string;label:string}; flow_label:string; effective_business:boolean};
export type RuleSuggestion = {kind:'merchant_rule'|'flow_rule'|'business_rule'; merchant:string; key:string; value:string|boolean; label:string; other_txns_affected:{count:number;abs:number}};
export const getHealth = (month:string, person:PersonScope) => req<Health>(scoped(`/data-health?month=${month}`, person));
export const getCleanup = (month:string, person:PersonScope) => req<{items:CleanupItem[]}>(scoped(`/cleanup-queue?month=${month}&limit=200`, person));
export const getSuggestions = (person:PersonScope) => req<{suggestions:RuleSuggestion[]}>(scoped('/rule-suggestions', person));
export const reviewedBatch = (transactionIds:string[], reviewed = true) => req<{transaction_ids:string[]; reviewed:boolean; batch_id:string}>('/transactions/reviewed-batch', {method:'POST', body:JSON.stringify({transaction_ids:transactionIds, reviewed})});
export const cleanupAnswer = (id:string, answer:{flow?:string|null;category?:string|null}) => req<{transaction_id:string; flow:string|null; category:string|null; reviewed:boolean; batch_id:string}>(`/transactions/${encodeURIComponent(id)}/cleanup-answer`, {method:'POST', body:JSON.stringify(answer)});

export type RuleDraft = { id?: number; name?: string | null; merchant_normalized: string; amount_min?: number | null; amount_max?: number | null; direction?: 'out' | 'in' | null; account_id?: string | null; category?: string | null; is_business?: boolean | number | null; flow?: string | null; review?: 'mark_reviewed' | 'needs_review' | null; priority?: number };
export type Rule = RuleDraft & { id: number; created_at: string; updated_at: string };
export type RulePreviewValues = { category: string; effective_business: boolean; flow: string; effectively_reviewed: boolean };
export type RulePreview = { match_count: number; total_abs: number; changes: { category: number; business: number; flow: number; review: number }; overridden_count: number; sample: { transaction_id: string; date: string; merchant: string; amount: number; before: RulePreviewValues; after: RulePreviewValues }[] };
export const listRules = () => req<{ rules: (Rule & { match_count: number; last_matched_date: string | null })[] }>('/rules');
export const createRule = (rule: RuleDraft) => req<Rule & { batch_id: string }>('/rules', { method: 'POST', body: JSON.stringify(rule) });
export const updateRule = (id: number, rule: RuleDraft) => req<Rule & { batch_id: string }>(`/rules/${id}`, { method: 'PUT', body: JSON.stringify(rule) });
export const deleteRule = (id: number) => req<{ batch_id: string }>(`/rules/${id}`, { method: 'DELETE' });
export const previewRule = (rule: RuleDraft) => req<RulePreview>('/rules/preview', { method: 'POST', body: JSON.stringify(rule) });
export const ruleDraft = (id: string) => req<RuleDraft>(`/transactions/${encodeURIComponent(id)}/rule-draft`, { method: 'POST' });
