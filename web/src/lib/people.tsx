import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { BUSINESS, getAppSettings, getPeople, Person, PersonScope } from "./api";

// Same model as the fasting app: each device remembers whose it is ("me",
// set once via the picker or a ?me=<name|id> link) and opens on that
// person's tab. `view` is a person ID, null for Together, or BUSINESS.
// Business is shared regardless of this device's person. No logins — this is a household selector, not access control.
const ME_KEY = "fq.me";

type PeopleState = {
  people: Person[];
  loaded: boolean;
  error: string;
  businessLabel: string;
  me: number | null;
  view: PersonScope;
  setView: (v: PersonScope) => void;
  setMe: (id: number) => void;
  person: (id: number | null | undefined) => Person | undefined;
  reload: () => void;
};

const Ctx = createContext<PeopleState | null>(null);

export function PeopleProvider({ children }: { children: ReactNode }) {
  const [error,setError] = useState("");
  const [people, setPeople] = useState<Person[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [businessLabel, setBusinessLabel] = useState("Business");
  const [me, setMeState] = useState<number | null>(() => Number(localStorage.getItem(ME_KEY)) || null);
  const [view, setView] = useState<PersonScope>(me);

  const reload = useCallback(() => {
    setError("");
    getAppSettings().then((r) => setBusinessLabel(r.business_label)).catch((e: Error)=>setError(e.message));
    getPeople()
      .then((r) => {
        setPeople(r.people);
        const q = new URLSearchParams(window.location.search).get("me");
        if (q) {
          const hit = r.people.find((p) => String(p.id) === q || p.name.toLowerCase() === q.toLowerCase());
          if (hit) {
            localStorage.setItem(ME_KEY, String(hit.id));
            setMeState(hit.id);
            setView(hit.id);
          }
          const url = new URL(window.location.href);
          url.searchParams.delete("me");
          window.history.replaceState(null, "", url.toString());
        }
      })
      .catch((e: Error)=>setError(e.message))
      .finally(() => setLoaded(true));
  }, []);
  useEffect(reload, [reload]);

  // A remembered profile that no longer exists falls back to the picker.
  useEffect(() => {
    if (loaded && me != null && people.length && !people.some((p) => p.id === me)) {
      localStorage.removeItem(ME_KEY);
      setMeState(null);
      setView(null);
    }
  }, [loaded, me, people]);

  const value = useMemo<PeopleState>(() => ({
    people,
    loaded,
    error,
    businessLabel,
    me,
    view,
    setView,
    setMe: (id: number) => {
      localStorage.setItem(ME_KEY, String(id));
      setMeState(id);
      setView(id);
    },
    person: (id) => people.find((p) => p.id === id),
    reload,
  }), [people, loaded, error, businessLabel, me, view, reload]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function usePeople(): PeopleState {
  const v = useContext(Ctx);
  if (!v) throw new Error("usePeople outside PeopleProvider");
  return v;
}

/** Small colored name tag, shown next to rows in the Together view. */
export function Owner({ id, className = "" }: { id: number | null | undefined; className?: string }) {
  const { person } = usePeople();
  const p = person(id);
  if (!p) return null;
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap text-xs text-slate-400 ${className}`}>
      <i className="inline-block h-2 w-2 rounded-full" style={{ background: p.color }} />
      {p.name}
    </span>
  );
}

/** Stable household order on every device, then Together and shared Business. */
export function PersonTabs() {
  const { people, businessLabel, view, setView, error, reload } = usePeople();
  if (error) return <div role="alert" className="text-sm text-red-200">{error}<button className="ml-2 rounded bg-slate-800 px-3" onClick={reload}>Retry</button></div>;
  if (people.length < 2) return null;
  const ordered = [...people].sort((a, b) => a.id - b.id);
  const tab = (key: string, active: boolean, onClick: () => void, dot: ReactNode, label: string) => (
    <button
      key={key}
      aria-pressed={active}
      onClick={onClick}
      className={`flex min-h-11 min-w-0 flex-1 items-center justify-center gap-1 rounded-full border px-1 py-2 text-xs font-medium sm:flex-none sm:px-4 sm:text-sm md:min-h-9 md:py-1 md:px-3 ${
        active ? "border-slate-100 bg-slate-100 text-slate-900" : "border-slate-700 text-slate-300 hover:bg-slate-800"
      }`}
    >
      <span className="hidden shrink-0 sm:inline-flex">{dot}</span>
      <span className="truncate">{label}</span>
    </button>
  );
  return (
    <div role="group" aria-label="Whose finances" className="flex gap-1 sm:gap-2">
      {ordered.map((p) =>
        tab(String(p.id), view === p.id, () => setView(p.id),
          <i className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: p.color }} />, p.name))}
      {tab("together", view === null, () => setView(null),
        <i className="inline-block h-2.5 w-4 rounded"
          style={{ background: `linear-gradient(90deg, ${ordered[0].color} 50%, ${ordered[1].color} 50%)` }} />,
        "Together")}
      {tab("business", view === BUSINESS, () => setView(BUSINESS), null, businessLabel)}
    </div>
  );
}

/** First visit on a device: who is this phone for? */
export function PersonPicker() {
  const { people, loaded, me, setMe } = usePeople();
  const dialog = useRef<HTMLDialogElement>(null);
  const open = loaded && me == null && people.length >= 2;
  useEffect(() => {
    const el = dialog.current;
    if (!el) return;
    if (open && !el.open) el.showModal();
    if (!open && el.open) el.close();
    if (open) el.querySelector<HTMLButtonElement>("button")?.focus();
  }, [open]);
  if (!loaded || people.length < 2) return null;
  return (
      <dialog ref={dialog} aria-labelledby="pickerTitle" onCancel={(e) => e.preventDefault()}
        onKeyDown={(e) => {
          if (e.key !== "Tab") return;
          const buttons = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>("button:not([disabled])"));
          const first = buttons[0], last = buttons[buttons.length - 1];
          if (first && last && ((e.shiftKey && document.activeElement === first) || (!e.shiftKey && document.activeElement === last))) {
            e.preventDefault();
            (e.shiftKey ? last : first).focus();
          }
        }}
        className="fixed inset-x-4 bottom-4 m-0 w-auto max-w-sm rounded-2xl border border-slate-700 bg-slate-900 p-5 text-slate-100 backdrop:bg-black/60 sm:inset-x-0 sm:bottom-auto sm:top-1/2 sm:mx-auto sm:-translate-y-1/2">
        <h2 id="pickerTitle" className="text-lg font-semibold">Who's using this device?</h2>
        <p className="mt-1 text-sm text-slate-400">
          It'll open on your tab. You can still see everyone's, and change this in Settings.
        </p>
        <div className="mt-4 flex flex-col gap-2">
          {people.map((p) => (
            <button key={p.id} onClick={() => setMe(p.id)}
              className="flex items-center gap-3 rounded-xl border border-slate-700 bg-slate-800 px-4 py-3 text-left font-semibold hover:border-slate-500">
              <span className="grid h-8 w-8 place-items-center rounded-full text-sm text-white" style={{ background: p.color }}>
                {p.name.charAt(0).toUpperCase()}
              </span>
              {p.name}
            </button>
          ))}
        </div>
      </dialog>
  );
}
