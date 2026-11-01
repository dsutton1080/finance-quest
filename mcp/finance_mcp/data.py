"""Read-only data access + money math for the finance MCP server.

Sources:
  * finance-quest SQLite (Plaid): balances, settled transactions, recurring
    streams, budgets. Opened read-only; the Plaid access-token column is
    blocked by a SQLite authorizer.
  * ~/finance/ledger.jsonl (email-notification feed): fresher but partial —
    kept SEPARATE from Plaid math (different dedupe keys, overlapping coverage).

Sign convention (Plaid): positive amount = money leaving the account,
negative = money arriving.
"""
from __future__ import annotations

import calendar
import json
import os
import re
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path
from typing import Any

# Reuse the app's category resolution so numbers match the web UI.
_API_DIR = Path(__file__).resolve().parents[2] / "api"
if str(_API_DIR) not in sys.path:
    sys.path.insert(0, str(_API_DIR))
from src import books as book_rules
from src.db import local_today
from src.flows import compatible, FLOW_LABELS
from src.categorize import PFC_PRIMARY, effective_category, normalize_merchant  # noqa: E402

STALE_DAYS = 3
LEDGER_LOW_CONFIDENCE = 0.75

CARD_PAYMENT = "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT"
INVESTMENT_OUT = "TRANSFER_OUT_INVESTMENT_AND_RETIREMENT_FUNDS"
from src.recurring import MONTHLY_FACTOR, monthly_equivalent, price_state, stream_display_name


@dataclass
class PersonConfig:
    """Per-person facts that never reach the bank feed (salary, payroll deductions)."""
    gross_annual_salary: float | None = None
    paychecks_per_year: int = 24
    payroll_contributions: list[dict] = field(default_factory=list)
    income_name_patterns: list[str] = field(default_factory=list)


@dataclass
class Config:
    db_path: Path
    ledger_path: Path
    # Case-insensitive substrings of transaction name/merchant that should be
    # counted as income even when Plaid tags them TRANSFER_IN_* (e.g. payroll
    # direct deposits Plaid classifies as TRANSFER_IN_DEPOSIT).
    income_name_patterns: list[str] = field(default_factory=list)
    # Substrings for money moved to the user's own unlinked accounts (e.g. an
    # auto-savings app). Treated as internal, not spending.
    internal_transfer_patterns: list[str] = field(default_factory=list)
    # Display-name overrides for Plaid category codes.
    category_labels: dict[str, str] = field(default_factory=dict)
    # Free-text facts about the user's finances, given to the model every session.
    notes_path: Path | None = None
    # Paycheck deductions that never reach a linked bank account (401k etc.).
    gross_annual_salary: float | None = None
    paychecks_per_year: int = 24
    payroll_contributions: list[dict] = field(default_factory=list)
    # Household profiles keyed by people.id (stable across renames in the UI).
    people: dict[int, PersonConfig] = field(default_factory=dict)
    # people.id of the person whose inbox the email ledger comes from.
    ledger_owner_id: int | None = None

    def person(self, person_id: int | None) -> PersonConfig:
        return self.people.get(person_id, PersonConfig()) if person_id is not None else PersonConfig()

    def all_income_patterns(self) -> list[str]:
        pats = list(self.income_name_patterns)
        for pc in self.people.values():
            pats += pc.income_name_patterns
        return pats

    def label(self, code: str | None) -> str | None:
        if code is None:
            return None
        return self.category_labels.get(code) or PFC_PRIMARY.get(code) or code.replace("_", " ").title()

    def notes(self) -> str:
        legacy = self.notes_path.read_text().strip() if self.notes_path and self.notes_path.exists() else ""
        try:
            with connect(self.db_path) as conn:
                facts = household_facts(conn)
        except sqlite3.OperationalError:
            facts = ""
        return "\n\n".join(part for part in (legacy, facts) if part)

    @classmethod
    def load(cls, path: Path) -> "Config":
        raw = json.loads(path.read_text())
        base = path.parent
        # Container deployments (the web chat) mount the DB/ledger elsewhere.
        db_path = os.environ.get("FINANCE_DB_PATH") or raw["db_path"]
        ledger_path = os.environ.get("FINANCE_LEDGER_PATH") or raw["ledger_path"]
        # "people": {"1": {"name": "User 1", ...}} — keys are people.id; "name" is
        # only a reminder for whoever edits the file.
        people = {
            int(pid): PersonConfig(
                gross_annual_salary=pc.get("gross_annual_salary"),
                paychecks_per_year=pc.get("paychecks_per_year", 24),
                payroll_contributions=pc.get("payroll_contributions", []),
                income_name_patterns=[p.lower() for p in pc.get("income_name_patterns", [])],
            )
            for pid, pc in raw.get("people", {}).items()
        }
        return cls(
            db_path=(base / Path(db_path).expanduser()).resolve(),
            ledger_path=(base / Path(ledger_path).expanduser()).resolve(),
            people=people,
            ledger_owner_id=raw.get("ledger_owner_id"),
            income_name_patterns=[p.lower() for p in raw.get("income_name_patterns", [])],
            internal_transfer_patterns=[p.lower() for p in raw.get("internal_transfer_patterns", [])],
            category_labels=raw.get("category_labels", {}),
            notes_path=(base / Path(raw["notes_path"]).expanduser()).resolve() if raw.get("notes_path") else None,
            gross_annual_salary=raw.get("gross_annual_salary"),
            paychecks_per_year=raw.get("paychecks_per_year", 24),
            payroll_contributions=raw.get("payroll_contributions", []),
        )


def _r(x: float) -> float:
    return round(x, 2) + 0.0  # no "-0.0"


# ---------- connection ----------

def _authorizer(action, arg1, arg2, _db, _trigger):
    if action == sqlite3.SQLITE_READ and arg1 == "items" and arg2 == "access_token":
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    conn.set_authorizer(_authorizer)
    return conn


# ---------- people ----------

EVERYONE = {"", "both", "all", "everyone", "together", "us", "we", "household", "combined", "ours", "joint"}


