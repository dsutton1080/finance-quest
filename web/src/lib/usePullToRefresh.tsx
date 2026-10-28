import { useEffect, useRef, useState } from "react";

export const PULL_THRESHOLD = 70;
export const pullDistance = (distance: number) => Math.max(0, distance) * 0.5;
export const shouldEngagePull = (dx: number, dy: number) =>
  dy > 6 && dy > Math.abs(dx) * 1.5;

/** A deliberately window-level gesture: pages retain normal scrolling until a pull wins. */
export function usePullToRefresh(onRefresh: () => Promise<void>) {
  const [distance, setDistance] = useState(0);
  const [refreshing, setRefreshing] = useState(false);
  const [pulling, setPulling] = useState(false);
  const [settling, setSettling] = useState(false);
  const distanceRef = useRef(0);
  const start = useRef<{ x: number; y: number; engaged: boolean } | null>(null);
  const refresh = useRef(onRefresh);
  refresh.current = onRefresh;

  useEffect(() => {
    const isIgnored = (target: EventTarget | null) => {
      const el = target instanceof Element ? target : null;
      return Boolean(el?.closest("dialog[open], [role=dialog], input, textarea, select, [contenteditable=true]"));
    };
    const down = (event: TouchEvent) => {
      if (refreshing || window.scrollY > 0 || event.touches.length !== 1 || isIgnored(event.target)) return;
      const touch = event.touches[0];
      start.current = { x: touch.clientX, y: touch.clientY, engaged: false };
    };
    const move = (event: TouchEvent) => {
      const state = start.current;
      if (!state || event.touches.length !== 1) return;
      const touch = event.touches[0], dx = touch.clientX - state.x, dy = touch.clientY - state.y;
      if (!state.engaged) {
        if (!shouldEngagePull(dx, dy)) {
          if (Math.abs(dx) > 10 || dy < -6) start.current = null;
          return;
        }
        state.engaged = true;
        setPulling(true);
      }
      event.preventDefault();
      const nextDistance = pullDistance(dy);
      distanceRef.current = nextDistance;
      setDistance(nextDistance);
    };
    const end = () => {
      const state = start.current;
      start.current = null;
      const ready = Boolean(state?.engaged && distanceRef.current >= PULL_THRESHOLD);
      setPulling(false);
      const settle = () => {
        // Keep a transform only for the release animation. At rest this wrapper
        // must not become a transformed containing block for sticky children.
        setSettling(true);
        window.requestAnimationFrame(() => {
          distanceRef.current = 0;
          setDistance(0);
          window.setTimeout(() => setSettling(false), 180);
        });
      };
      if (!ready || refreshing) {
        settle();
        return;
      }
      setRefreshing(true);
      void refresh.current().finally(() => {
        setRefreshing(false);
        settle();
      });
    };
    window.addEventListener("touchstart", down, { passive: true });
    window.addEventListener("touchmove", move, { passive: false });
    window.addEventListener("touchend", end, { passive: true });
    window.addEventListener("touchcancel", end, { passive: true });
    return () => {
      window.removeEventListener("touchstart", down);
      window.removeEventListener("touchmove", move);
      window.removeEventListener("touchend", end);
      window.removeEventListener("touchcancel", end);
    };
  }, [refreshing]);
  return { distance, refreshing, pulling, settling };
}

export function PullToRefreshIndicator({ distance, refreshing }: { distance: number; refreshing: boolean }) {
  if (!distance && !refreshing) return null;
  const ready = distance >= PULL_THRESHOLD;
  const gapOffset = Math.max(0, (Math.min(distance, 90) - 32) / 2);
  return <div className="pull-indicator" style={{ transform: `translate(-50%, ${gapOffset}px)` }} role="status" aria-live="polite">
    <span className={refreshing ? "pull-spinner" : ""}>{refreshing ? "↻" : ready ? "↑" : "↓"}</span>
    <span className="sr-only">{refreshing ? "Refreshing" : ready ? "Release to refresh" : "Pull to refresh"}</span>
  </div>;
}
