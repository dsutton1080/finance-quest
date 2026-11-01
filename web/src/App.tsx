import { useBalanceVisibility } from "./lib/useBalanceVisibility";
import { setBalancesHidden } from "./lib/display";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { NavLink, Route, Routes, Link, useLocation, useNavigate } from "react-router-dom";
import { BUSINESS, getItems, Item } from "./lib/api";
import Icon, { IconName } from "./components/Icon";
import Dashboard from "./pages/Dashboard";
import { PersonPicker, PersonTabs, usePeople } from "./lib/people";
import { LoadingState, PageState } from "./components/PageState";
import { useSheetDismissGesture } from "./components/Sheet";

const BusinessReports = lazy(() => import("./pages/BusinessDashboard"));
const Flow = lazy(() => import("./pages/Flow"));
const Transactions = lazy(() => import("./pages/Transactions"));
const Recurring = lazy(() => import("./pages/Recurring"));
const Budgets = lazy(() => import("./pages/Budgets"));
const NetWorth = lazy(() => import("./pages/NetWorth"));
const Settings = lazy(() => import("./pages/Settings"));
const Cleanup = lazy(() => import("./pages/Cleanup"));
const Ask = lazy(() => import("./pages/Ask"));
const Goals = lazy(() => import("./pages/Goals"));
const Recap = lazy(() => import("./pages/Recap"));
const Events = lazy(() => import("./pages/Events"));
const EventPage = lazy(() => import("./pages/EventDetail"));
const NAV = [
  { to: "/", label: "Dashboard", icon: "dashboard" },
  { to: "/transactions", label: "Transactions", icon: "transactions" },
  { to: "/flow", label: "Flow", icon: "flow" },
  { to: "/ask", label: "Ask", icon: "ask" },
  { to: "/recurring", label: "Recurring" },
  { to: "/budgets", label: "Budgets" },
  { to: "/events", label: "Events" },
  { to: "/networth", label: "Net worth" },
  { to: "/goals", label: "Goals" },
  { to: "/recap", label: "Recap" },
  { to: "/settings", label: "Settings" },
  { to: "/cleanup", label: "Clean up" },
];

