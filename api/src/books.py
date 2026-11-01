"""Business designation shared by the API and read-only finance tools."""
from typing import Literal
from .categorize import normalize_merchant

Books = Literal["personal", "business"]
OWNER_FLOWS = ("owner_draw", "owner_contribution")


def effective_business(override, rule, account_default):
    if override is not None:
        return bool(override), "override"
    if rule is not None:
        return bool(rule), "rule"
    return bool(account_default), "account"


def rules(conn):
    return {r["merchant_normalized"]: r["is_business"] for r in conn.execute("SELECT * FROM business_rules")}


def annotate(row, merchant_rules, conditional=None):
    row["effective_business"], row["business_provenance"] = effective_business(
        row.get("business_override"),
        conditional["is_business"] if conditional else merchant_rules.get(normalize_merchant(row.get("merchant_name") or row.get("name"))),
        row.get("is_business", 0))
    row["business_rule_id"] = conditional["id"] if conditional else None
    return row


def in_books(t, books):
    if t.get("flow") in OWNER_FLOWS:
        # One business-account leg only: count equity movements once.
        return books == "business" and bool(t.get("is_business"))
    if books == "business":
        return bool(t["effective_business"])
    return not t.get("is_business") and not t["effective_business"]


def stream_state(conn, stream, merchant_rules, flows):
    # Latest settled matching charge controls a stream's designation. The
    # classified flow also excludes personal recurring owner movements.
    key = normalize_merchant(stream["merchant_name"])
    state = {"is_business": stream.get("is_business", 0), "flow": None}
    override = None
    conditional = None
    from finance_mcp.rules import load_rules, winners
    transaction_rules = load_rules(conn)
    rows = conn.execute("SELECT transaction_id, account_id, name, merchant_name, amount, business_override FROM transactions "
                        "WHERE account_id = ? AND pending = 0 ORDER BY date DESC, transaction_id DESC",
                        (stream["account_id"],))
    for t in rows:
        if normalize_merchant(t["merchant_name"] or t["name"]) == key:
            flow = flows.get(t["transaction_id"])
            # Negative owner legs must still be excluded from personal bills.
            # Ordinary refunds/credits (and zero amounts) never reset a charge's
            # designation. This helper is shared by the API and agent tools.
            if t["amount"] > 0 or flow in OWNER_FLOWS:
                override = t["business_override"]
                conditional = winners(transaction_rules, dict(t))["is_business"]
                state["flow"] = flow
                break
    state["effective_business"], state["business_provenance"] = effective_business(
        override, conditional["is_business"] if conditional else merchant_rules.get(key), state["is_business"])
    return state