def people(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT id, name FROM people ORDER BY id")]


def resolve_person(conn: sqlite3.Connection, person: str | None) -> tuple[int | None, str]:
    """'User 2' -> (2, 'User 2'); None/'both'/'together' -> (None, 'User 1 + User 2').
    Raises ValueError naming the valid choices for anything else."""
    ppl = people(conn)
    key = (person or "").strip().lower().removesuffix("'s")
    if key in EVERYONE:
        return None, " + ".join(p["name"] for p in ppl)
    for p in ppl:
        if p["name"].lower() == key or str(p["id"]) == key:
            return p["id"], p["name"]
    raise ValueError(f"Unknown person {person!r}. Use one of: {', '.join(p['name'] for p in ppl)} — or omit it for everyone.")


def _who(alias: str, person_id: int | None, books: str = "personal") -> tuple[str, tuple]:
    """SQL fragment limiting `alias` (an accounts row) to one person."""
    if books not in ("personal", "business"):
        raise ValueError("books must be personal or business")
    scope = f" AND {alias}.is_business = {int(books == 'business')}"
    return (scope, ()) if person_id is None or books == "business" else (scope + f" AND {alias}.person_id = ?", (person_id,))


# ---------- freshness ----------

def _parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def freshness(conn: sqlite3.Connection, now: datetime, person_id: int | None = None, books: str = "personal") -> dict[str, Any]:
    who, wp = _who("a", person_id, books)
    bal = conn.execute(
        "SELECT MIN(a.balance_updated_at) lo FROM accounts a WHERE a.hidden = 0" + who, wp
    ).fetchone()
    bal_ts = _parse_ts(bal["lo"])  # oldest account balance governs
    bal_age = (now - bal_ts).days if bal_ts else None
    warnings = []
    n_accts = conn.execute("SELECT COUNT(*) n FROM accounts a WHERE a.hidden = 0" + who, wp).fetchone()["n"]
    sync_who, sync_params = who, wp
    business_transaction_accounts = set()
    if books == "business":
        # Business expenses can be paid with personal cards. Their bank syncs
        # govern report completeness too, but their balances stay personal.
        business_transaction_accounts = {t["account_id"] for t in _load_txns(conn) if t["effective_business"]}
        if business_transaction_accounts:
            ids = sorted(business_transaction_accounts)
            sync_who = " AND (a.is_business = 1 OR a.account_id IN (" + ",".join("?" for _ in ids) + "))"
            sync_params = tuple(ids)
    if n_accts == 0 and not business_transaction_accounts:
        return {"balances_as_of": None, "transactions_synced_through": None, "balances_stale": True,
                "warnings": ["No linked accounts for this person yet — there is no bank data to report."]}
    if bal_age is None or bal_age > STALE_DAYS:
        warnings.append(
            f"Account balances are {bal_age} days old (as of {bal_ts.date() if bal_ts else 'never'}). "
            "They are NOT current — do not present them as today's balances."
        )
    # Combined totals are only complete through the OLDEST successful sync:
    # one bank syncing fine must not hide another bank going stale.
    items = conn.execute(
        """SELECT i.institution_name, i.status, s.last_sync_at, s.last_sync_status
           FROM items i LEFT JOIN sync_state s ON s.item_id = i.item_id"""
        + " WHERE EXISTS (SELECT 1 FROM accounts a WHERE a.item_id = i.item_id AND a.hidden = 0" + sync_who + ")",
        sync_params,
    ).fetchall()
    synced: list[datetime] = []
    for it in items:
        ts = _parse_ts(it["last_sync_at"])
        name = it["institution_name"] or "a linked bank"
        if it["status"] != "ok" or (it["last_sync_status"] or "ok") != "ok":
            warnings.append(f"{name} needs attention (status: {it['status']}); reconnect it in Finance Quest settings.")
        if ts is None:
            warnings.append(f"{name} has never synced; its transactions are missing.")
            continue
        synced.append(ts)
        age = (now - ts).days
        if age > STALE_DAYS:
            warnings.append(f"{name} transactions were last synced {age} days ago ({ts.date()}); nothing after that is included.")
    through = min(synced) if synced and len(synced) == len(items) else None
    return {
        "balances_as_of": bal_ts.isoformat() if bal_ts else None,
        "transactions_synced_through": through.date().isoformat() if through else None,
        "balances_stale": bal_age is None or bal_age > STALE_DAYS,
        "warnings": warnings,
    }


# ---------- accounts ----------

def _label(r) -> str:
    return f"{r['name']} (…{r['mask']})" if r["mask"] else r["name"]


def accounts(conn: sqlite3.Connection, person_id: int | None = None, books: str = "personal") -> list[dict[str, Any]]:
    who, wp = _who("a", person_id, books)
    rows = conn.execute(
        """SELECT a.name, a.mask, a.type, a.subtype, a.current_balance, a.available_balance,
                  a.credit_limit, i.institution_name, p.name AS owner
           FROM accounts a JOIN items i ON i.item_id = a.item_id
           LEFT JOIN people p ON p.id = a.person_id
           WHERE a.hidden = 0""" + who + " ORDER BY a.type, a.subtype, a.name",
        wp,
    ).fetchall()
    return [
        {
            "account": _label(r),
            "owner": r["owner"],
            "institution": r["institution_name"],
            "type": r["subtype"] or r["type"],
            "kind": r["type"],
            "current_balance": r["current_balance"],
            "available_balance": r["available_balance"],
            "credit_limit": r["credit_limit"],
        }
        for r in rows
    ]


def balance_summary(accts: list[dict[str, Any]]) -> dict[str, Any]:
    def total(pred, key="current_balance"):
        return round(sum((a[key] if a[key] is not None else a["current_balance"] or 0) for a in accts if pred(a)), 2)

    checking_avail = total(lambda a: a["type"] == "checking", "available_balance")
    savings = total(lambda a: a["kind"] == "depository" and a["type"] != "checking")
    investments = total(lambda a: a["kind"] == "investment")
    card_bal = total(lambda a: a["kind"] == "credit")
    card_limit = round(sum(a["credit_limit"] or 0 for a in accts if a["kind"] == "credit"), 2)
    loans = total(lambda a: a["kind"] == "loan")
    assets = total(lambda a: a["kind"] in ("depository", "investment"))
    return {
        "checking_available": checking_avail,
        "savings_total": savings,
        "investments_total": investments,
        "credit_card_balance": card_bal,
        "credit_card_limit": card_limit or None,
        "credit_utilization_pct": round(card_bal / card_limit * 100, 1) if card_limit else None,
        "loan_balances": loans,
        "net_worth_linked_accounts": _r(assets - card_bal - loans),
    }


# ---------- transaction classification ----------

def _load_txns(conn, start: str | None = None, end: str | None = None,
               person_id: int | None = None, conditional_rules=None, include_hidden=False, include_pending=False) -> list[dict[str, Any]]:
    clauses, params = ([] if include_pending else ["t.pending = 0"]), []
    if not include_hidden:
        clauses.append("a.hidden = 0")
    if person_id is not None:
        clauses.append("a.person_id = ?"); params.append(person_id)
    if start:
        clauses.append("t.date >= ?"); params.append(start)
    if end:
        clauses.append("t.date <= ?"); params.append(end)
    rows = conn.execute(
        f"""SELECT t.*, a.type AS acct_kind, a.name AS acct_name, a.mask,
                   a.is_business, a.person_id, p.name AS owner
            FROM transactions t JOIN accounts a ON a.account_id = t.account_id
            LEFT JOIN people p ON p.id = a.person_id
            WHERE {' AND '.join(clauses) if clauses else '1=1'}
            ORDER BY t.date, t.transaction_id""",
        params,
    ).fetchall()
    rules = {r["merchant_normalized"]: r["category"]
             for r in conn.execute("SELECT merchant_normalized, category FROM category_overrides")}
    merchant_rules = book_rules.rules(conn)
    flow_rules = {r[0]: r[1] for r in conn.execute("SELECT merchant_normalized, flow FROM flow_rules")}
    from . import rules as transaction_rules
    conditional = transaction_rules.load_rules(conn) if conditional_rules is None else conditional_rules
    out = []
    for r in rows:
        d = transaction_rules.apply(dict(r), conditional, rules, merchant_rules, flow_rules)
        d["merchant"] = d["merchant_name"] or d["name"]
        out.append(d)
    return out


_PEER_PAYMENT = re.compile(r"zelle|venmo|apple cash|cash app|square cash|paypal", re.IGNORECASE)


def _is_peer_payment(t: dict[str, Any]) -> bool:
    return (t["pfc_detailed"] or "").endswith("_FROM_APPS") or bool(
        _PEER_PAYMENT.search(f"{t['name']} {t['merchant_name'] or ''}"))


def _is_transfer_like(t: dict[str, Any]) -> bool:
    if t["pfc_primary"] in ("TRANSFER_IN", "TRANSFER_OUT", "LOAN_PAYMENTS"):
        return True
    # Plaid sometimes tags card payments received as INCOME_SALARY.
    return t["acct_kind"] == "credit" and t["amount"] < 0 and t["category"] == "INCOME"


_PAYMENT_TEXT = re.compile(r"\b(payment|autopay|pymt|pmt)\b", re.IGNORECASE)
_TRANSFER_TEXT = re.compile(r"\b(transfer|draw|contribution)\b", re.IGNORECASE)
_REFUND_TEXT = re.compile(r"\b(refund|reversal|return|returned)\b", re.IGNORECASE)
_CARD_DESTINATION = re.compile(
    r"\bcard\s+(?:ending(?:\s+in)?\s*)?(?:[x*…•.#]+\s*)?(\d{4})\b",
    re.IGNORECASE,
)
_PURCHASE_CATEGORIES = set(PFC_PRIMARY) - {"INCOME", "TRANSFER_IN", "TRANSFER_OUT", "LOAN_PAYMENTS"}


def _card_refund_evidence(t) -> bool:
    """Clear merchant/refund evidence takes precedence over payment matching."""
    if t["acct_kind"] != "credit" or t["amount"] >= 0 or _is_peer_payment(t):
        return False
    merchant = t["merchant_name"] or ""
    text = f"{t['name']} {merchant}"
    return bool(_REFUND_TEXT.search(text)
                or (t["pfc_primary"] in _PURCHASE_CATEGORIES and not _PAYMENT_TEXT.search(text))
                or (merchant and not (_PAYMENT_TEXT.search(merchant)
                                      or _TRANSFER_TEXT.search(merchant))))


def _incoming_card_payment(t) -> bool:
    """Payment evidence on the credit itself, even without a linked debit.

    Destination text on another transaction cannot turn a merchant refund into
    a payment. A payment description can overcome an inconsistent category;
    explicit refunds and named merchants still rule out a card payment.
    """
    if (t["acct_kind"] != "credit" or t["amount"] >= 0 or _is_peer_payment(t)
            or _card_refund_evidence(t)):
        return False
    return _is_transfer_like(t) or bool(_PAYMENT_TEXT.search(f"{t['name']} {t['merchant_name'] or ''}"))


def _destination_matches(debit, credit) -> bool:
    """An explicit card destination constrains every matching path.

    An unknown mask cannot corroborate an explicitly named destination either.
    """
    destination = _CARD_DESTINATION.search(f"{debit['name']} {debit['merchant_name'] or ''}")
    return not destination or (credit["acct_kind"] == "credit"
                               and destination[1] == credit.get("mask"))


def _transfer_compatible(debit, credit) -> bool:
    """Shared evidence/destination checks for equal and split payments."""
    # A credit-card payment cannot arrive in a checking/savings account.
    # Equal payroll or bank deposits are not corroborating card-payment legs.
    if debit["pfc_detailed"] == CARD_PAYMENT and credit["acct_kind"] != "credit":
        return False
    if not _destination_matches(debit, credit):
        return False
    if credit["acct_kind"] == "credit":
        return _incoming_card_payment(credit) and (
            _is_transfer_like(credit)
            or (debit["pfc_detailed"] == CARD_PAYMENT and debit["acct_kind"] != "credit"))
    return _is_transfer_like(credit)


def _matched_transfers(txns: list[dict[str, Any]], window_days: int = 7) -> set[str]:
    """Match equal/opposite linked transfers, closest dates first, once per leg.

    Card credits with inconsistent categories need corroborating payment evidence.
    Peer payments never pair. Stable IDs break ties independently of query range.
    """
    cands = [t for t in txns if not _is_peer_payment(t)]
    outs = [t for t in cands if t["amount"] > 0 and _is_transfer_like(t)]
    ins = defaultdict(list)
    for t in cands:
        if t["amount"] < 0 and (_is_transfer_like(t) or t["acct_kind"] == "credit"):
            ins[round(-t["amount"] * 100)].append(t)
    days = {t["transaction_id"]: date.fromisoformat(t["date"]) for t in cands}
    pairs = []
    for o in outs:
        for i in ins[round(o["amount"] * 100)]:
            if i["account_id"] == o["account_id"]:
                continue
            if not _transfer_compatible(o, i):
                continue
            gap = abs((days[i["transaction_id"]] - days[o["transaction_id"]]).days)
            if gap <= window_days:
                pairs.append((gap, o["date"], o["transaction_id"], i["transaction_id"]))
    matched: set[str] = set()
    by_id = {t["transaction_id"]: t for t in txns}
    for _, _, oid, iid in sorted(pairs):
        if oid not in matched and iid not in matched:
            matched.update({oid, iid})
            _record_pairs([by_id[oid], by_id[iid]])
            _mark_owner_pair([by_id[oid], by_id[iid]])
    _match_split_card_payments(txns, matched, window_days)
    return matched


def _match_split_card_payments(txns, matched: set[str], window_days: int) -> None:
    """A card payment split across 2-3 legs on one side (e.g. one $500 debit
    posting as $300 + $200 card credits, or vice versa). Without this the
    unmatched debit would count as an unlinked-card payment while its card
    credits are already internal — double counting."""
    debits = [t for t in txns if t["pfc_detailed"] == CARD_PAYMENT and t["amount"] > 0
              and t["acct_kind"] != "credit" and not _is_peer_payment(t) and t["transaction_id"] not in matched]
    credits = [t for t in txns if t["acct_kind"] == "credit" and t["amount"] < 0
               and not _is_peer_payment(t) and t["transaction_id"] not in matched]

    def near(a, b):
        return abs((date.fromisoformat(a["date"]) - date.fromisoformat(b["date"])).days) <= window_days

    for one, many in ((debits, credits), (credits, debits)):
        for target in one:
            if target["transaction_id"] in matched:
                continue
            pool = [m for m in many if m["transaction_id"] not in matched and near(target, m)
                    and (_transfer_compatible(target, m) if one is debits else _transfer_compatible(m, target))][:12]
            for k in (2, 3):
                hit = next((c for c in combinations(pool, k)
                            if abs(sum(x["amount"] for x in c) + target["amount"]) < 0.01
                            # credits split from one debit must land on the same card
                            and (one is credits or len({x["account_id"] for x in c}) == 1)), None)
                if hit:
                    matched.add(target["transaction_id"])
                    matched.update(x["transaction_id"] for x in hit)
                    _record_pairs([target, *hit])
                    _mark_owner_pair([target, *hit])
                    break


def _record_pairs(group):
    for t in group:
        t["_transfer_pairs"] = [{"transaction_id": o["transaction_id"], "date": o["date"], "amount": o["amount"]}
                                for o in group if t["amount"] * o["amount"] < 0]


def _mark_owner_pair(group):
    if len({bool(t.get("is_business")) for t in group}) < 2:
        return
    # In split payments mark only opposite-book legs; same-book legs stay internal.
    for t in group:
        if not any(bool(t.get("is_business")) != bool(o.get("is_business")) and t["amount"] * o["amount"] < 0 for o in group):
            continue
        business_out = (t["amount"] > 0) == bool(t.get("is_business"))
        t["owner_flow"] = "owner_draw" if business_out else "owner_contribution"
        t["owner_amount"] = min(abs(t["amount"]), sum(abs(o["amount"]) for o in group
            if bool(t.get("is_business")) != bool(o.get("is_business")) and t["amount"] * o["amount"] < 0))


def classify(txns: list[dict[str, Any]], cfg: Config) -> None:
    """Annotate each transaction with a `flow` bucket: income | other_inflow |
    spending | card_payment_unlinked | external_transfer_out | investment | internal"""
    for t in txns:
        t.pop("_transfer_pairs", None)
    matched = _matched_transfers(txns)
    for t in txns:
        text = f"{t['name']} {t['merchant_name'] or ''}".lower()
        cat, det, amt = t["category"], t["pfc_detailed"] or "", t["amount"]
        key = normalize_merchant(t.get("merchant_name") or t.get("name"))
        override, rule = t.get("flow_override"), t.get("flow_rule")
        if override:
            t["flow"] = override
            reason, detail = "flow_override", key
        elif rule and compatible(rule, amt):
            t["flow"] = rule
            reason, detail = ("transaction_rule", t["flow_rule_id"]) if t.get("flow_rule_id") else ("flow_rule", key)
        elif t.get("owner_flow"):
            t["flow"] = t["owner_flow"]
            reason, detail = "owner_flow", t["owner_flow"]
        elif t["transaction_id"] in matched:
            t["flow"] = "internal"
            reason, detail = "matched_transfer", t.get("_transfer_pairs", [])
        elif any(p in text for p in cfg.internal_transfer_patterns):
            t["flow"] = "internal"
            reason, detail = "internal_pattern", next(p for p in cfg.internal_transfer_patterns if p in text)
        elif _card_refund_evidence(t):
            t["flow"] = "spending"
            reason, detail = "card_refund", "Refund or merchant evidence"
        elif _incoming_card_payment(t):
            # Payment received on a linked card from an unlinked source.
            t["flow"] = "internal"
            reason, detail = "incoming_card_payment", "Payment received on a linked card"
        elif det == CARD_PAYMENT and amt > 0:
            # Payment to a card that isn't linked: real money out, the spending
            # itself is invisible to us.
            t["flow"] = "card_payment_unlinked"
            reason, detail = "card_payment_unlinked", det
        elif det == INVESTMENT_OUT:
            t["flow"] = "investment"
            reason, detail = "investment", det
        elif amt < 0 and (cat == "INCOME" or any(p in text for p in cfg.all_income_patterns())):
            t["flow"] = "income"
            reason, detail = "income", "category INCOME" if cat == "INCOME" else next(p for p in cfg.all_income_patterns() if p in text)
        elif cat in ("TRANSFER_IN", "TRANSFER_OUT", "INCOME"):
            t["flow"] = "other_inflow" if amt < 0 else "external_transfer_out"
            reason, detail = "plaid_transfer_category", cat
        else:
            # Consumption, incl. non-card loan payments; negative = refund.
            t["flow"] = "spending"
            reason, detail = "default_spending", "Default consumption bucket"
        t["flow_reason"] = {"code": reason, "detail": detail}
        t["flow_source"] = {"flow_override": "override", "flow_rule": "rule", "transaction_rule": "rule"}.get(reason, "auto")
        t["flow_label"] = FLOW_LABELS.get(t["flow"], t["flow"].replace("_", " ").title())


def load_classified(conn, cfg: Config, start: str | None = None, end: str | None = None,
                    person_id: int | None = None, books: str = "personal") -> list[dict[str, Any]]:
    """Classify the full settled history before filtering by date, person or books."""
    if books not in ("personal", "business"):
        raise ValueError("books must be personal or business")
    for value in (start, end):
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("dates must be YYYY-MM-DD")
    if start is not None and end is not None and start > end:
        raise ValueError("start must be on or before end")
    # A query-relative pad lets competing payments change partners at a date
    # boundary. The household history is small; amount-indexed matching keeps
    # full-history classification inexpensive and consistent for every report.
    txns = _load_txns(conn)
    classify(txns, cfg)
    if person_id is not None and books == "personal":
        # Preserve per-person treatment of transfers to the other personal owner,
        # while retaining owner movements discovered across the whole household.
        txns = [t for t in txns if t["person_id"] == person_id]
        # Never discover new business/owner pairs after removing the other
        # person: competing transfer legs can otherwise switch books. Only
        # reclassify personal rows; global owner annotations remain authoritative.
        classify([t for t in txns if book_rules.in_books(t, "personal")], cfg)
    return [t for t in txns if book_rules.in_books(t, books)
            and (not start or t["date"] >= start) and (not end or t["date"] <= end)]


def profit_and_loss(conn, cfg: Config, start: str, end: str) -> dict[str, Any]:
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError("start must be on or before end")
    txns = load_classified(conn, cfg, start, end, books="business")
    expenses = defaultdict(float)
    income = draws = contributions = 0.0
    for t in txns:
        if t["flow"] == "income":
            income -= t["amount"]
        elif t["flow"] in ("spending", "card_payment_unlinked"):
            expenses[t["category"]] += t["amount"]
        elif t["flow"] == "owner_draw":
            draws += t["owner_amount"]
        elif t["flow"] == "owner_contribution":
            contributions += t["owner_amount"]
    total = sum(expenses.values())
    return {"start": start, "end": end, "income": _r(income), "expenses": _r(total),
            "net_profit": _r(income - total), "owner_draws": _r(draws),
            "owner_contributions": _r(contributions),
            "expenses_by_category": [{"category": c, "label": cfg.label(c), "amount": _r(v)}
                                     for c, v in sorted(expenses.items(), key=lambda x: -x[1])],
            "unclassified_inflows": _r(-sum(t["amount"] for t in txns if t["flow"] == "other_inflow")),
            "external_transfers_out": _r(sum(t["amount"] for t in txns if t["flow"] == "external_transfer_out")),
            "data_freshness": freshness(conn, datetime.now(timezone.utc), books="business")}


def money_flow(conn, cfg: Config, start: str, end: str, person_id: int | None = None,
               books: str = "personal") -> dict[str, Any]:
    """Balanced, nonnegative Sankey edges; signed category totals retain refunds.

    All arithmetic uses integer cents. Investing is part of saving, as in
    month_summaries. Unclassified deposits are disclosed but never called income.
    Business equity is separate from operating profit and the cashflow net.
    """
    txns = load_classified(conn, cfg, start, end, person_id, books)
    cents = lambda v: int(round(v * 100))
    sources, cats = defaultdict(int), defaultdict(int)
    buckets = defaultdict(int)
    for t in txns:
        f, amount = t["flow"], cents(t["amount"])
        buckets[f] += amount
        if f == "income":
            sources[t["merchant"] or "Other income"] -= amount
        elif f == "spending":
            cats[t["category"]] += amount
    income = -buckets["income"]
    spending = buckets["spending"] + buckets["card_payment_unlinked"]
    transfers = buckets["external_transfer_out"]
    draws = sum(cents(t["owner_amount"]) for t in txns if t["flow"] == "owner_draw")
    contributions = sum(cents(t["owner_amount"]) for t in txns if t["flow"] == "owner_contribution")
    net = income - spending - transfers  # exactly the cashflow tool's net
    retained = net - draws + contributions
    invested = buckets["investment"]
    cash_retained = retained - invested
    pct = lambda v: round(v / income * 100, 1) if income > 0 else None
    money = lambda v: v / 100
    nodes, links, ranked = [], [], []

    def node(key, label, value, side, kind, categories=None, flows=None):
        n = {"id": key, "label": label, "amount": money(abs(value)),
             "pct_income": pct(abs(value)), "side": side, "kind": kind,
             "categories": categories or [], "flows": flows or []}
        nodes.append(n)
        return n

    center = node("income", "Total funding", 0, "middle", "income")

    def grouped(rows, limit, denominator):
        ordered = sorted(rows, key=lambda r: (-r[1], r[0]))
        keep, other = [], []
        for row in ordered:
            (keep if len(keep) < limit and row[1] >= denominator * .02 else other).append(row)
        if not keep and other:
            keep.append(other.pop(0))
        return keep, other

    keep, other = grouped(list(sources.items()), 6, income)
    for i, (label, value) in enumerate(keep):
        if value:
            node(f"source:{i}", label, value, "left", "income")
    if other:
        node("source:other", "Other income", sum(v for _, v in other), "left", "income")
    if contributions:
        node("contributions", "Owner contributions", contributions, "left", "equity")

    for cat, value in sorted(cats.items(), key=lambda r: (-r[1], r[0])):
        ranked.append({"category": cat, "label": cfg.label(cat), "amount": money(value),
                       "pct_income": pct(value), "categories": [cat], "flows": ["spending"],
                       "kind": "spending"})
    positive = [(c, v) for c, v in cats.items() if v > 0]
    keep, other = grouped(positive, 8, max(income, sum(v for _, v in positive)))
    for cat, value in keep:
        node("category:" + cat, cfg.label(cat), value, "right", "spending", [cat], ["spending"])
    if other:
        node("category:other", "Other spending", sum(v for _, v in other), "right", "spending",
             [c for c, _ in other], ["spending"])
    for cat, value in cats.items():
        if value < 0:
            node("refund:" + cat, cfg.label(cat) + " · net refund", value, "left", "refund", [cat], ["spending"])
    for key, label, value, kind in [
        ("card_payment_unlinked", "Unlinked card payments", buckets["card_payment_unlinked"], "card"),
        ("external_transfer_out", "Transfers to people / apps", transfers, "transfer"),
        ("owner_draw", "Owner draws", draws, "equity"),
        ("investment", "Investing", invested, "saving"),
    ]:
        if value:
            node(key, label, value, "right" if value > 0 else "left", kind, flows=[key])
            ranked.append({"category": None, "label": label, "amount": money(value),
                           "pct_income": pct(value), "categories": [], "flows": [key], "kind": kind})
    if cash_retained > 0:
        node("saved", "Cash retained (excl. investing)", cash_retained, "right", "saving")
    elif cash_retained < 0:
        node("deficit", "From savings / financing", -cash_retained, "left", "deficit")
    for n in nodes:
        if n["side"] == "middle":
            continue
        links.append({"source": n["id"] if n["side"] == "left" else "income",
                      "target": "income" if n["side"] == "left" else n["id"],
                      "amount": n["amount"], "pct_income": n["pct_income"]})
    center["throughput"] = money(sum(cents(n["amount"]) for n in nodes if n["side"] == "left"))
    center["amount"] = center["throughput"]
    center["pct_income"] = pct(cents(center["amount"]))
    fresh = freshness(conn, datetime.now(timezone.utc), person_id, books)
    lo, hi = coverage(conn, fresh, person_id, books)
    partial = not lo or not hi or start < lo.isoformat() or end > hi.isoformat()
    return {"start": start, "end": end, "books": books, "person_id": person_id if books == "personal" else None,
            "nodes": nodes, "links": links, "breakdown": sorted(ranked, key=lambda r: (-r["amount"], r["label"])),
            "totals": {"income": money(income), "spending": money(spending), "saved": money(net),
                       "savings_rate": pct(net), "transfers_out": money(transfers),
                       "invested": money(invested), "unlinked_card_payments": money(buckets["card_payment_unlinked"]),
                       "cash_retained": money(cash_retained), "owner_draws": money(draws),
                       "owner_contributions": money(contributions), "retained": money(retained),
                       "net_profit": money(income - spending),
                       "unclassified_inflows": money(-buckets["other_inflow"])},
            "coverage": {"start": lo.isoformat() if lo else None, "end": hi.isoformat() if hi else None,
                         "partial": bool(partial), "data_freshness": fresh},
            "definitions": {"saved": "Income minus spending (including unlinked card payments) minus transfers out; includes investing. Same as cashflow net.",
                            "cash_retained": "Retained minus investing. A negative amount is a funding gap, not evidence of a particular savings withdrawal or loan.",
                            "funding": "Income, net refunds, owner contributions and funding gap. Unclassified deposits are excluded.",
                            "retained": "Saved minus owner draws plus owner contributions. Contributions are capital, not profit.",
                            "refunds": "Refunds net against their categories; negative categories enter from the left.",
                            "coverage": "Earliest observed settled transaction through oldest relevant bank sync; not guaranteed bank history."}}


# ---------- month coverage ----------

def _month_bounds(month: str) -> tuple[date, date]:
    y, m = map(int, month.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def coverage(conn, fresh: dict[str, Any], person_id: int | None = None, books: str = "personal") -> tuple[date | None, date | None]:
    txns = load_classified(conn, Config(Path("."), Path(".")), person_id=person_id, books=books)
    lo = min((t["date"] for t in txns), default=None)
    hi = fresh["transactions_synced_through"]
    return (date.fromisoformat(lo) if lo else None, date.fromisoformat(hi) if hi else None)


def month_summaries(txns, cov_start: date, cov_end: date) -> list[dict[str, Any]]:
    by_month: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for t in txns:
        by_month[t["date"][:7]][t["flow"]] += t["amount"]
    out = []
    for month in sorted(by_month):
        first, last = _month_bounds(month)
        b = by_month[month]
        income = -b["income"]
        spending = b["spending"] + b["card_payment_unlinked"]
        ext_out = b["external_transfer_out"]
        invested = b["investment"]
        net = income - spending - ext_out  # investing is saving, so not subtracted
        out.append({
            "month": month,
            "complete": first >= cov_start and last <= cov_end,
            "take_home_income": _r(income),
            "other_inflows_unclassified": _r(-b["other_inflow"]),
            "spending": _r(spending),
            "of_which_unlinked_card_payments": _r(b["card_payment_unlinked"]),
            "transfers_out_to_people_or_apps": _r(ext_out),
            "invested": _r(invested),
            "net": _r(net),
            "savings_rate_pct_of_take_home": round(net / income * 100, 1) if income > 0 else None,
        })
    return out


def averages(months: list[dict[str, Any]]) -> dict[str, Any]:
    full = [m for m in months if m["complete"]]
    if not full:
        return {"complete_months_used": 0}
    n = len(full)
    avg = lambda k: round(sum(m[k] for m in full) / n, 2)  # noqa: E731
    return {
        "complete_months_used": n,
        "months": [m["month"] for m in full],
        "avg_monthly_take_home_income": avg("take_home_income"),
        "avg_monthly_spending": avg("spending"),
        "avg_monthly_transfers_out": avg("transfers_out_to_people_or_apps"),
        "avg_monthly_invested": avg("invested"),
        "avg_monthly_net": avg("net"),
    }


# ---------- recurring ----------

PERIOD_DAYS = {"WEEKLY": 7, "BIWEEKLY": 14, "SEMI_MONTHLY": 15, "MONTHLY": 30,
               "QUARTERLY": 91, "SEMI_ANNUALLY": 182, "ANNUALLY": 365}


def _stream_amount(r) -> float | None:
    return r["last_amount"] if r["last_amount"] is not None else r["average_amount"]


def _same_merchant(a: str | None, b: str | None) -> bool:
    """'hope chapel' vs 'hope chapel saint': equal keys, or the shorter key
    has 2+ words and is a word-prefix of the longer. Single-word prefixes are
    too loose ('apple' vs 'apple music')."""
    ka, kb = normalize_merchant(a), normalize_merchant(b)
    if not ka or not kb:
        return False
    short, long_ = sorted((ka, kb), key=len)
    return long_ == short or (len(short.split()) >= 2 and long_.startswith(short + " "))


def _drop_duplicate_streams(rows) -> list:
    """Keep Plaid's copy only with matching charge evidence, not just a merchant.

    Separate subscriptions can share an account, merchant and cadence. A stale
    local copy needs an identical bank descriptor, overlapping history and the
    same billing phase; a current copy needs the same charge date and amount.
    """
    plaid = [r for r in rows if r["source"] == "plaid"]

    def same_charge(p, h):
        pa, ha = _stream_amount(p), _stream_amount(h)
        if pa is None or ha is None or abs(pa - ha) > 0.005:
            return False
        pd, hd = p.get("last_date"), h.get("last_date")
        if not pd or not hd:
            return False
        if pd == hd:
            return True
        descriptor = normalize_merchant(p.get("description"))
        if (not descriptor or descriptor != normalize_merchant(h.get("description"))
                or not p.get("first_date") or not p["first_date"] <= hd < pd):
            return False
        newer, older = date.fromisoformat(pd), date.fromisoformat(hd)
        frequency = p["frequency"]
        if frequency in {"WEEKLY", "BIWEEKLY"}:
            period = PERIOD_DAYS[frequency]
            phase = (newer - older).days % period
            return min(phase, period - phase) <= 1
        months = (newer.year - older.year) * 12 + newer.month - older.month
        period = {"MONTHLY": 1, "QUARTERLY": 3, "SEMI_ANNUALLY": 6, "ANNUALLY": 12}.get(frequency)
        return bool(period and months % period == 0 and abs(newer.day - older.day) <= 3)

    def identity(p, h):
        pm, hm = normalize_merchant(p["merchant_name"]), normalize_merchant(h["merchant_name"])
        pd, hd = normalize_merchant(p.get("description")), normalize_merchant(h.get("description"))
        if pd and hd:
            return pd == hd
        return pm == hm or bool(pd and pd == hm) or bool(hd and hd == pm)

    def dup(h):
        return h["account_id"] is not None and any(
            p["account_id"] == h["account_id"] and p["frequency"] == h["frequency"]
            and identity(p, h) and same_charge(p, h) for p in plaid)

    return [r for r in rows if r["source"] == "plaid" or not dup(r)]


def _stream_status(r, synced_through: str | None) -> str:
    """active | possibly_cancelled (due date passed, no charge, judged against
    the stream's own bank sync) | due_date_unknown."""
    if not r["next_due_date"]:
        return "due_date_unknown"
    if not synced_through:
        return "active"
    grace = max(15, round(PERIOD_DAYS.get(r["frequency"], 30) * 0.25))
    cutoff = (date.fromisoformat(synced_through[:10]) - timedelta(days=grace)).isoformat()
    return "possibly_cancelled" if r["next_due_date"] < cutoff else "active"


def recurring(conn, cfg: Config, person_id: int | None = None, books: str = "personal") -> list[dict[str, Any]]:
    who, wp = (("", ()) if person_id is None or books == "business" else (" AND a.person_id = ?", (person_id,)))
    rows = conn.execute(
        """SELECT r.*, a.is_business, s.last_sync_at, p.name AS owner
           FROM recurring_streams r
           LEFT JOIN accounts a ON a.account_id = r.account_id
           LEFT JOIN sync_state s ON s.item_id = a.item_id
           LEFT JOIN people p ON p.id = a.person_id
           WHERE 1 = 1""" + who + """
           ORDER BY r.next_due_date IS NULL, r.next_due_date""",
        wp,
    ).fetchall()
    # Streams with no account have no bank sync to judge lapse by; use the
    # oldest sync (conservative: least likely to call a live bill cancelled).
    oldest_sync = conn.execute("SELECT MIN(last_sync_at) d FROM sync_state").fetchone()["d"]
    # The stream detector's category is unreliable (it tagged a donation as a
    # restaurant), so use the latest real charge's effective category (overrides
    # and web-UI merchant rules applied): same account first, then any account,
    # then the stream's own category. Refunds/credits are ignored.
    by_acct: dict[tuple[str, str], str] = {}
    any_acct: dict[str, str] = {}
    for t in load_classified(conn, cfg, person_id=person_id, books=books):  # oldest first, so the newest wins
        if t["amount"] <= 0:
            continue
        key = normalize_merchant(t["merchant"])
        by_acct[(t["account_id"], key)] = t["category"]
        any_acct[key] = t["category"]
    merchant_rules = book_rules.rules(conn)
    rows = [dict(r) for r in rows]
    all_txns = _load_txns(conn)
    classify(all_txns, cfg)
    flows = {t["transaction_id"]: t["flow"] for t in all_txns}
    for r in rows:
        r.update(book_rules.stream_state(conn, r, merchant_rules, flows))
    rows = [r for r in rows if book_rules.in_books(r, books)]
    rows = _drop_duplicate_streams(rows)
    rows = [r for r in rows if r["is_active"] and r["user_status"] != "ignored"]
    out = []
    for r in rows:
        r.update(price_state(conn, r))
        amt = _stream_amount(r)
        estimate = monthly_equivalent(r)
        key = normalize_merchant(r["merchant_name"])
        out.append({
            "merchant": r["merchant_name"],
            "display_name": stream_display_name(conn, r),
            "stream_id": r["stream_id"],
            "account_id": r["account_id"],
            "owner": r["owner"],
            "flow": r["flow"],
            "frequency": r["frequency"],
            "amount": amt,
            "monthly_equivalent": round(estimate, 2) if estimate is not None else None,
            "last_charged": r["last_date"],
            "next_due": r["next_due_date"],
            "price_increase_pct": r["price_increase_pct"] if r["price_increased"] else None,
            "confirmed_by_user": r["user_status"] == "confirmed",
            "status": _stream_status(r, r["last_sync_at"] or oldest_sync),
            "category": cfg.label(by_acct.get((r["account_id"], key)) or any_acct.get(key) or r["pfc_primary"]),
        })
    return out


def recurring_monthly_amount(row) -> float:
    """Unrounded tool-row estimate for aggregation, matching the API policy."""
    return monthly_equivalent({**row, "last_amount": row["amount"]}) or 0.0


# ---------- ledger ----------

def read_ledger(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


_TZ_LABELS = {"EDT": -4, "EST": -5, "CDT": -5, "CST": -6, "MDT": -6, "MST": -7,
              "PDT": -7, "PST": -8, "UTC": 0, "GMT": 0, "Z": 0}


def _ledger_dt(r: dict[str, Any]) -> datetime | None:
    """occurred_at is often naive with the zone in tz_label (e.g. EDT)."""
    try:
        dt = datetime.fromisoformat(r.get("occurred_at") or "")
    except (TypeError, ValueError):
        return None
    if dt.tzinfo:
        return dt
    off = _TZ_LABELS.get((r.get("tz_label") or "").upper())
    if off is not None:
        return dt.replace(tzinfo=timezone(timedelta(hours=off)))
    return dt.astimezone()  # unlabeled: this box's local zone


def ledger_merchant(r: dict[str, Any]) -> str:
    return (r.get("merchant_or_symbol") or "unknown").strip()


# ---------- affordability ----------

def affordability(
    *,
    price: float,
    pay_with: str,
    balances: dict[str, Any],
    avgs: dict[str, Any],
    recurring_monthly_cost: float,
    protected_savings: float,
    card_paid_in_full: bool,
) -> dict[str, Any]:
    """Deterministic facts + rule flags for a purchase. No verdict."""
    spend = avgs.get("avg_monthly_spending")
    net = avgs.get("avg_monthly_net")
    checking = balances["checking_available"]
    liquid = max(checking + balances["savings_total"] - protected_savings, 0.0)
    upfront_cash = price if pay_with == "checking" else 0.0
    # Cash that eventually leaves: everything unless the card balance is carried.
    cash_used = price if pay_with == "checking" or card_paid_in_full else 0.0
    flags: list[str] = []

    facts: dict[str, Any] = {
        "price": price,
        "pay_with": pay_with,
        "checking_available_before": _r(checking),
        "checking_available_after": _r(checking - upfront_cash),
        "checking_plus_unprotected_savings_before": _r(liquid),
        "cash_used_by_purchase": cash_used,
        "checking_plus_unprotected_savings_after": _r(liquid - cash_used),
    }
    if pay_with == "credit_card" and not card_paid_in_full:
        facts["amount_carried_on_card"] = price
    if spend:
        facts["emergency_fund_months_before"] = round(liquid / spend, 1)
        facts["emergency_fund_months_after"] = round((liquid - cash_used) / spend, 1)
        if facts["emergency_fund_months_after"] < 3:
            flags.append("Emergency fund would be under 3 months of average spending after this purchase.")
        if pay_with == "checking" and checking - price < spend * 0.5:
            flags.append("Checking would drop below half a month of average spending.")
    if pay_with == "checking" and checking - price < 0:
        flags.append("Price exceeds available checking balance — would require moving money from savings.")
    if net is not None:
        facts["avg_monthly_net"] = net
        if net > 0:
            facts["price_as_pct_of_monthly_net"] = round(price / net * 100, 1)
            facts["months_of_net_to_save_for_it"] = round(price / net, 1)
            if price > net:
                flags.append("Price is more than one month of average net cash flow.")
        else:
            facts["months_of_net_to_save_for_it"] = None
            flags.append("Average monthly net cash flow is zero or negative; there is no surplus to absorb this.")
    if recurring_monthly_cost:
        facts["new_recurring_monthly_cost"] = recurring_monthly_cost
        facts["new_recurring_annual_cost"] = round(recurring_monthly_cost * 12, 2)
        if net is not None:
            facts["avg_monthly_net_after_recurring"] = round(net - recurring_monthly_cost, 2)
            if net - recurring_monthly_cost <= 0:
                flags.append("The recurring cost would push average monthly net cash flow to zero or below.")
    if pay_with == "credit_card":
        limit, bal = balances["credit_card_limit"], balances["credit_card_balance"]
        if limit:
            facts["credit_utilization_pct_after"] = round((bal + price) / limit * 100, 1)
            if (bal + price) / limit > 0.30:
                flags.append("Credit utilization would exceed 30%.")
            if bal + price > limit:
                flags.append("Purchase exceeds remaining credit limit.")
        if not card_paid_in_full:
            flags.append("Carrying this on the card means paying interest (often 20%+ APR); total cost will exceed the price.")
    return {"facts": facts, "flags": flags}


def investing_summary(cfg: PersonConfig, avgs: dict[str, Any], months: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Payroll retirement contributions (from config — invisible to the bank feed)
    combined with investing/saving actually seen in linked accounts.

    Bank investing that happened in fewer than half of the complete months is
    treated as occasional: shown separately and left out of the ongoing totals,
    so a single lump-sum transfer isn't presented as a monthly habit."""
    n = cfg.paychecks_per_year
    items = [
        {
            "name": c["name"],
            "account": c.get("account"),
            "paid_by": c.get("paid_by", "you"),
            "per_paycheck": _r(c["per_paycheck"]),
            "per_month": _r(c["per_paycheck"] * n / 12),
            "per_year": _r(c["per_paycheck"] * n),
        }
        for c in cfg.payroll_contributions
    ]

    def total(rows, key):
        return _r(sum(r[key] for r in rows))

    yours = [i for i in items if i["paid_by"] == "you"]
    payroll_month = total(items, "per_month")
    # None when there are no complete months of bank data — unknown, not zero.
    bank_invested = avgs.get("avg_monthly_invested")
    bank_net = avgs.get("avg_monthly_net")  # already includes bank_invested
    complete = [m for m in months or [] if m["complete"]]
    invest_months = [{"month": m["month"], "invested": m["invested"]} for m in complete if m["invested"] > 0]
    occasional = bool(complete) and bank_invested is not None and len(invest_months) * 2 < len(complete)
    if occasional:
        # Net never subtracts investing, so it needs no adjustment here.
        bank_invested = 0.0
    gross = cfg.gross_annual_salary
    out: dict[str, Any] = {
        "paychecks_per_year": n,
        "payroll_contributions": items,
        "payroll_totals": {
            "your_contributions_per_month": total(yours, "per_month"),
            "employer_match_per_month": _r(payroll_month - total(yours, "per_month")),
            "all_per_month": payroll_month,
            "your_contributions_per_year": total(yours, "per_year"),
            "all_per_year": total(items, "per_year"),
        },
        "from_bank_data_avg_per_month": {
            "invested_from_linked_accounts": bank_invested,
            "take_home_not_spent": bank_net,
        },
        "bank_investing_pattern": None if not complete else "occasional" if occasional else "regular",
        "bank_investing_by_month": invest_months,
        "total_retirement_and_investing_per_month": _r(payroll_month + bank_invested) if bank_invested is not None else None,
        "total_saved_and_invested_per_month": _r(payroll_month + bank_net) if bank_net is not None else None,
    }
    if gross:
        mo = gross / 12

        def pct(x):
            return round(x / mo * 100, 1) if x is not None else None

        out["pct_of_gross_base_salary"] = {
            "your_payroll_contributions": pct(total(yours, "per_month")),
            "payroll_contributions_incl_employer_match": pct(payroll_month),
            "retirement_and_investing_incl_bank": pct(out["total_retirement_and_investing_per_month"]),
            "everything_saved_and_invested": pct(out["total_saved_and_invested_per_month"]),
        }
    return out


def household_facts(conn: sqlite3.Connection) -> str:
    try:
        rows = conn.execute("SELECT p.name, f.text FROM household_facts f LEFT JOIN people p ON p.id=f.person_id ORDER BY f.person_id IS NULL, f.person_id, f.created_at, f.fact_id").fetchall()
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc): return ''
        raise
    groups = {}
    for row in rows: groups.setdefault(row['name'] or 'Shared', []).append(row['text'])
    return '\n\n'.join('## ' + name + '\n' + '\n'.join('- ' + text for text in texts) for name, texts in groups.items())