export default function App() {
  const hidden = useBalanceVisibility();
  useEffect(() => { document.documentElement.dataset.balancesHidden = String(hidden); }, [hidden]);
  const [connectionError, setConnectionError] = useState("");
  const [connectionRevision, setConnectionRevision] = useState(0);
  const [broken, setBroken] = useState<Item[]>([]);
  const [more, setMore] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { view } = usePeople();
  const sheet = useRef<HTMLDialogElement>(null);
  const moreDismissGesture = useSheetDismissGesture(sheet, () => setMore(false));
  const initialRoute = useRef(true);
  useEffect(() => {
    if (!initialRoute.current) return;
    initialRoute.current = false;
    if (location.pathname !== "/") return;
    const home = localStorage.getItem("fq.homeTab");
    if (home && ["/transactions", "/budgets", "/ask"].includes(home)) navigate(home, { replace: true });
  }, [location.pathname, navigate]);
  useEffect(() => {
    const header = document.getElementById("app-header");
    if (!header) return;
    const observer = new ResizeObserver(() =>
      document.documentElement.style.setProperty(
        "--app-header-height",
        `${header.getBoundingClientRect().height}px`,
      ),
    );
    observer.observe(header, { box: "border-box" });   // padding includes the status-bar inset
    return () => observer.disconnect();
  }, []);
  const moreButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    getItems()
      .then((r) => setBroken(r.items.filter((i) => i.status !== "ok")))
      .catch((e: Error) => setConnectionError(e.message));
  }, [connectionRevision]);
  useEffect(() => {
    setMore(false);
  }, [location.pathname]);
  useEffect(() => {
    if (more) sheet.current?.showModal();
    else if (sheet.current?.open) sheet.current.close();
  }, [more]);
  return (
    <div className="app-shell min-h-screen">
      <header
        id="app-header"
        className="sticky top-0 z-40 border-b border-slate-800 bg-slate-900/95 backdrop-blur"
      >
        {/* Phone: brand + eye, then people. Desktop: brand, people and eye share one row, nav below. */}
        <div className="mx-auto grid max-w-6xl grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 px-4 py-3 md:grid-cols-[minmax(0,1fr)_auto_auto] md:gap-x-3 md:gap-y-1 md:pb-1 md:pt-2">
          <div className="flex min-w-0 items-center gap-2"><Link to="/" className="inline-flex min-h-11 shrink-0 items-center text-lg font-bold text-emerald-300">Finance Quest</Link><SyncChip /></div>
          <button aria-label={hidden ? "Show balances" : "Hide balances"} aria-pressed={hidden} onClick={() => setBalancesHidden(!hidden)} className="grid min-h-11 min-w-11 place-items-center rounded-lg text-slate-300 hover:bg-slate-800 md:col-start-3 md:row-start-1"><Icon name={hidden ? "eye-off" : "eye"} /></button>
          <nav
            aria-label="Main navigation"
            className="-ml-3 hidden flex-wrap gap-0.5 md:col-span-full md:row-start-2 md:flex"
          >
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.to === "/"}
                className={({ isActive }) =>
                  `inline-flex min-h-9 items-center rounded-md px-3 text-sm ${isActive ? "bg-emerald-500/15 text-emerald-300" : "text-slate-300 hover:bg-slate-800"}`
                }
              >
                {n.label}
              </NavLink>
            ))}
          </nav>
          <div className="header-people col-span-2 md:col-span-1 md:col-start-2 md:row-start-1"><PersonTabs /></div>
        </div>
      </header>
      <PersonPicker />
      {connectionError && (
        <div
          role="alert"
          className="mx-4 rounded-lg border border-red-800 p-3 text-sm text-red-200"
        >
          {connectionError}
          <button
            onClick={() => {
              setConnectionError("");
              setConnectionRevision((n) => n + 1);
            }}
            className="ml-2 min-h-11 rounded bg-slate-800 px-3"
          >
            Retry
          </button>
        </div>
      )}
      {broken.length > 0 && (
        <div className="border-b border-amber-700 bg-amber-900/40 p-3 text-center text-sm text-amber-200">
          {broken.map((i) => i.institution_name ?? "Bank").join(", ")} needs
          attention —{" "}
          <Link className="underline" to="/settings">
            reconnect in Settings
          </Link>
        </div>
      )}
      <main className="page-main mx-auto max-w-6xl min-w-0 px-4 py-5 pb-28 md:pb-6">
        <PageState key={`${location.pathname}:${view}`}>
          <Suspense fallback={<LoadingState />}>
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/business" element={view === BUSINESS ? <BusinessReports /> : <Dashboard />} />
              <Route path="/flow" element={<Flow />} />
              <Route path="/transactions" element={<Transactions />} />
              <Route path="/recurring" element={<Recurring />} />
              <Route path="/budgets" element={<Budgets />} />
              <Route path="/networth" element={<NetWorth />} />
              <Route path="/goals" element={<Goals />} />
              <Route path="/events" element={<Events />} />
              <Route path="/events/:id" element={<EventPage />} />
              <Route path="/recap" element={<Recap />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="/ask" element={<Ask />} />
              <Route path="/cleanup" element={<Cleanup />} />
              <Route
                path="*"
                element={
                  <p>
                    Page not found. <Link to="/">Go to Dashboard</Link>
                  </p>
                }
              />
            </Routes>
          </Suspense>
        </PageState>
      </main>
      <nav
        aria-label="Mobile navigation"
        className="mobile-nav fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-slate-700 bg-slate-900 md:hidden"
      >
        {NAV.slice(0, 4).map((n) => (
          <NavLink
            key={n.to}
            to={n.to}
            end={n.to === "/"}
            className={({ isActive }) =>
              `flex min-h-16 min-w-0 flex-col items-center justify-center gap-1 px-0.5 text-xs ${isActive ? "text-emerald-300" : "text-slate-300"}`
            }
          >
            <Icon name={n.icon as IconName} />
            {n.label}
          </NavLink>
        ))}
        <button
          ref={moreButton}
          aria-label="More pages"
          aria-expanded={more}
          aria-haspopup="dialog"
          onClick={() => setMore(true)}
          className={`flex min-h-16 flex-col items-center justify-center gap-1 text-xs ${NAV.slice(4).some((n) => n.to === location.pathname || location.pathname.startsWith(`${n.to}/`)) ? "text-emerald-300" : "text-slate-300"}`}
        >
          <Icon name="more" />
          More
        </button>
      </nav>
      <dialog
        ref={sheet}
        onKeyDown={(e) => {
          if (e.key !== "Tab") return;
          const targets = Array.from(
            e.currentTarget.querySelectorAll<HTMLElement>(
              "a[href],button:not([disabled])",
            ),
          ).filter((el) => el.getClientRects().length > 0);
          const first = targets[0],
            last = targets[targets.length - 1];
          if (
            first &&
            last &&
            ((e.shiftKey && document.activeElement === first) ||
              (!e.shiftKey && document.activeElement === last))
          ) {
            e.preventDefault();
            (e.shiftKey ? last : first).focus();
          }
        }}
        onCancel={() => setMore(false)}
        onClose={() => {
          setMore(false);
          moreButton.current?.focus();
        }}
        onClick={(e) => {
          if (e.target === sheet.current) setMore(false);
        }}
        {...moreDismissGesture}
        aria-labelledby="more-title"
        className="more-sheet fixed inset-x-0 bottom-0 m-0 w-full max-w-none rounded-t-2xl border border-slate-700 bg-slate-900 p-4 text-slate-100 backdrop:bg-black/60"
      >
        <div data-sheet-drag-handle className="-mx-4 -mt-3 mb-2 flex justify-center py-2 sm:hidden">
          <span className="h-1 w-10 rounded-full bg-slate-600" />
        </div>
        <div data-sheet-drag-handle className="mb-2 flex items-center justify-between">
          <h2 id="more-title" className="text-lg font-semibold">
            More
          </h2>
          <button
            autoFocus
            aria-label="Close More pages"
            className="min-h-11 min-w-11 rounded-lg bg-slate-800"
            onClick={() => setMore(false)}
          >
            <Icon name="close" className="mx-auto h-5 w-5" />
          </button>
        </div>
        <nav aria-label="More pages" className="grid grid-cols-2 gap-2">
          {NAV.slice(4).map((n) => (
            <Link
              key={n.to}
              to={n.to}
              onClick={() => setMore(false)}
              className="flex min-h-14 items-center rounded-lg bg-slate-800 px-3 text-sm"
            >
              {n.label}
            </Link>
          ))}
        </nav>
      </dialog>
    </div>
  );
}

function SyncChip() {
  const [items, setItems] = useState<Item[]>([]);
  useEffect(() => { getItems().then((r) => setItems(r.items)).catch(() => undefined); }, []);
  const stamps = items.map((i) => i.last_sync_at && Date.parse(i.last_sync_at)).filter((x): x is number => Boolean(x && Number.isFinite(x)));
  if (!items.length || !stamps.length) return null;
  const age = Math.max(0, Date.now() - Math.min(...stamps));
  const hours = Math.floor(age / 3600000);
  const label = age < 60000 ? "Synced now" : age < 3600000 ? `Synced ${Math.floor(age / 60000)}m ago` : `Synced ${hours}h ago`;
  const stale = age > 24 * 3600000 || items.some((i) => i.status !== "ok");
  return <Link to="/settings" className={`min-h-11 truncate py-3 text-xs ${stale ? "text-amber-200" : "text-slate-400"}`}>{label}</Link>;
}
