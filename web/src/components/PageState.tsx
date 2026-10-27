import { Component, createContext, ReactNode, useContext, useCallback, useState } from "react";

const ErrorContext = createContext<(error: unknown) => void>(() => {});
export const usePageError = () => useContext(ErrorContext);
const RetryContext = createContext<() => void>(() => window.location.reload());
export const usePageRetry = () => useContext(RetryContext);
export function LoadingState() { return <div role="status" aria-label="Loading" className="space-y-3 py-3"><span className="sr-only">Loading…</span><div className="h-5 w-2/3 animate-pulse rounded bg-slate-800"/><div className="h-4 w-full animate-pulse rounded bg-slate-800"/><div className="h-4 w-1/2 animate-pulse rounded bg-slate-800"/></div>; }
export function EmptyState({ children }: { children: ReactNode }) { return <p role="status" className="py-6 text-sm text-slate-400">{children}</p>; }
export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  const fallback = usePageRetry();
  return <div role="alert" className="rounded-lg border border-red-800 bg-red-950/50 p-3 text-sm text-red-200"><p className="break-words">{message}</p><button onClick={retry ?? fallback} className="mt-2 min-h-11 rounded-md bg-slate-800 px-4 text-slate-100">Retry</button></div>;
}
class RenderBoundary extends Component<{children: ReactNode}, {error: string}> {
  state = { error: "" };
  static getDerivedStateFromError(e: Error) { return {error: e.message}; }
  render() { return this.state.error ? <ErrorState message={this.state.error} /> : this.props.children; }
}
/** Remount only the current page on Retry; the household selector stays intact.
 * Read effects report failures through liveGuard so late errors cannot replace a new scope. */
export function PageState({children}: {children: ReactNode}) {
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const retry = () => { setError(""); setRevision(n => n+1); };
  const fail = useCallback((e: unknown) => setError(e instanceof Error ? e.message : String(e)), []);
  return <RetryContext.Provider value={retry}><ErrorContext.Provider value={fail}>{error ? <ErrorState message={error} /> : <RenderBoundary key={revision}>{children}</RenderBoundary>}</ErrorContext.Provider></RetryContext.Provider>;
}
