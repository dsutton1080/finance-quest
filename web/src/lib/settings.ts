import { householdDay, dayLabel } from "./dates.js";

type Connection = {
  status: string;
  last_sync_status: string | null;
  last_sync_at: string | null;
};
export function connectionNeedsAttention(item: Connection) {
  return (
    item.status !== "ok" ||
    (item.last_sync_status !== null && item.last_sync_status !== "ok")
  );
}
export function connectionSummary(items: Connection[]) {
  const attention = items.filter(connectionNeedsAttention).length;
  const missing = items.filter((i) => !i.last_sync_at).length;
  const known = items
    .map((i) => i.last_sync_at)
    .filter((s): s is string => Boolean(s));
  return {
    attention,
    missing,
    syncedThrough: missing
      ? null
      : (known.sort((a, b) => Date.parse(a) - Date.parse(b))[0] ?? null),
  };
}
export function syncLabel(value: string | null, now = new Date()) {
  if (!value) return "Not synced yet";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "Sync time unavailable";
  const day = householdDay(date),
    today = householdDay(now);
  const yesterday = new Date(Date.parse(`${today}T12:00:00Z`) - 86400000)
    .toISOString()
    .slice(0, 10);
  const label =
    day === today ? "Today" : day === yesterday ? "Yesterday" : dayLabel(day);
  return `${label}, ${date.toLocaleTimeString("en-US", { timeZone: "America/Chicago", hour: "numeric", minute: "2-digit" })}`;
}

export function failedOperations(value: unknown): number {
  if (!value || typeof value !== "object") return 0;
  const result = value as { results?: unknown; refresh?: unknown };
  const rows = Array.isArray(result.results)
    ? result.results
    : Array.isArray(result.refresh)
      ? result.refresh
      : [];
  return rows.filter(
    (row) =>
      row &&
      typeof row === "object" &&
      typeof row.status === "string" &&
      row.status !== "ok",
  ).length;
}

export function validNotificationTopic(value: string) {
  return /^[A-Za-z0-9_-]{0,120}$/.test(value);
}
