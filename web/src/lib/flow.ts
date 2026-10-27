import { householdDay } from "./dates.js";
export type FlowRange = { start: string; end: string };
const iso = (date: Date) => date.toISOString().slice(0, 10);
export function defaultFlowPeriod(now = new Date()) {
  return Number(householdDay(now).slice(8)) < 7 ? "last" : "month";
}
/** Use UTC calendar arithmetic over the household's date, never the device's zone. */
export function flowPeriod(period: string, now = new Date()): FlowRange {
  const today = householdDay(now);
  const [y, m] = today.split("-").map(Number);
  const first = (year: number, month: number) =>
    iso(new Date(Date.UTC(year, month - 1, 1)));
  if (period === "last")
    return {
      start: first(y, m - 1),
      end: iso(new Date(Date.UTC(y, m - 1, 0))),
    };
  if (period === "three") return { start: first(y, m - 2), end: today };
  if (period === "year") return { start: first(y, 1), end: today };
  if (period === "twelve") return { start: first(y, m - 11), end: today };
  return { start: first(y, m), end: today };
}
export function validFlowRange(range: FlowRange) {
  const valid = (day: string) =>
    /^\d{4}-\d{2}-\d{2}$/.test(day) &&
    Number.isFinite(Date.parse(day + "T12:00:00Z")) &&
    iso(new Date(day + "T12:00:00Z")) === day;
  return valid(range.start) && valid(range.end) && range.start <= range.end;
}
export function flowRangeLabel(range: FlowRange) {
  const [startYear, startMonth] = range.start.split("-");
  const [endYear, endMonth] = range.end.split("-");
  const date = (day: string, year = false) =>
    new Date(day + "T12:00:00Z").toLocaleDateString("en-US", {
      timeZone: "UTC",
      month: "short",
      day: "numeric",
      ...(year ? { year: "numeric" as const } : {}),
    });
  if (startYear === endYear && startMonth === endMonth)
    return `${date(range.start)}–${Number(range.end.slice(8))}, ${endYear}`;
  return `${date(range.start, startYear !== endYear)} – ${date(range.end, true)}`;
}
export function flowTransactionUrl(
  row: { flows: string[]; categories: string[] },
  range: FlowRange,
  scope: { books: "business" } | { person: number | null },
) {
  const query = new URLSearchParams({
    start: range.start,
    end: range.end,
    flows: row.flows.join(","),
  });
  if (row.categories.length === 1) query.set("category", row.categories[0]);
  if (row.categories.length > 1)
    query.set("categories", row.categories.join(","));
  if ("books" in scope) query.set("books", scope.books);
  else
    query.set(
      "person",
      scope.person === null ? "together" : String(scope.person),
    );
  return `/transactions?${query}`;
}
export function splitFlowRows<T extends { flows: string[]; amount: number }>(
  rows: T[],
) {
  const isSpending = (r: T) =>
    r.flows.some((f) => f === "spending" || f === "card_payment_unlinked");
  return {
    spending: rows.filter((r) => isSpending(r) && r.amount >= 0),
    refunds: rows.filter((r) => isSpending(r) && r.amount < 0),
    movements: rows.filter((r) => !isSpending(r)),
  };
}
