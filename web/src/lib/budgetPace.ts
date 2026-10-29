import { Budget, fmtUsd } from "./api";

export function paceNote(b: Budget) {
  if (b.projected_spend == null || b.spent <= 0 || b.projected_spend <= b.monthly_limit * 0.8) return null;
  if (b.spent > b.monthly_limit || !b.projected_exceed_date) return `On pace for ${fmtUsd(b.projected_spend)}`;
  const date = new Date(`${b.projected_exceed_date}T12:00:00`);
  return `On pace for ${fmtUsd(b.projected_spend)} · over by ~${date.toLocaleDateString("en-US", { month: "short", day: "numeric" })}`;
}

export function paceTone(b: Budget) {
  return b.projected_exceed_date && b.spent <= b.monthly_limit ? "text-amber-200" : "text-slate-400";
}
