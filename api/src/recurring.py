from __future__ import annotations

import hashlib
import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from . import db
from .categorize import normalize_merchant
from .merchants import display_name

# Heuristic thresholds — deliberately module constants for unit testing.
CADENCES: list[tuple[str, int, int]] = [
    ("WEEKLY", 6, 8),
    ("BIWEEKLY", 13, 15),
    ("MONTHLY", 28, 33),
    ("QUARTERLY", 84, 97),
    ("ANNUALLY", 350, 380),
]
GAP_TOLERANCE = 0.20          # all gaps within ±20% of median gap
AMOUNT_TOLERANCE_PCT = 0.20   # amounts within 20% of median…
AMOUNT_TOLERANCE_MIN = 3.00   # …or $3, whichever is larger
MIN_OCCURRENCES = 3           # 2 for ANNUALLY
PRICE_INCREASE_THRESHOLD = 1.02
MONTHLY_FACTOR = {
    "WEEKLY": 52 / 12, "BIWEEKLY": 26 / 12, "SEMI_MONTHLY": 2.0,
    "MONTHLY": 1.0, "QUARTERLY": 1 / 3, "SEMI_ANNUALLY": 1 / 6,
    "ANNUALLY": 1 / 12,
}


@dataclass
class Stream:
    stream_id: str
    source: str
    account_id: str | None
    merchant_name: str
    description: str | None
    pfc_primary: str | None
    pfc_detailed: str | None
    frequency: str
    average_amount: float | None
    last_amount: float | None
    previous_amount: float | None
    first_date: str | None
    last_date: str | None
    next_due_date: str | None
    is_active: bool
    charge_amounts: list[float] = field(default_factory=list)


def _classify_gap(median_gap: float) -> str | None:
    for name, lo, hi in CADENCES:
        if lo <= median_gap <= hi:
            return name
    return None


def _price_flags(
    last: float | None, previous: float | None, amounts: list[float] | None = None,
    primary: str | None = None, detailed: str | None = None,
    frequency: str | None = None,
) -> tuple[bool, float | None]:
    """Conservative price signal: a settled increase from a stable baseline.

    Transfers, interest and usage-based utilities are amounts, not unit prices.
    Two prior equal charges (within cents/1%) are required; an arbitrary adjacent
    payment, refund, introductory proration or variable bill is not a baseline.
    """
    if (last is None or previous is None or last <= 0 or previous <= 0
            or frequency not in MONTHLY_FACTOR or not amounts or len(amounts) < 3):
        return False, None
    if primary in {"TRANSFER_OUT", "TRANSFER_IN", "LOAN_PAYMENTS", "INCOME"}:
        return False, None
    if detailed == "BANK_FEES_INTEREST_CHARGE":
        return False, None
    if primary == "RENT_AND_UTILITIES" and detailed not in {
        "RENT_AND_UTILITIES_INTERNET_AND_CABLE", "RENT_AND_UTILITIES_TELEPHONE",
        "RENT_AND_UTILITIES_RENT",
    }:
        return False, None
    baseline = amounts[-3:-1]
    if (any(a <= 0 for a in baseline)
            or abs(baseline[0] - previous) > max(0.02, previous * 0.01)):
        return False, None
    if round(last, 2) > round(previous * PRICE_INCREASE_THRESHOLD, 2):
        return True, round((last - previous) / previous * 100, 1)
    return False, None


def monthly_equivalent(row: dict[str, Any]) -> float | None:
    """Unrounded estimate; callers sum before rounding. Unknown cadence omitted."""
    factor = MONTHLY_FACTOR.get(row["frequency"])
    amount = row.get("last_amount")
    if amount is None:
        amount = row.get("average_amount")
    if (not factor or amount is None or amount <= 0
            or (row.get("flow") or "").startswith("owner_")):
        return None
    return amount * factor


def price_state(conn, row: dict[str, Any]) -> dict[str, Any]:
    """Re-evaluate persisted flags on reads, so old false flags need no sync.

    Stream membership isn't persisted for Plaid. Match the exact normalized
    merchant/account and bound by the stream's dates. If the last settled charge
    doesn't corroborate the stream, withhold the claim rather than guess.
    """
    charges = [dict(t) for t in conn.execute(
        """SELECT amount, date, merchant_name, name FROM transactions
           WHERE account_id = ? AND pending = 0 AND amount > 0
             AND date <= ? AND date >= ? ORDER BY date, transaction_id""",
        (row.get("account_id"), row.get("last_date") or "", row.get("first_date") or "0001-01-01"),
    ) if row["merchant_name"] in {normalize_merchant(t["merchant_name"]), normalize_merchant(t["name"])}]
    corroborated = bool(charges and charges[-1]["date"] == row.get("last_date")
                        and row.get("last_amount") is not None
                        and abs(charges[-1]["amount"] - row["last_amount"]) < 0.005)
    amounts = [t["amount"] for t in charges] if corroborated else []
    previous = amounts[-2] if len(amounts) >= 2 else None
    flag, pct = _price_flags(row.get("last_amount"), previous, amounts,
                             row.get("pfc_primary"), row.get("pfc_detailed"), row["frequency"])
    return {"price_increased": int(flag), "price_increase_pct": pct,
            "previous_amount": previous}


