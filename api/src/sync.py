from __future__ import annotations

import logging
from typing import Any

from . import db, recurring
from .plaid_client import PlaidClient, PlaidError

logger = logging.getLogger("finance-quest")

SYNC_PAGE_SIZE = 500


def _apply_changes(
    db_path: str,
    added: list[dict[str, Any]],
    modified: list[dict[str, Any]],
    removed: list[dict[str, Any]],
) -> None:
    """Apply one full sync pass in a single DB transaction."""
    now = db.utcnow()
    with db.connect(db_path) as conn:
        for t in added + modified:
            pfc = t.get("personal_finance_category") or {}
            # A posted transaction that replaces a pending one carries the
            # pending row's id — drop the stale pending row, keeping the user's
            # edits (books, category, event) made while it was pending.
            carried = {"business_override": None, "category_override": None, "event_id": None, "reviewed_at": None}
            if t.get("pending_transaction_id"):
                pending_row = conn.execute(
                    "SELECT business_override, category_override, event_id, reviewed_at FROM transactions WHERE transaction_id = ?",
                    (t["pending_transaction_id"],)).fetchone()
                if pending_row:
                    carried = dict(pending_row)
                conn.execute(
                    "DELETE FROM transactions WHERE transaction_id = ?",
                    (t["pending_transaction_id"],),
                )
            conn.execute(
                """INSERT INTO transactions
                   (transaction_id, account_id, amount, iso_currency, date, datetime,
                    authorized_date, name, merchant_name, pending, pending_transaction_id,
                    payment_channel, pfc_primary, pfc_detailed, updated_at, business_override,
                    category_override, event_id, reviewed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(transaction_id) DO UPDATE SET
                     account_id = excluded.account_id,
                     amount = excluded.amount,
                     iso_currency = excluded.iso_currency,
                     date = excluded.date,
                     datetime = excluded.datetime,
                     authorized_date = excluded.authorized_date,
                     name = excluded.name,
                     merchant_name = excluded.merchant_name,
                     pending = excluded.pending,
                     pending_transaction_id = excluded.pending_transaction_id,
                     payment_channel = excluded.payment_channel,
                     pfc_primary = excluded.pfc_primary,
                     pfc_detailed = excluded.pfc_detailed,
                     updated_at = excluded.updated_at,
                     business_override = COALESCE(transactions.business_override, excluded.business_override),
                     category_override = COALESCE(transactions.category_override, excluded.category_override),
                     event_id = COALESCE(transactions.event_id, excluded.event_id),
                     reviewed_at = COALESCE(transactions.reviewed_at, excluded.reviewed_at)""",
                (
                    t["transaction_id"],
                    t["account_id"],
                    t["amount"],
                    t.get("iso_currency_code") or "USD",
                    t["date"],
                    t.get("datetime"),
                    t.get("authorized_date"),
                    t.get("name") or "",
                    t.get("merchant_name"),
                    int(bool(t.get("pending"))),
                    t.get("pending_transaction_id"),
                    t.get("payment_channel"),
                    pfc.get("primary"),
                    pfc.get("detailed"),
                    now,
                    carried["business_override"],
                    carried["category_override"],
                    carried["event_id"],
                    carried["reviewed_at"],
                ),
            )
        for r in removed:
            conn.execute(
                "DELETE FROM transactions WHERE transaction_id = ?",
                (r["transaction_id"],),
            )
        conn.commit()


async def sync_item(pc: PlaidClient, db_path: str, item: dict[str, Any]) -> dict[str, Any]:
    """Cursor-loop /transactions/sync for one item. The cursor is persisted only
    after a fully successful pagination loop (Plaid's documented pattern)."""
    item_id = item["item_id"]
    token = item["access_token"]
    cursor = db.get_cursor(db_path, item_id)

    added: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []

    try:
        next_cursor = cursor
        while True:
            page = await pc.transactions_sync(token, next_cursor, count=SYNC_PAGE_SIZE)
            added.extend(page.get("added", []))
            modified.extend(page.get("modified", []))
            removed.extend(page.get("removed", []))
            next_cursor = page.get("next_cursor")
            if not page.get("has_more"):
                break
    except PlaidError as e:
        status = "login_required" if e.error_code == "ITEM_LOGIN_REQUIRED" else "error"
        db.set_item_status(db_path, item_id, status, e.error_code)
        db.save_sync_result(db_path, item_id, cursor=None, status=f"error:{e.error_code}")
        logger.warning("Sync failed for item %s: %s", item_id, e)
        return {"item_id": item_id, "status": f"error:{e.error_code}",
                "added": 0, "modified": 0, "removed": 0}

    _apply_changes(db_path, added, modified, removed)
    db.save_sync_result(
        db_path, item_id, cursor=next_cursor, status="ok",
        added=len(added), modified=len(modified), removed=len(removed),
    )
    db.set_item_status(db_path, item_id, "ok", None)

    # Refresh recurring streams; gracefully fall back to the local heuristic
    # when the endpoint isn't enabled for this plan.
    recurring_response = None
    try:
        recurring_response = await pc.recurring_get(token)
    except PlaidError as e:
        logger.info("recurring/get unavailable for %s (%s); using heuristic", item_id, e.error_code)
    streams = recurring.refresh_for_item(db_path, item_id, recurring_response, db.local_today())

    logger.info("Synced %s: +%d ~%d -%d txns, %d streams",
                item_id, len(added), len(modified), len(removed), streams)
    return {"item_id": item_id, "status": "ok", "added": len(added),
            "modified": len(modified), "removed": len(removed), "streams": streams}
