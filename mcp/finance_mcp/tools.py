"""Finance tools: pure functions shared by the MCP server (opencode) and the
Finance Quest web chat. Read-only.

Every result names the `person` it covers and carries a `data_freshness`
block. Numbers are computed here so the local model only has to reason over
them, not do arithmetic. `person` is "User 1", "User 2" or omitted for both.
"""
from __future__ import annotations

import os
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from . import data

CONFIG_PATH = Path(os.environ.get("FINANCE_MCP_CONFIG", Path(__file__).resolve().parents[1] / "config.json"))
CFG = data.Config.load(CONFIG_PATH)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Ctx:
    """One tool call: read-only connection, who it's about, and data freshness."""

    def __init__(self, person: str | None, books: Literal["personal", "business"] = "personal"):
        if books not in ("personal", "business"):
            raise ValueError("books must be personal or business")
        self.books = books
        self.conn = data.connect(CFG.db_path)
        try:
            self.pid, self.who = data.resolve_person(self.conn, None if books == "business" else person)
        except ValueError:
            self.conn.close()
            raise
        self.fresh = data.freshness(self.conn, _now(), self.pid, self.books)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.conn.close()

    def head(self) -> dict[str, Any]:
        return {"person": self.who if self.books == "personal" else "Shared business", "books": self.books, "data_freshness": self.fresh}


def _cashflow_all(conn, fresh, pid=None, books="personal") -> tuple[list[dict[str, Any]], dict[str, Any]]:
    txns = data.load_classified(conn, CFG, person_id=pid, books=books)
    cov_start, cov_end = data.coverage(conn, fresh, pid, books)
    months = data.month_summaries(txns, cov_start, cov_end) if cov_start and cov_end else []
    return months, data.averages(months)


