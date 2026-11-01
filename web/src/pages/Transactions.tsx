import { undoChange } from "../lib/api";
import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import TransactionRow, { Amount, isExcludedFromTotals } from "../components/TransactionRow";
import { householdDay, dayLabel } from "../lib/dates";
import { EmptyState, usePageError } from "../components/PageState";
import { useSearchParams } from "react-router-dom";
import { CSSProperties, Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BUSINESS,
  FLOW_LABELS,
  Account,
  Category,
  fmtUsd,
  getAccounts,
  getCategories,
  getTransactions,
  liveGuard,
  Transaction,
  TransactionsResult,
  syncNow,
} from "../lib/api";
import { Spinner } from "../components/Card";
import CategoryPicker from "../components/CategoryPicker";
import TransactionDetail from "../components/TransactionDetail";
import Sheet from "../components/Sheet";
import { Owner, usePeople } from "../lib/people";
import { PullToRefreshIndicator, usePullToRefresh } from "../lib/usePullToRefresh";

const PAGE = 50;
export default function Transactions() {
  useBalanceVisibility();
  const reportError = usePageError();
  const { view, setView } = usePeople();
  const [params] = useSearchParams();
  useEffect(() => {
    if (params.has("person") || params.has("books"))
      setView(
        params.get("books") === "business"
          ? BUSINESS
          : Number(params.get("person")) || null,
      );
  }, [params, setView]);
  const [accounts, setAccounts] = useState<Account[]>([]),
    [categories, setCategories] = useState<Category[]>([]);
  const [ruleBatch, setRuleBatch] = useState("");
  const [detail, setDetail] = useState<Transaction | null>(null),
    [editing, setEditing] = useState<Transaction | null>(null);
  const [search, setSearch] = useState(params.get("search") ?? ""),
    [accountId, setAccountId] = useState(""),
    [category, setCategory] = useState(params.get("category") ?? "");
  const [start, setStart] = useState(params.get("start") ?? ""),
    [end, setEnd] = useState(params.get("end") ?? "");
  const [groupedCategories, setGroupedCategories] = useState(
      params.get("categories") ?? "",
    ),
    [flows, setFlows] = useState(params.get("flows") ?? "");
  const [pending, setPending] = useState(false),
    [income, setIncome] = useState(false),
    [uncategorized, setUncategorized] = useState(false),
    [needsReview, setNeedsReview] = useState(false),
    [month, setMonth] = useState(false);
  const [showFilters, setShowFilters] = useState(false),
    [revision, setRevision] = useState(0),
    [page, setPage] = useState(0);
  const [mobile, setMobile] = useState(
    () => window.matchMedia("(max-width: 767px)").matches,
  );
  useEffect(() => {
    const q = window.matchMedia("(max-width: 767px)");
    const change = () => {
      setMobile(q.matches);
      setPage(0);
    };
    q.addEventListener("change", change);
    return () => q.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    setCategory(params.get("category") ?? "");
    setGroupedCategories(params.get("categories") ?? "");
    setFlows(params.get("flows") ?? "");
    setStart(params.get("start") ?? "");
    setEnd(params.get("end") ?? "");
    setPage(0);
  }, [params]);
  useEffect(() => {
    setAccountId("");
    setPage(0);
    setDetail(null);
    setEditing(null);
    const g = liveGuard();
    getAccounts(view)
      .then(g.ok((r) => setAccounts(r.accounts)))
      .catch(g.ok(reportError));
    getCategories(view)
      .then(g.ok((r) => setCategories(r.categories)))
      .catch(g.ok(reportError));
    return g.stop;
  }, [view, reportError]);
  useEffect(() => {
    const node = document.querySelector(".txn-tools");
    if (!node) return;
    const observer = new ResizeObserver(() =>
      document.documentElement.style.setProperty(
        "--txn-tools-height",
        `${node.getBoundingClientRect().height}px`,
      ),
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const today = householdDay();
  const query = useMemo(
    () => ({
      search,
      account_id: accountId,
      category,
      categories: groupedCategories,
      flows,
      income: income || undefined,
      this_month: month || undefined,
      start,
      end,
      pending: pending ? true : undefined,
      uncategorized: uncategorized || undefined,
      needs_review: needsReview || undefined,
      person: view,
      limit: PAGE,
    }),
    [
      search,
      accountId,
      category,
      groupedCategories,
      flows,
      income,
      start,
      end,
      month,
      pending,
      uncategorized,
      needsReview,
      view,
      today,
    ],
  );
  const key = JSON.stringify([query, mobile, revision, page]);
  const [result, setResult] = useState<{
    key: string;
    data: TransactionsResult;
  } | null>(null);
  const current = result?.key === key ? result.data : null;
  const generation = useRef(0),
    busy = useRef(false),
    sentinel = useRef<HTMLDivElement>(null),
    [loadingMore, setLoadingMore] = useState(false);
  useEffect(() => {
    const g = liveGuard();
    const gen = ++generation.current;
    busy.current = true;
    setLoadingMore(false);
    getTransactions({ ...query, offset: mobile ? 0 : page * PAGE })
      .then(
        g.ok((data) => {
          if (generation.current === gen) {
            setResult({ key, data });
            busy.current = false;
          }
        }),
      )
      .catch(g.ok(reportError));
    return () => {
      g.stop();
      generation.current++;
    };
  }, [key, query, mobile, page, reportError]);
  const loadMore = useCallback(async () => {
    if (!mobile || !current?.next_cursor || busy.current) return;
    busy.current = true;
    setLoadingMore(true);
    const gen = generation.current;
    try {
      const next = await getTransactions({
        ...query,
        cursor: current.next_cursor,
      });
      if (gen !== generation.current) return;
      setResult((prev) => {
        if (prev?.key !== key) return prev;
        const seen = new Set(
          prev.data.transactions.map((t) => t.transaction_id),
        );
        return {
          key,
          data: {
            ...next,
            transactions: [
              ...prev.data.transactions,
              ...next.transactions.filter((t) => !seen.has(t.transaction_id)),
            ],
          },
        };
      });
    } catch (e) {
      if (gen === generation.current) reportError(e);
    } finally {
      if (gen === generation.current) {
        busy.current = false;
        setLoadingMore(false);
      }
    }
  }, [mobile, current, query, key, reportError]);
  useEffect(() => {
    const node = sentinel.current;
    if (!mobile || !node || !current?.has_more) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) void loadMore();
      },
      { rootMargin: "200px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [mobile, current, loadMore]);
  const together = view === null || view === BUSINESS;
  const groups = useMemo(() => {
    const grouped = new Map<string, Transaction[]>();
    for (const t of current?.transactions ?? []) {
      if (!grouped.has(t.date)) grouped.set(t.date, []);
      grouped.get(t.date)!.push(t);
    }
    return [...grouped];
  }, [current]);
  const activeFilters = [
    search,
    accountId,
    category || groupedCategories,
    start,
    end,
    flows,
    pending,
    income,
    uncategorized,
    month,
    needsReview,
  ].filter(Boolean).length;
  const field =
    "w-full min-w-0 rounded-lg border border-slate-700 bg-slate-800 px-2 text-base sm:text-sm";
  const desktopField =
    "min-w-0 rounded-lg border border-slate-700 bg-slate-800 px-2 text-sm";
  const resetPage = () => setPage(0);
  const clearFilters = () => {
    setSearch("");
    setAccountId("");
    setCategory("");
    setGroupedCategories("");
    setFlows("");
    setStart("");
    setEnd("");
    setMonth(false);
    setPending(false);
    setIncome(false);
    setUncategorized(false);
    setNeedsReview(false);
    resetPage();
  };
  const filters = (
    <div className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <label className="min-w-0 text-xs text-slate-400">
        Account
        <select
          aria-label="Account"
          value={accountId}
          onChange={(e) => {
            setAccountId(e.target.value);
            resetPage();
          }}
          className={`${field} mt-1`}
        >
          <option value="">All accounts</option>
          {accounts.map((a) => (
            <option key={a.account_id} value={a.account_id}>
              {displayName(a.institution_name)} · {displayName(a.name)}
            </option>
          ))}
        </select>
      </label>
      <label className="min-w-0 text-xs text-slate-400">
        Category
        <select
          aria-label="Category"
          value={category}
          onChange={(e) => {
            setCategory(e.target.value);
            setGroupedCategories("");
            resetPage();
          }}
          className={`${field} mt-1`}
        >
          <option value="">All categories</option>
          {categories.map((c) => (
            <option key={c.code} value={c.code}>
              {c.label}
            </option>
          ))}
        </select>
      </label>
      <label className="min-w-0 text-xs text-slate-400">Counts as
        <select aria-label="Counts as" value={flows} onChange={e => { setFlows(e.target.value); resetPage(); }} className={`${field} mt-1`}>
          <option value="">All flows</option>{Object.entries(FLOW_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      <label className="min-w-0 text-xs text-slate-400">
        From
        <input
          type="date"
          value={start}
          onChange={(e) => {
            setStart(e.target.value);
            resetPage();
          }}
          className={`${field} mt-1`}
        />
      </label>
      <label className="min-w-0 text-xs text-slate-400">
        To
        <input
          type="date"
          value={end}
          onChange={(e) => {
            setEnd(e.target.value);
            resetPage();
          }}
          className={`${field} mt-1`}
        />
      </label>
      {(flows || groupedCategories) && (
        <div className="text-xs text-slate-400 sm:col-span-2">
          From Money flow · {flows.replaceAll("_", " ")}
          <button
            className="ml-2 text-emerald-300 underline"
            onClick={() => {
              setFlows("");
              setGroupedCategories("");
              resetPage();
            }}
          >
            Clear flow filter
          </button>
        </div>
      )}
      <button
        className="rounded-lg bg-slate-800 px-3 text-sm"
        onClick={clearFilters}
      >
        Clear filters
      </button>
    </div>
  );
  const saved = () => {
    setDetail(null);
    setEditing(null);
    setPage(0);
    setRevision((n) => n + 1);
  };
  const savedFilters = JSON.parse(localStorage.getItem("fq.saved-txn-filters") || "[]") as {name: string; value: Record<string, unknown>}[];
  const saveFilter = () => {
    const name = window.prompt("Name this filter");
    if (!name?.trim()) return;
    const value = { search, accountId, category, groupedCategories, flows, start, end, pending, income, uncategorized, month, needsReview };
    localStorage.setItem("fq.saved-txn-filters", JSON.stringify([...savedFilters.filter((x) => x.name !== name.trim()), { name: name.trim(), value }]));
    setRevision((n) => n + 1);
  };
  const applyFilter = (v: Record<string, unknown>) => { setSearch(String(v.search || "")); setAccountId(String(v.accountId || "")); setCategory(String(v.category || "")); setGroupedCategories(String(v.groupedCategories || "")); setFlows(String(v.flows || "")); setStart(String(v.start || "")); setEnd(String(v.end || "")); setPending(Boolean(v.pending)); setIncome(Boolean(v.income)); setUncategorized(Boolean(v.uncategorized)); setMonth(Boolean(v.month)); setNeedsReview(Boolean(v.needsReview)); resetPage(); };
  const deleteFilter = (name: string) => {
    localStorage.setItem("fq.saved-txn-filters", JSON.stringify(savedFilters.filter((x) => x.name !== name)));
    setRevision((n) => n + 1);
  };
  const pull = usePullToRefresh(async () => {
    try {
      await syncNow();
      setPage(0);
      setRevision((n) => n + 1);
    } catch (e) {
      reportError(e);
    }
  });
  return (
    <div className="txn-page sm:space-y-4">
      <PullToRefreshIndicator {...pull} />
      <div className={`pull-content ${pull.pulling ? "is-pulling" : ""} ${pull.settling ? "is-settling" : ""}`} style={{ "--pull-distance": `${pull.distance}px` } as CSSProperties}>
      <section
        aria-label="Transaction search and filters"
        className="txn-tools rounded-xl border border-slate-800 bg-slate-900 p-4"
      >
        <div className="flex gap-2 md:hidden">
          <input
            type="search"
            placeholder="Search merchant…"
            aria-label="Search merchant"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              resetPage();
            }}
            className={`${field} flex-1`}
          />
          <button
            aria-haspopup="dialog"
            aria-expanded={showFilters}
            onClick={() => setShowFilters(true)}
            className="shrink-0 rounded-lg bg-slate-800 px-3 text-sm"
          >
            Filters{activeFilters ? ` (${activeFilters})` : ""}
          </button>
        </div>
        <div className="hidden items-end gap-2 md:flex">
          <label className="min-w-0 flex-1 text-xs text-slate-400">
            <span className="sr-only">Search merchant</span>
            <input
              type="search"
              placeholder="Search merchant…"
              aria-label="Search merchant"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                resetPage();
              }}
              className={`${desktopField} w-full`}
            />
          </label>
          <label className="w-36 shrink-0 text-xs text-slate-400">
            <span className="sr-only">Account</span>
            <select
              aria-label="Account"
              value={accountId}
              onChange={(e) => {
                setAccountId(e.target.value);
                resetPage();
              }}
              className={`${desktopField} w-full`}
            >
              <option value="">All accounts</option>
              {accounts.map((a) => (
                <option key={a.account_id} value={a.account_id}>
                  {displayName(a.institution_name)} · {displayName(a.name)}
                </option>
              ))}
            </select>
          </label>
          <label className="w-36 shrink-0 text-xs text-slate-400">
            <span className="sr-only">Category</span>
            <select
              aria-label="Category"
              value={category}
              onChange={(e) => {
                setCategory(e.target.value);
                setGroupedCategories("");
                resetPage();
              }}
              className={`${desktopField} w-full`}
            >
              <option value="">All categories</option>
              {categories.map((c) => (
                <option key={c.code} value={c.code}>{c.label}</option>
              ))}
            </select>
          </label>
          <label className="w-32 shrink-0 text-xs text-slate-400">
            <span className="sr-only">Counts as</span>
            <select
              aria-label="Counts as"
              value={flows}
              onChange={(e) => {
                setFlows(e.target.value);
                resetPage();
              }}
              className={`${desktopField} w-full`}
            >
              <option value="">All flows</option>
              {Object.entries(FLOW_LABELS).map(([key, label]) => (
                <option key={key} value={key}>{label}</option>
              ))}
            </select>
          </label>
          <div className="flex h-11 shrink-0 overflow-hidden rounded-lg border border-slate-700 bg-slate-800 text-xs">
            <label className="min-w-0">
              <span className="sr-only">From</span>
              <input
                type="date"
                aria-label="From"
                value={start}
                onChange={(e) => {
                  setStart(e.target.value);
                  resetPage();
                }}
                className="h-full min-w-0 bg-transparent px-2 text-sm"
              />
            </label>
            <label className="min-w-0 border-l border-slate-700">
              <span className="sr-only">To</span>
              <input
                type="date"
                aria-label="To"
                value={end}
                onChange={(e) => {
                  setEnd(e.target.value);
                  resetPage();
                }}
                className="h-full min-w-0 bg-transparent px-2 text-sm"
              />
            </label>
          </div>
          {activeFilters > 0 && (
            <button
              onClick={clearFilters}
              className="min-h-8 shrink-0 text-xs text-emerald-300"
            >
              Clear filters
            </button>
          )}
        </div>
        <div
          aria-label="Quick filters"
          className="txn-quick mt-2 flex gap-2 overflow-x-auto pb-1 md:flex-nowrap"
        >
          {(
            [
              ["This month", month, setMonth],
              ["Pending", pending, setPending],
              ["Income", income, setIncome],
              ["Uncategorized", uncategorized, setUncategorized],
              ["Needs review", needsReview, setNeedsReview],
            ] as const
          ).map(([label, active, set]) => (
            <button
              key={label}
              aria-pressed={active}
              onClick={() => {
                set(!active);
                resetPage();
              }}
              className={`shrink-0 rounded-full border px-3 text-xs ${active ? "border-emerald-300 bg-emerald-500/15 text-emerald-200" : "border-slate-700 text-slate-300"}`}
            >
              {label}{label === "Needs review" && needsReview && current ? <span className="ml-1 rounded-full bg-slate-700 px-1.5 py-0.5 text-xs tabular-nums">{current.summary.count}</span> : null}
            </button>
          ))}
          {savedFilters.map((f) => <button key={f.name} onClick={() => applyFilter(f.value)} className="min-h-11 shrink-0 rounded-full border border-slate-700 px-3 text-xs text-slate-300">{f.name}</button>)}
        </div>
        <p aria-live="polite" className="mt-1 text-sm leading-5 text-slate-300">
          {current ? <>
            {current.summary.count.toLocaleString()} transactions · <span className="font-semibold text-slate-100">{fmtUsd(current.summary.spent)} spent</span> · <span className="font-semibold text-emerald-300">{fmtUsd(current.summary.income)} in</span>
          </> : "Loading transactions…"}
        </p>
        <p className="text-xs leading-4 text-slate-400">
          Settled totals · net of refunds · excludes transfers
          {current?.summary.pending_count
            ? ` · ${current.summary.pending_count} pending`
            : ""}
        </p>
      </section>
      <section
        aria-label="Transactions"
        className="txn-list rounded-xl border border-slate-800 bg-slate-900 p-4"
      >
        {!current ? (
          <Spinner />
        ) : current.transactions.length === 0 ? (
          <EmptyState>No matching transactions.</EmptyState>
        ) : (
          <>
            <div className="md:hidden">
              {groups.map(([day, txns]) => (
                <section key={day} aria-label={dayLabel(day)}>
                  <div className="txn-day sticky z-10 flex items-center justify-between gap-2 border-y border-slate-800 bg-slate-950 px-4 py-2 text-xs">
                    <h2 className="font-semibold">{dayLabel(day)}</h2>
                    <span
                      title="Net account movement; settled only"
                      className="text-slate-400 tabular-nums"
                    >
                      {(current.days[day] ?? 0) > 0
                        ? "+"
                        : (current.days[day] ?? 0) < 0
                          ? "−"
                          : ""}
                      {fmtUsd(Math.abs(current.days[day] ?? 0))} net
                    </span>
                  </div>
                  <ul className="divide-y divide-slate-800/60">
                    {txns.map((t) => (
                      <li key={t.transaction_id} className="px-4 py-1">
                        <TransactionRow t={t} together={together} categories={categories} onClick={() => setDetail(t)} onRecategorized={saved} />
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-slate-400">
                    <th className="py-2">Merchant</th>
                    <th>Account</th>
                    {together && <th>Owner</th>}
                    <th>Category</th>
                    <th className="text-right">Amount</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {groups.map(([day, txns]) => (
                    <Fragment key={day}>
                      <tr className="bg-slate-950/70">
                        <th colSpan={together ? 5 : 4} scope="rowgroup" className="px-2 py-2 text-left text-xs font-semibold">
                          <span>{dayLabel(day)}</span>
                          {Boolean(current.days[day]) && <span title="Net account movement; settled only" className="ml-3 font-normal text-slate-400 tabular-nums">
                            {current.days[day] > 0 ? "+" : "−"}
                            {fmtUsd(Math.abs(current.days[day]))} net
                          </span>}
                        </th>
                      </tr>
                      {txns.map((t) => {
                        const excluded = isExcludedFromTotals(t);
                        return <tr key={t.transaction_id} data-transaction-id={t.transaction_id} className="h-11">
                      <td className={`max-w-[16rem] truncate pr-2 ${excluded ? "text-slate-500" : ""}`}>
                        <button
                          className="flex max-w-full items-center gap-1 truncate text-left"
                          onClick={() => setDetail(t)}
                        >
                          {excluded && <span aria-hidden="true" className="shrink-0">⇄</span>}
                          {excluded && <span className="sr-only">transfer</span>}
                          <span className="truncate">{displayName(t.merchant_name || t.name)}</span>
                          {Boolean(t.pending) && <span className="shrink-0 rounded bg-amber-500/15 px-1.5 py-0.5 text-xs font-medium text-amber-200">Pending</span>}
                        </button>
                      </td>
                      <td className="text-slate-400">
                        {displayName(t.account_name)}
                        {t.mask ? ` ····${t.mask}` : ""}
                      </td>
                      {together && (
                        <td>
                          <Owner id={t.person_id} />
                        </td>
                      )}
                      <td>
                        {t.effective_business && <span className="mr-1 rounded-full bg-sky-500/15 px-1.5 py-0.5 text-xs font-medium text-sky-300">Business</span>}
                        <button
                          onClick={() => setEditing(t)}
                          title={`Category source: ${t.category_provenance}`}
                          className="rounded-full px-2 text-xs text-slate-300 first:-ml-2"
                        >
                          {t.display_label}
                        </button>
                      </td>
                      <td className="text-right">
                        <Amount t={t} />
                      </td>
                    </tr>;
                      })}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
        {mobile && current && (
          <div
            ref={sentinel}
            className="px-4 py-3 text-center text-xs text-slate-400"
          >
            {loadingMore ? (
              <span role="status">Loading more…</span>
            ) : current.has_more ? (
              <button
                onClick={() => void loadMore()}
                className="rounded-lg bg-slate-800 px-4"
              >
                Load more
              </button>
            ) : current.transactions.length > 0 ? (
              "All transactions loaded"
            ) : (
              ""
            )}
          </div>
        )}
        <div className="mt-3 hidden justify-between text-sm md:flex">
          <button
            disabled={page === 0 || !current}
            onClick={() => setPage((p) => p - 1)}
            className="rounded-lg px-3 text-slate-300 disabled:opacity-40"
          >
            ← Newer
          </button>
          <button
            disabled={!current?.has_more}
            onClick={() => setPage((p) => p + 1)}
            className="rounded-lg px-3 text-slate-300 disabled:opacity-40"
          >
            Older →
          </button>
        </div>
      </section>
      {mobile && showFilters && (
        <Sheet title="Filters" onClose={() => setShowFilters(false)}>
          {filters}
          {activeFilters > 0 && <button onClick={saveFilter} className="mt-4 min-h-11 w-full rounded-lg bg-slate-800 px-3 text-sm text-emerald-300">Save current filters</button>}
          {savedFilters.length > 0 && <div className="mt-4 space-y-2"><p className="text-xs font-medium text-slate-400">Saved filters</p>{savedFilters.map((f) => <div key={f.name} className="flex min-h-11 items-center justify-between gap-2 rounded-lg bg-slate-800 px-3 text-sm"><button onClick={() => { applyFilter(f.value); setShowFilters(false); }} className="min-h-11 flex-1 text-left">{f.name}</button><button aria-label={`Delete ${f.name}`} onClick={() => deleteFilter(f.name)} className="min-h-11 px-2 text-slate-400">Delete</button></div>)}</div>}
          <button
            className="mt-4 w-full rounded-lg bg-emerald-700 px-4"
            onClick={() => setShowFilters(false)}
          >
            Show results
          </button>
        </Sheet>
      )}
      {ruleBatch && <p role="status" className="rounded-lg bg-slate-800 p-3">Rule saved. <button className="min-h-11 text-emerald-300" onClick={() => void undoChange(ruleBatch).then(() => { setRuleBatch(""); saved(); })}>Undo</button></p>}
      {detail && (
        <TransactionDetail
          key={detail.transaction_id}
          txn={detail}
          categories={categories}
          onClose={() => setDetail(null)}
          onSaved={saved}
          onRuleSaved={batch => { setRuleBatch(batch); saved(); }}
        />
      )}
      {editing && (
        <CategoryPicker
          txn={editing}
          categories={categories}
          onClose={() => setEditing(null)}
          onSaved={saved}
        />
      )}
    </div>
      </div>
  );
}
