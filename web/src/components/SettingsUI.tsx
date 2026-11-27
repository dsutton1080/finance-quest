import { ReactNode, useEffect, useRef, useState } from "react";
import { liveGuard } from "../lib/api";
import { LoadingState, ErrorState } from "./PageState";

export const fieldClass =
  "mt-1 block w-full min-w-0 rounded-lg border border-slate-600 bg-slate-800 px-3 py-2 text-sm text-slate-100";
export const buttonClass =
  "min-h-11 rounded-lg bg-slate-800 px-3 text-sm font-medium hover:bg-slate-700 disabled:opacity-50";
export const saveClass =
  "min-h-11 rounded-lg bg-emerald-700 px-4 text-sm font-medium text-white hover:bg-emerald-600 disabled:opacity-50";
export function SettingsPanel({
  title,
  children,
}: {
  title?: string;
  children: ReactNode;
}) {
  return (
    <section className="settings-panel">
      {title && <h2 className="mb-3 text-sm font-semibold">{title}</h2>}
      {children}
    </section>
  );
}
export function LoadingRows({ label = "settings" }: { label?: string }) { return <div aria-label={`Loading ${label}`}><LoadingState /></div>; }
export function useSettingsRead<T>(fetcher: () => Promise<T>) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    const guard = liveGuard();
    setError("");
    fetcher()
      .then(guard.ok(setData))
      .catch(guard.ok((e: Error) => setError(e.message)));
    return guard.stop;
  }, [fetcher, revision]);
  return { data, error, retry: () => setRevision((n) => n + 1) };
}
export function ReadFailure({
  error,
  retry,
}: {
  error: string;
  retry: () => void;
}) {
  return <ErrorState message={error} retry={retry} />;
}
/** Guard every mutation result and prevent repeated taps from issuing duplicate writes. */
export function useSettingsAction() {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const live = useRef(true),
    running = useRef(false);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  async function run(fn: () => Promise<unknown>, message: string | (() => string) = "Changes saved.") {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      if (!live.current) return false;
      setNotice(typeof message === "function" ? message() : message);
      return true;
    } catch (e) {
      if (live.current) setError(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      running.current = false;
      if (live.current) setBusy(false);
    }
  }
  return { busy, error, notice, run };
}
export function ActionFeedback({
  error,
  notice,
}: {
  error: string;
  notice: string;
}) {
  return (
    <>
      {error && (
        <p role="alert" className="mt-3 break-words text-sm text-red-200">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="mt-3 text-sm text-emerald-200">
          {notice}
        </p>
      )}
    </>
  );
}
export function Chevron() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="h-4 w-4 shrink-0 text-slate-400"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
    >
      <path d="m9 5 7 7-7 7" />
    </svg>
  );
}