def stream_display_name(conn, row: dict[str, Any]) -> str:
    """Resolve a display label without changing the stream's matching identity.

    Prefer the latest settled charge's merchant on this account. The bank's
    descriptor can be an alias for the normalized merchant stored on a stream.
    Never borrow a similarly named merchant from another account.
    """
    keys = {normalize_merchant(row.get(k)) for k in ('merchant_name', 'description')} - {''}
    charges = conn.execute(
        """SELECT merchant_name, name FROM transactions
           WHERE account_id = ? AND pending = 0 AND amount > 0
             AND date >= ? AND date <= ? ORDER BY date DESC, transaction_id DESC""",
        (row.get('account_id'), row.get('first_date') or '0001-01-01',
         row.get('last_date') or '9999-12-31'),
    )
    for charge in charges:
        if keys.intersection(normalize_merchant(charge[k]) for k in ('merchant_name', 'name')):
            return display_name(charge['merchant_name'] or charge['name'])
    label = display_name(row.get('description') or row.get('merchant_name'))
    return label.title() if label.islower() else label


def local_stream_id(account_id: str, merchant: str, frequency: str) -> str:
    digest = hashlib.sha1(f"{account_id}|{merchant}|{frequency}".encode()).hexdigest()
    return f"local:{digest[:16]}"


def detect_streams(
    transactions: list[dict[str, Any]],
    today: date,
    skip_keys: set[tuple[str, str]] | None = None,
) -> list[Stream]:
    """Deterministic recurring detection over local transactions.

    `transactions` rows need: account_id, amount, date (YYYY-MM-DD), name,
    merchant_name, pending, pfc_primary, pfc_detailed.
    `skip_keys` are (account_id, normalized_merchant) pairs already covered by
    Plaid-sourced streams.
    """
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for t in transactions:
        if t.get("pending") or t["amount"] <= 0:  # outflows only (Plaid: + = outflow)
            continue
        merchant = normalize_merchant(t.get("merchant_name") or t.get("name"))
        if not merchant:
            continue
        key = (t["account_id"], merchant)
        if skip_keys and key in skip_keys:
            continue
        groups.setdefault(key, []).append(t)

    streams: list[Stream] = []
    for (account_id, merchant), txns in groups.items():
        txns.sort(key=lambda t: t["date"])
        dates = [date.fromisoformat(t["date"]) for t in txns]
        if len(dates) < 2:
            continue

        gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
        median_gap = statistics.median(gaps)
        frequency = _classify_gap(median_gap)
        if frequency is None:
            continue

        min_needed = 2 if frequency == "ANNUALLY" else MIN_OCCURRENCES
        if len(txns) < min_needed:
            continue

        # Gap regularity: all gaps within ±20% of median; with >=4 occurrences
        # one outlier gap may be dropped.
        def gap_ok(g: float) -> bool:
            return abs(g - median_gap) <= median_gap * GAP_TOLERANCE

        bad = [g for g in gaps if not gap_ok(g)]
        if bad and not (len(txns) >= 4 and len(bad) == 1):
            continue

        amounts = [t["amount"] for t in txns]
        median_amount = statistics.median(amounts)
        tol = max(median_amount * AMOUNT_TOLERANCE_PCT, AMOUNT_TOLERANCE_MIN)
        if any(abs(a - median_amount) > tol for a in amounts):
            continue

        last_amount = amounts[-1]
        previous_amount = amounts[-2] if len(amounts) >= 2 else None
        next_due = dates[-1] + timedelta(days=round(median_gap))
        is_active = (today - dates[-1]).days < 2 * median_gap
        latest = txns[-1]

        streams.append(Stream(
            stream_id=local_stream_id(account_id, merchant, frequency),
            source="heuristic",
            account_id=account_id,
            merchant_name=merchant,
            description=latest.get("name"),
            pfc_primary=latest.get("pfc_primary"),
            pfc_detailed=latest.get("pfc_detailed"),
            frequency=frequency,
            average_amount=round(sum(amounts) / len(amounts), 2),
            last_amount=last_amount,
            previous_amount=previous_amount,
            first_date=dates[0].isoformat(),
            last_date=dates[-1].isoformat(),
            next_due_date=next_due.isoformat(),
            is_active=is_active,
            charge_amounts=amounts,
        ))
    return streams


