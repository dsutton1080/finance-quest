import { displayName } from "../lib/display";
import { useBalanceVisibility } from "../lib/useBalanceVisibility";
import { Transaction, fmtUsd } from "../lib/api";
import { usePeople } from "../lib/people";
import { dayLabel } from "../lib/dates";
const palette = [
  "#60a5fa",
  "#a78bfa",
  "#fb923c",
  "#f472b6",
  "#fbbf24",
  "#818cf8",
  "#38bdf8",
  "#e879f9",
];
function tint(t: Transaction) {
  if (t.flow === "income") return "#4ade80";
  if (t.flow !== "spending") return "#94a3b8";
  let h = 0;
  for (const c of t.effective_category) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return palette[h % palette.length];
}
function Amount({ t }: { t: Transaction }) {
  useBalanceVisibility();
  return (
    <span
      className={`whitespace-nowrap font-semibold tabular-nums ${t.flow === "income" ? "text-emerald-300" : t.flow !== "spending" ? "text-slate-400" : ""}`}
    >
      {t.amount < 0 ? "+" : ""}
      {fmtUsd(Math.abs(t.amount))}
    </span>
  );
}

export default function TransactionRow({
  t,
  together,
  onClick,
  showDate = false,
  compactCategory = false,
}: {
  t: Transaction;
  together: boolean;
  onClick: () => void;
  showDate?: boolean;
  compactCategory?: boolean;
}) {
  useBalanceVisibility();
  const { person } = usePeople();
  return (
    <button
      data-transaction-id={t.transaction_id}
      onClick={onClick}
      className="flex w-full items-center gap-3 px-0 py-1.5 text-left hover:bg-slate-800/60"
    >
      <span
        aria-hidden="true"
        className="relative grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-semibold"
        style={{
          backgroundColor: tint(t) + "22",
          color: tint(t),
        }}
      >
        {(t.display_name || t.merchant_name || t.name).charAt(0).toUpperCase()}
        {together && person(t.person_id) && (
          <i
            title={person(t.person_id)?.name}
            className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-slate-900"
            style={{
              background: person(t.person_id)?.color,
            }}
          />
        )}
      </span>
      <span className="min-w-0 flex-1">
        <span className="relative block truncate text-sm font-medium">
          {displayName(t.display_name || t.merchant_name || t.name)}
          {together && (
            <span className="sr-only"> · {person(t.person_id)?.name}</span>
          )}
        </span>
        <span className="mt-0.5 flex min-w-0 items-center gap-1 text-[11px] text-slate-400">
          <span className={`max-w-[55%] truncate ${compactCategory ? "shrink-0" : ""}`} title={t.display_label}>
            {compactCategory && t.display_label === "General Merchandise" ? "Shopping" : t.display_label}
          </span>
          <span>·</span>
          <span className="min-w-0 truncate">
            {displayName(t.account_name.replace(/\b(CLASSIC|COMPLETE|TOTAL)\s+/gi, ""))}
          </span>
          {t.mask && <span className="shrink-0">····{t.mask}</span>}
          {Boolean(t.effective_business) !== Boolean(t.is_business) && (
            <span className="shrink-0 text-[10px] text-sky-300">
              {t.effective_business ? "Business" : "Personal"}
            </span>
          )}
        </span>
      </span>
      <span className="flex shrink-0 flex-col items-end gap-1 text-sm">
        <Amount t={t} />
        <span className="flex items-center gap-1">
          {showDate && (
            <span className="text-[10px] text-slate-400">
              {["Today", "Yesterday"].includes(dayLabel(t.date))
                ? dayLabel(t.date)
                : new Date(`${t.date}T12:00:00`).toLocaleDateString("en-US", {
                    month: "short",
                    day: "numeric",
                  })}
            </span>
          )}
          {Boolean(t.pending) && (
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-200">
              Pending
            </span>
          )}
        </span>
      </span>
    </button>
  );
}
export { Amount };
