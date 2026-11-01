// Household dates are stable even for a phone travelling outside its home zone.
export const householdDay = (d = new Date()) =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Chicago",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(d);
export function dayLabel(day: string) {
  const today = householdDay();
  const yesterday = new Date(
    new Date(`${today}T12:00:00Z`).getTime() - 86400000,
  )
    .toISOString()
    .slice(0, 10);
  if (day === today) return "Today";
  if (day === yesterday) return "Yesterday";
  return new Date(`${day}T12:00:00`).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    ...(day.slice(0, 4) !== today.slice(0, 4)
      ? { year: "numeric" as const }
      : {}),
  });
}

export function dueLabel(day: string, today = householdDay()) {
  const distance = Math.round(
    (Date.parse(`${day}T12:00:00Z`) - Date.parse(`${today}T12:00:00Z`)) /
      86400000,
  );
  if (distance === 0) return "Today";
  if (distance === 1) return "Tomorrow";
  return new Date(`${day}T12:00:00`).toLocaleDateString(
    "en-US",
    distance < 7 && day.slice(0, 7) === today.slice(0, 7)
      ? { weekday: "short" }
      : { month: "short", day: "numeric" },
  );
}

/** First and last calendar day of a YYYY-MM month. */
export function monthBounds(month: string): [string, string] {
  const [y, m] = month.split("-").map(Number);
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return [`${month}-01`, `${month}-${String(last).padStart(2, "0")}`];
}

export const monthLabel = (month: string) =>
  new Date(`${month}-01T12:00:00`).toLocaleDateString("en-US", {
    month: "long",
    year: "numeric",
  });

export const currentMonth = () => householdDay().slice(0, 7);

/** Shift a YYYY-MM month by one calendar month. */
export function previousMonth(month: string) {
  const [year, calendarMonth] = month.split("-").map(Number);
  return `${calendarMonth === 1 ? year - 1 : year}-${String(
    calendarMonth === 1 ? 12 : calendarMonth - 1,
  ).padStart(2, "0")}`;
}

/** "Sep 12–16, 2026", "Sep 28 – Oct 3, 2026", "Dec 30, 2026 – Jan 2, 2027". */
export function dateRangeLabel(start: string, end: string) {
  const d = (s: string, o: Intl.DateTimeFormatOptions) =>
    new Date(`${s}T12:00:00`).toLocaleDateString("en-US", o);
  const md = { month: "short", day: "numeric" } as const;
  const year = end.slice(0, 4);
  if (start === end) return `${d(start, md)}, ${year}`;
  if (start.slice(0, 4) !== year)
    return `${d(start, { ...md, year: "numeric" })} – ${d(end, { ...md, year: "numeric" })}`;
  if (start.slice(0, 7) === end.slice(0, 7))
    return `${d(start, md)}–${Number(end.slice(8))}, ${year}`;
  return `${d(start, md)} – ${d(end, md)}, ${year}`;
}

/** Shift a YYYY-MM-DD calendar day by whole days. */
export const addDays = (day: string, n: number) =>
  new Date(Date.parse(`${day}T12:00:00Z`) + n * 86400000).toISOString().slice(0, 10);