def plaid_streams(recurring_response: dict[str, Any], db_path: str) -> list[Stream]:
    """Map /transactions/recurring/get outflow streams; previous_amount is
    derived from the stream's linked transactions in our local DB."""
    streams: list[Stream] = []
    for s in recurring_response.get("outflow_streams", []):
        last_amount = (s.get("last_amount") or {}).get("amount")
        previous_amount = None
        amounts = []
        txn_ids = s.get("transaction_ids") or []
        if len(txn_ids) >= 2:
            with db.connect(db_path) as conn:
                rows = conn.execute(
                    f"SELECT amount FROM transactions WHERE pending = 0 AND amount > 0 AND transaction_id IN "
                    f"({','.join('?' * len(txn_ids))}) ORDER BY date, transaction_id",
                    txn_ids,
                ).fetchall()
            amounts = [r["amount"] for r in rows]
            if len(amounts) >= 2 and last_amount == amounts[-1]:
                previous_amount = amounts[-2]
            else:
                amounts = []

        pfc = s.get("personal_finance_category") or {}
        streams.append(Stream(
            stream_id=s["stream_id"],
            source="plaid",
            account_id=s.get("account_id"),
            merchant_name=normalize_merchant(s.get("merchant_name") or s.get("description")),
            description=s.get("description"),
            pfc_primary=pfc.get("primary"),
            pfc_detailed=pfc.get("detailed"),
            frequency=s.get("frequency", "MONTHLY"),
            average_amount=(s.get("average_amount") or {}).get("amount"),
            last_amount=last_amount,
            previous_amount=previous_amount,
            first_date=s.get("first_date"),
            last_date=s.get("last_date"),
            next_due_date=s.get("predicted_next_date"),
            is_active=bool(s.get("is_active", True)),
            charge_amounts=amounts,
        ))
    return streams


def upsert_streams(db_path: str, streams: list[Stream]) -> None:
    """UPSERT streams; user_status is never overwritten on re-detection."""
    now = db.utcnow()
    with db.connect(db_path) as conn:
        for s in streams:
            increased, pct = _price_flags(s.last_amount, s.previous_amount, s.charge_amounts,
                                          s.pfc_primary, s.pfc_detailed, s.frequency)
            conn.execute(
                """INSERT INTO recurring_streams
                   (stream_id, source, account_id, merchant_name, description,
                    pfc_primary, pfc_detailed, frequency, average_amount, last_amount,
                    previous_amount, first_date, last_date, next_due_date, is_active,
                    price_increased, price_increase_pct, user_status, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'detected', ?)
                   ON CONFLICT(stream_id) DO UPDATE SET
                     source = excluded.source,
                     account_id = excluded.account_id,
                     merchant_name = excluded.merchant_name,
                     description = excluded.description,
                     pfc_primary = excluded.pfc_primary,
                     pfc_detailed = excluded.pfc_detailed,
                     frequency = excluded.frequency,
                     average_amount = excluded.average_amount,
                     last_amount = excluded.last_amount,
                     previous_amount = excluded.previous_amount,
                     first_date = excluded.first_date,
                     last_date = excluded.last_date,
                     next_due_date = excluded.next_due_date,
                     is_active = excluded.is_active,
                     price_increased = excluded.price_increased,
                     price_increase_pct = excluded.price_increase_pct,
                     updated_at = excluded.updated_at""",
                (s.stream_id, s.source, s.account_id, s.merchant_name, s.description,
                 s.pfc_primary, s.pfc_detailed, s.frequency, s.average_amount,
                 s.last_amount, s.previous_amount, s.first_date, s.last_date,
                 s.next_due_date, int(s.is_active), int(increased), pct, now),
            )
        conn.commit()


def refresh_for_item(db_path: str, item_id: str, recurring_response: dict[str, Any] | None, today: date) -> int:
    """Refresh streams for one item: Plaid streams first (when the endpoint is
    available), heuristic over the remainder. Returns stream count."""
    plaid = plaid_streams(recurring_response, db_path) if recurring_response else []
    skip = {(s.account_id, s.merchant_name) for s in plaid if s.account_id}

    with db.connect(db_path) as conn:
        rows = conn.execute(
            """SELECT t.account_id, t.amount, t.date, t.name, t.merchant_name,
                      t.pending, t.pfc_primary, t.pfc_detailed
               FROM transactions t JOIN accounts a ON a.account_id = t.account_id
               WHERE a.item_id = ?""",
            (item_id,),
        ).fetchall()
    local = detect_streams([dict(r) for r in rows], today, skip_keys=skip)

    upsert_streams(db_path, plaid + local)
    return len(plaid) + len(local)