def financial_snapshot(person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Overall financial position: checking, savings, credit card balance and utilization,
    net worth across linked accounts, per-account balances (each with its owner), and average
    monthly income/spending/net from complete months. Start here for 'how am I/are we doing'.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    with Ctx(person, books) as x:
        conn, fresh = x.conn, x.fresh
        accts = data.accounts(conn, x.pid, x.books)
        _, avgs = _cashflow_all(conn, fresh, x.pid, x.books)
        recur = data.recurring(conn, CFG, x.pid, x.books)
        head = x.head()
        everyone = x.pid is None
    totals = data.balance_summary(accts)
    recur_total = round(sum(data.recurring_monthly_amount(r) for r in recur if r["status"] != "possibly_cancelled" and r.get("flow") not in data.book_rules.OWNER_FLOWS), 2)
    spend, income = avgs.get("avg_monthly_spending"), avgs.get("avg_monthly_take_home_income")
    cash = totals["checking_available"] + totals["savings_total"]
    by_person = None
    if everyone:
        by_person = {o: data.balance_summary([a for a in accts if a["owner"] == o])
                     for o in sorted({a["owner"] for a in accts if a["owner"]})}
    return {
        **head,
        "totals": totals,
        "totals_by_person": by_person,
        "ratios": {
            "months_of_spending_covered_by_checking_plus_savings": round(cash / spend, 1) if spend else None,
            "savings_rate_pct_of_take_home": round(avgs["avg_monthly_net"] / income * 100, 1) if income else None,
            "recurring_bills_pct_of_take_home": round(recur_total / income * 100, 1) if income else None,
        },
        "accounts": accts,
        "monthly_averages": avgs,
        "recurring_bills_monthly_total": recur_total,
        "investing": {"see": "call investing_and_saving for payroll 401(k) contributions and the full breakdown"},
        "notes": [
            "Net worth only covers linked accounts ("
            + ", ".join(sorted({a["institution"] for a in accts if a["institution"]}))
            + "). Unlinked accounts (e.g. User 1's Cash App and Apple Card) are not included.",
            "Investment/retirement accounts show balances only (no contribution history); payroll "
            "401(k) contributions are in the `investing` block and the investing_and_saving tool.",
            "Personal spending excludes business and owner movements, plus transfers between the household's own linked accounts and payments to linked cards "
            "(for one person, money sent to the other person's accounts counts as a transfer out); "
            "payments to unlinked cards (e.g. Apple Card) are counted as spending.",
        ],
    }


def investing_and_saving(person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """How much the user invests and saves: 401(k)/Roth 401(k) payroll contributions and
    employer match (taken out of the paycheck before it reaches the bank, so they never
    appear in transactions or in take-home income), plus investing and leftover cash seen
    in linked bank accounts, and each as a percent of gross salary. Use this for any
    'how much am I saving/investing' or retirement question. Payroll facts are per person;
    for both, each person is summarised separately.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    if books == "business":
        with Ctx(None, books) as x:
            return {**x.head(), "note": "Personal salary and payroll retirement facts do not belong to business books.", "by_person": {}}
    with Ctx(person, books) as x:
        targets = [(x.pid, x.who)] if x.pid is not None else [(p["id"], p["name"]) for p in data.people(x.conn)]
        per = {}
        for pid, name in targets:
            fresh = data.freshness(x.conn, _now(), pid, x.books)
            months, avgs = _cashflow_all(x.conn, fresh, pid, x.books)
            per[name] = data.investing_summary(CFG.person(pid), avgs, months)
        head = x.head()
    summary = next(iter(per.values())) if x.pid is not None else {"by_person": per}
    return {
        **head,
        **summary,
        "definitions": {
            "payroll_contributions": "Amounts the user confirmed; deducted from gross pay. Not visible in bank data and not part of take_home_income, so they are NOT already counted in savings_rate_pct_of_take_home.",
            "invested_from_linked_accounts": "Average monthly transfers from linked bank accounts to brokerage/retirement accounts (complete months). null = not enough bank data. Set to 0 when bank_investing_pattern is 'occasional'.",
            "bank_investing_pattern": "'occasional' = transfers to investment accounts happened in under half of the complete months (e.g. a one-time lump sum). They are listed in bank_investing_by_month and excluded from the monthly totals; describe them as one-time, not monthly.",
            "take_home_not_spent": "Average monthly take-home minus spending and transfers out. Investment transfers are not subtracted, so it ALREADY INCLUDES invested_from_linked_accounts and money swept to savings (e.g. Rocket Money) — never add them together.",
            "total_retirement_and_investing_per_month": "Payroll contributions (incl. employer match) + invested_from_linked_accounts.",
            "total_saved_and_invested_per_month": "Payroll contributions (incl. employer match) + take_home_not_spent. The broadest 'how much am I putting away' number.",
            "pct_of_gross_base_salary": "Each figure divided by gross base salary per month. Only your_payroll_contributions is the user's own contribution rate; the others include the employer match.",
        },
    }


def cashflow(months: int = 6, person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Month-by-month income, spending, transfers out, net and savings rate (most recent `months`).
    Months marked complete=false are only partially covered by the data — don't compare them
    directly. Months after the last sync are absent, not zero.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    months = max(1, min(months, 24))
    with Ctx(person, books) as x:
        rows, avgs = _cashflow_all(x.conn, x.fresh, x.pid, x.books)
        head = x.head()
    return {
        **head,
        "months": rows[-months:],
        "averages_complete_months": avgs,
        "definitions": {
            "take_home_income": "Money actually deposited: net paychecks (after taxes and payroll deductions), benefits, interest. NOT gross salary — see the user's notes for that.",
            "other_inflows_unclassified": "Deposits that might be income or transfers from unlinked accounts; not in net.",
            "spending": "Purchases, bills, fees minus refunds, plus payments to unlinked credit cards.",
            "transfers_out_to_people_or_apps": "Zelle/Venmo/Cash App etc. Counted against net.",
            "invested": "Transfers to investment/retirement accounts. Not counted against net (it's saving).",
        },
    }


def spending_by_category(start: str, end: str, top_merchants: int = 10, person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Spending totals by category and top merchants between ISO dates start and end
    (YYYY-MM-DD, inclusive). Refunds are netted. Excludes transfers and linked-card payments.
    For both people, also returns each person's total.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    with Ctx(person, books) as x:
        txns = data.load_classified(x.conn, CFG, start, end, x.pid, x.books)
        head = x.head()
    by_cat: dict[str, float] = defaultdict(float)
    by_merchant: dict[str, float] = defaultdict(float)
    by_owner: dict[str, float] = defaultdict(float)
    counts: Counter[str] = Counter()
    for t in txns:
        if t["flow"] not in ("spending", "card_payment_unlinked"):
            continue
        by_owner[t["owner"] or "unknown"] += t["amount"]
        label = "Unlinked card payments" if t["flow"] == "card_payment_unlinked" else \
            CFG.label(t["category"])
        by_cat[label] += t["amount"]
        by_merchant[t["merchant"]] += t["amount"]
        counts[t["merchant"]] += 1
    total = sum(by_cat.values())
    return {
        **head,
        "range": {"start": start, "end": end},
        "total_spending": round(total, 2),
        "total_by_person": {o: round(v, 2) for o, v in sorted(by_owner.items())} if x.pid is None else None,
        "by_category": [
            {"category": c, "amount": round(v, 2), "pct": round(v / total * 100, 1) if total else None}
            for c, v in sorted(by_cat.items(), key=lambda kv: -kv[1])
        ],
        "top_merchants": [
            {"merchant": m, "amount": round(v, 2), "transactions": counts[m]}
            for m, v in sorted(by_merchant.items(), key=lambda kv: -kv[1])[: max(1, min(top_merchants, 50))]
        ],
    }


def search_transactions(
    query: str | None = None,
    start: str | None = None,
    end: str | None = None,
    category: str | None = None,
    limit: int = 25,
    person: str | None = None,
    books: Literal["personal", "business"] = "personal",
) -> dict[str, Any]:
    """Find individual settled bank/card transactions. query matches merchant/description text;
    start/end are ISO dates; category is a Plaid code like FOOD_AND_DRINK. Amounts: positive =
    money out, negative = money in. Max 100 rows, newest first. Each row names its owner.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    with Ctx(person, books) as x:
        txns = data.load_classified(x.conn, CFG, start, end, x.pid, x.books)
        head = x.head()
    q = (query or "").lower()
    hits = [
        t for t in reversed(txns)
        if (not q or q in f"{t['name']} {t['merchant_name'] or ''}".lower())
        and (not category or t["category"] == category.upper())
    ]
    limit = max(1, min(limit, 100))
    return {
        **head,
        "match_count": len(hits),
        "total_amount_of_matches": round(sum(t["amount"] for t in hits), 2),
        "transactions": [
            {"date": t["date"], "owner": t["owner"], "merchant": t["merchant"], "amount": t["amount"],
             "category": CFG.label(t["category"]), "flow": t["flow"], "account": f"{t['acct_name']} (…{t['mask']})" if t["mask"] else t["acct_name"]}
            for t in hits[:limit]
        ],
    }


def recurring_bills(person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Subscriptions and recurring charges detected from bank data, with monthly-equivalent
    cost, next due date and price increases. confirmed_by_user=false means auto-detected only.
    Bills whose due date passed without a charge are listed separately as possibly_cancelled.
    status=due_date_unknown means the bank detector couldn't predict the next charge; such bills
    are still counted if their frequency is known. Bills with unknown frequency can't be
    converted to a monthly amount and are listed in not_in_totals.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    with Ctx(person, books) as x:
        recur = data.recurring(x.conn, CFG, x.pid, x.books)
        head = x.head()
    # Keep internal matching/alert identities stable; expose labels to the agent.
    for row in recur:
        row["merchant"] = row.pop("display_name")
    owner_movements = [r for r in recur if r.get("flow") in data.book_rules.OWNER_FLOWS]
    recur = [r for r in recur if r.get("flow") not in data.book_rules.OWNER_FLOWS]
    active = [r for r in recur if r["status"] != "possibly_cancelled"]
    total = round(sum(data.recurring_monthly_amount(r) for r in active), 2)
    by_owner: dict[str, float] = defaultdict(float)
    for r in active:
        by_owner[r["owner"] or "unknown"] += data.recurring_monthly_amount(r)
    return {
        **head,
        "monthly_total_by_person": {o: round(v, 2) for o, v in sorted(by_owner.items())} if x.pid is None else None,
        "monthly_total": total,
        "annual_total": round(total * 12, 2),
        "price_increases": [r["merchant"] for r in active if r["price_increase_pct"]],
        "bills": active,
        "owner_movements": owner_movements,
        "possibly_cancelled": [{"merchant": r["merchant"], "owner": r["owner"], "amount": r["amount"], "last_charged": r["last_charged"]}
                               for r in recur if r["status"] == "possibly_cancelled"],
        "not_in_totals": [{"merchant": r["merchant"], "amount": r["amount"], "last_charged": r["last_charged"],
                           "reason": "unknown frequency"}
                          for r in active if r["monthly_equivalent"] is None],
    }


def budget_status(month: str | None = None, person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Monthly category budgets vs actual spending for month YYYY-MM (default: latest month with data).
    Budgets are per person; for both, each category's limits are added together.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    with Ctx(person, books) as x:
        conn, fresh = x.conn, x.fresh
        _, cov_end = data.coverage(conn, fresh, x.pid, x.books)
        month = month or (cov_end.isoformat()[:7] if cov_end else date.today().isoformat()[:7])
        first, last = data._month_bounds(month)
        if x.pid is None:
            budgets = conn.execute("SELECT category, SUM(monthly_limit) monthly_limit FROM budgets "
                                   "GROUP BY category ORDER BY category").fetchall()
        else:
            budgets = conn.execute("SELECT category, monthly_limit FROM budgets WHERE person_id = ? "
                                   "ORDER BY category", (x.pid,)).fetchall()
        txns = data.load_classified(conn, CFG, first.isoformat(), last.isoformat(), x.pid, x.books)
        head = x.head()
        if books == "business":
            return {**head, "month": month, "budgets": [], "spending_by_category": data.profit_and_loss(conn, CFG, first.isoformat(), last.isoformat())["expenses_by_category"],
                    "note": "Business has spending by category; budgets are personal."}
    spent: dict[str, float] = defaultdict(float)
    for t in txns:
        if t["flow"] == "spending":
            spent[t["category"]] += t["amount"]
    note = None
    no_data = cov_end is None or first > cov_end
    if no_data:
        note = f"No bank data for {month}: last sync covers through {cov_end}. Spending shown as unknown."
    elif last > cov_end:
        note = f"{month} is only covered through {cov_end}; spending is partial."
    return {
        **head,
        "month": month,
        "note": note,
        "budgets": [
            {
                "category": CFG.label(b["category"]),
                "monthly_limit": b["monthly_limit"],
                "spent": None if no_data else round(spent.get(b["category"], 0.0), 2),
                "remaining": None if no_data else round(b["monthly_limit"] - spent.get(b["category"], 0.0), 2),
            }
            for b in budgets
        ],
    }


def recent_activity(days: int = 30, issuer: str | None = None, include_rows: bool = False,
                    person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Most recent activity from bank/Cash App notification emails (fresher than bank sync, but
    partial: no balances, no categories, may miss or duplicate charges, overlaps bank data).
    issuer: e.g. 'mybank' or 'cashapp'. include_rows returns up to 50 newest entries.
    The email ledger only comes from one person's inbox (see ledger_owner in the result).
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    days = max(1, min(days, 365))
    if books == "business":
        with Ctx(None, books) as x:
            return {**x.head(), "summary": [], "rows": [], "note": "The email ledger has no reliable business designation. Use search_transactions with books=business."}
    with Ctx(person, books) as x:
        pid, who = x.pid, x.who
        owner = next((p["name"] for p in data.people(x.conn) if p["id"] == CFG.ledger_owner_id), None)
        business_enabled = bool(x.conn.execute("SELECT 1 FROM accounts WHERE is_business=1 UNION ALL SELECT 1 FROM transactions WHERE business_override=1 UNION ALL SELECT 1 FROM business_rules WHERE is_business=1 LIMIT 1").fetchone())
        bank_txns = data._load_txns(x.conn) if business_enabled else []
        data.classify(bank_txns, CFG)
    if pid is not None and CFG.ledger_owner_id is not None and pid != CFG.ledger_owner_id:
        return {"person": who, "ledger_owner": owner, "summary": [],
                "note": f"The email ledger only covers {owner}'s notification emails; there is none for {who}. Use bank data tools instead."}
    rows = data.read_ledger(CFG.ledger_path)
    excluded_unverified = 0
    if business_enabled:
        # Email records lack transaction IDs and designation overrides. Once
        # business books exist, expose only bank-confirmed personal matches;
        # an ambiguous or not-yet-synced email cannot leak business activity.
        def confirmed_personal(r):
            stamp = data._ledger_dt(r)
            amount = r.get("amount")
            if stamp is None or not isinstance(amount, (int, float)):
                return False
            candidates = [t for t in bank_txns
                if (CFG.ledger_owner_id is None or t["person_id"] == CFG.ledger_owner_id)
                and (not r.get("account_last4") or str(r["account_last4"]) == t["mask"])
                and abs(abs(t["amount"]) - abs(amount)) < 0.01
                and abs((date.fromisoformat(t["date"]) - stamp.date()).days) <= 7
                and data._same_merchant(t["merchant"], data.ledger_merchant(r))]
            return bool(candidates) and all(data.book_rules.in_books(t, "personal") for t in candidates)
        verified = [r for r in rows if confirmed_personal(r)]
        excluded_unverified = len(rows) - len(verified)
        rows = verified
    stamped = [(data._ledger_dt(r), r) for r in rows]
    stamped = [(d, r) for d, r in stamped if d]
    latest = max((d for d, _ in stamped), default=None)
    cutoff = _now() - timedelta(days=days)
    sel = [(d, r) for d, r in stamped if d >= cutoff and (not issuer or r.get("issuer") == issuer)]
    sel.sort(key=lambda dr: dr[0], reverse=True)

    by_type: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: {"count": 0, "amount": 0.0})
    merchants: dict[str, float] = defaultdict(float)
    low_conf = missing_amt = 0
    for _, r in sel:
        amt = r.get("amount")
        key = (r.get("issuer", "?"), r.get("type", "unknown"))
        by_type[key]["count"] += 1
        if isinstance(amt, (int, float)):
            by_type[key]["amount"] += amt
            if r.get("type") == "purchase":
                merchants[data.ledger_merchant(r)] += amt
        else:
            missing_amt += 1
        if (r.get("confidence") or 0) < data.LEDGER_LOW_CONFIDENCE:
            low_conf += 1
    out: dict[str, Any] = {
        "person": who,
        "ledger_owner": owner,
        "books": "personal",
        "business_filter_note": ("Business books are enabled: only bank-confirmed personal emails are included; unmatched/ambiguous emails are withheld." if business_enabled else None),
        "unverified_rows_withheld": excluded_unverified,
        "data_freshness": {
            "ledger_latest_entry": latest.isoformat() if latest else None,
            "warnings": ["Email-derived and incomplete. Do not add these to bank cashflow totals; "
                         "Bank email entries duplicate bank transactions and Cash App funding may appear twice."],
        },
        "window_days": days,
        "summary": [
            {"issuer": k[0], "type": k[1], "count": int(v["count"]), "amount": round(v["amount"], 2)}
            for k, v in sorted(by_type.items())
        ],
        "top_purchase_merchants": [
            {"merchant": m, "amount": round(v, 2)}
            for m, v in sorted(merchants.items(), key=lambda kv: -kv[1])[:10]
        ],
        "low_confidence_rows": low_conf,
        "rows_missing_amount": missing_amt,
    }
    if include_rows:
        out["rows"] = [
            {"when": d.isoformat(), "issuer": r.get("issuer"), "type": r.get("type"),
             "amount": r.get("amount"), "merchant": data.ledger_merchant(r),
             "account_last4": r.get("account_last4"), "confidence": r.get("confidence")}
            for d, r in sel[:50]
        ]
    return out


def affordability_check(
    price: float,
    pay_with: Literal["checking", "credit_card"] = "checking",
    recurring_monthly_cost: float = 0.0,
    protected_savings: float = 0.0,
    card_paid_in_full: bool = True,
    current_checking_balance: float | None = None,
    current_savings_balance: float | None = None,
    person: str | None = None,
    books: Literal["personal", "business"] = "personal",
) -> dict[str, Any]:
    """Facts and warning flags for a purchase decision (no verdict — you weigh them).
    price: one-time cost. recurring_monthly_cost: ongoing cost (subscription, payment, insurance).
    protected_savings: savings the user won't touch (e.g. emergency fund floor).
    If bank balances are stale, this returns status=balances_stale unless the user supplies
    current_checking_balance and current_savings_balance — ask them for those numbers.
    For a joint purchase omit person (uses both people's accounts and averages).
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business) or "business" (shared, ignores person)."""
    with Ctx(person, books) as x:
        fresh = x.fresh
        balances = data.balance_summary(data.accounts(x.conn, x.pid, x.books))
        _, avgs = _cashflow_all(x.conn, fresh, x.pid, x.books)
        head = x.head()
    common = {
        **head,
        "averages_based_on": avgs,
    }
    if current_checking_balance is not None and current_savings_balance is not None:
        user_bal = dict(balances, checking_available=current_checking_balance,
                        savings_total=current_savings_balance)
        res = data.affordability(price=price, pay_with=pay_with, balances=user_bal, avgs=avgs,
                                 recurring_monthly_cost=recurring_monthly_cost,
                                 protected_savings=protected_savings, card_paid_in_full=card_paid_in_full)
        return {"status": "computed_with_user_supplied_balances", **common, **res,
                "note": "Balances supplied by the user; income/spending averages come from bank history"
                        + (" and the credit card balance is stale." if fresh["balances_stale"] else ".")}
    res = data.affordability(price=price, pay_with=pay_with, balances=balances, avgs=avgs,
                             recurring_monthly_cost=recurring_monthly_cost,
                             protected_savings=protected_savings, card_paid_in_full=card_paid_in_full)
    if fresh["balances_stale"]:
        return {
            "status": "balances_stale",
            "message": "CURRENT AFFORDABILITY UNAVAILABLE: bank balances are out of date. "
                       "Ask the user for their current checking and savings balances and call again "
                       "with current_checking_balance and current_savings_balance.",
            **common,
            "historical_scenario_NOT_CURRENT": {"balances_as_of": fresh["balances_as_of"], **res},
        }
    return {"status": "ok", **common, **res}


def business_profit_and_loss(start: str, end: str, person: str | None = None,
                             books: Literal["personal", "business"] = "business") -> dict[str, Any]:
    """Shared business P&L for inclusive ISO dates. Income, net expenses by category,
    net profit, owner draws/contributions and freshness. Always business books;
    person is ignored because there is one shared business. Unclassified deposits
    and external transfers are reported separately, never assumed taxable income/expenses.
    """
    if books != "business":
        raise ValueError("business_profit_and_loss requires books=business")
    with Ctx(None, "business") as x:
        return {**x.head(), **data.profit_and_loss(x.conn, CFG, start, end)}


def money_flow(start: str, end: str, person: str | None = None,
               books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Money flow for inclusive ISO dates: income sources, effective spending categories,
    transfers, saving/investing, deficit funding and coverage. Same breakdown as /flow.
    person selects personal books; business is shared and ignores person.
    Unclassified deposits are separate; owner contributions are capital, not income.
    """
    with Ctx(person, books) as x:
        return {**x.head(), **data.money_flow(x.conn, CFG, start, end, x.pid, books)}


def goals_status(person: str | None = None, books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Savings goals, linked balances or manual contributions, remaining amounts,
    required monthly saving and schedule progress. Together includes shared goals.
    Schedule progress compares with a straight line from creation to target date.
    Reads only; never changes goals or contributions."""
    from . import goals
    with Ctx(person, books) as x:
        return {**x.head(), "goals": goals.status(x.conn, x.pid, books, today=data.local_today(_now()))}


def event_costs(event: str | None = None, person: str | None = None,
                books: Literal["personal", "business"] = "personal") -> dict[str, Any]:
    """Events the household grouped transactions into (trips, weddings, moves…).
    Omit event to list every event with its total cost. Pass an event name (or part
    of one) for its breakdown by category and person plus its largest charges.
    Totals are settled charges minus paybacks tagged to the event (e.g. a friend's
    Venmo); pending charges are reported separately. Event spending also counts in
    monthly budgets and category spending — an event is a second view, not extra money.
    person: "User 1", "User 2", or omit for both together.
    books: "personal" (default, excludes business charges) or "business" (only them).
    The app's Events page shows both books combined; add the two if asked for its total."""
    from src import event_totals
    with Ctx(person, books) as x:
        events = x.conn.execute("SELECT * FROM events ORDER BY start_date DESC, id DESC").fetchall()
        rules = event_totals.category_rules(x.conn)
        merchant_rules = data.book_rules.rules(x.conn)
        head = x.head()

        def scoped(rows):
            return [r for r in rows if (x.pid is None or r["person_id"] == x.pid)
                    and data.book_rules.in_books(data.book_rules.annotate(dict(r), merchant_rules), x.books)]

        if event is None:
            rows = scoped(event_totals.tagged(x.conn))
            return {**head, "events": [
                event_totals.summarize(e, [r for r in rows if r["event_id"] == e["id"]], rules)
                for e in events]}
        q = event.strip().lower()
        hits = [e for e in events if e["name"].lower() == q] or [e for e in events if q in e["name"].lower()]
        if len(hits) != 1:
            return {**head, "error": f"{'No' if not hits else 'More than one'} event matches {event!r}.",
                    "events": [e["name"] for e in (hits or events)]}
        e = hits[0]
        rows = scoped(event_totals.tagged(x.conn, e["id"]))
        out = event_totals.summarize(e, rows, rules, detail=True)
        names = {p["id"]: p["name"] for p in data.people(x.conn)}
        out["by_person"] = [{"person": names.get(p["person_id"], "?"), "amount": p["amount"]} for p in out["by_person"]]
        out["largest_charges"] = [
            {"date": r["date"], "merchant": r["merchant_name"] or r["name"], "amount": r["amount"],
             "owner": names.get(r["person_id"], "?"), "pending": bool(r["pending"])}
            for r in sorted(rows, key=lambda r: -r["amount"])[:10]]
        return {**head, **out}


TOOLS = [financial_snapshot, investing_and_saving, cashflow, spending_by_category, search_transactions,
         recurring_bills, budget_status, recent_activity, affordability_check, business_profit_and_loss, money_flow, goals_status,
         event_costs]
