from __future__ import annotations

import json
import csv
import io
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import date, timedelta
import calendar
from collections import Counter
from statistics import median
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

from . import recurring, books as book_rules
from .flows import OVERRIDABLE_FLOWS, FLOW_LABELS, compatible
from .models import FlowPatch, FlowRulePut, ReviewedBatch
from .merchants import display_name
from .books import Books
from . import chat, db, networth, proposals
from .classification_writes import Writer, decode
from .categorize import PFC_PRIMARY, UNCATEGORIZED, effective_category, is_valid_category, normalize_merchant
from .config import Settings, get_settings
from .models import BusinessPatch, BusinessLabelPut, BudgetPut, CategoryPatch, ChatRequest, LinkExchangeRequest, LinkTokenRequest, OwnerPatch, PersonPut, ReviewedPatch, RecurringCancelPatch
from .plaid_client import PlaidClient, PlaidError
from .sync import sync_item

logger = logging.getLogger("finance-quest")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    db.init_db(settings.db_path)
    logger.info("DB ready at %s (plaid env: %s)", settings.db_path, settings.plaid_env)
    yield


app = FastAPI(title="Finance Quest", version="0.1.0", lifespan=lifespan)


class APIGZipMiddleware(GZipMiddleware):
    async def __call__(self, scope, receive, send):
        # Chat is SSE on the API port. Bypass compression entirely so streaming
        # stays unbuffered, including with older supported Starlette releases.
        if scope['type'] == 'http' and scope['path'] == '/chat':
            await self.app(scope, receive, send)
        else:
            await super().__call__(scope, receive, send)


app.add_middleware(APIGZipMiddleware, minimum_size=512, compresslevel=6)


def _allowed_origin(origin: str, host: str | None) -> bool:
    """Allow this API's hostname (on any port) plus explicit trusted origins."""
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    configured = {value.strip().rstrip("/") for value in os.environ.get("ALLOWED_ORIGINS", "").split(",") if value.strip()}
    if origin.rstrip("/") in configured:
        return True
    return parsed.hostname == urlsplit(f"//{host or ''}").hostname


class OriginProtectionMiddleware:
    """CORS for LAN aliases, and reject cross-site writes before route handling."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {key.decode().lower(): value.decode() for key, value in scope["headers"]}
        origin = headers.get("origin")
        allowed = bool(origin and _allowed_origin(origin, headers.get("host")))
        method = scope["method"]
        if origin and method not in {"GET", "HEAD", "OPTIONS"} and not allowed:
            await JSONResponse({"detail": "cross-origin writes are not allowed"}, status_code=403)(scope, receive, send)
            return
        if method == "OPTIONS" and headers.get("access-control-request-method") and allowed:
            requested_headers = headers.get("access-control-request-headers")
            response_headers = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Methods": "DELETE, GET, HEAD, OPTIONS, PATCH, POST, PUT", "Vary": "Origin"}
            if requested_headers:
                response_headers["Access-Control-Allow-Headers"] = requested_headers
            await Response(status_code=200, headers=response_headers)(scope, receive, send)
            return

        async def send_with_cors(message):
            if allowed and message["type"] == "http.response.start":
                message.setdefault("headers", []).extend([
                    (b"access-control-allow-origin", origin.encode()),
                    (b"vary", b"Origin"),
                ])
            await send(message)

        await self.app(scope, receive, send_with_cors)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(OriginProtectionMiddleware)


def _person(settings: Settings, person: int | None) -> int | None:
    """`person` query param: a people.id, or omitted for everyone (Together)."""
    if person is not None and not db.person_exists(settings.db_path, person):
        raise HTTPException(404, f"unknown person {person}")
    return person


def _plaid(settings: Settings) -> PlaidClient:
    return PlaidClient(
        settings.plaid_base_url,
        settings.plaid_client_id,
        settings.active_secret,
        timeout=settings.plaid_timeout_seconds,
    )


# ---------- health ----------

@app.get("/health")
async def health():
    settings = get_settings()
    items = [dict(i) for i in db.get_items(settings.db_path)]
    with db.connect(settings.db_path) as conn:
        sync_rows = {r["item_id"]: dict(r) for r in conn.execute("SELECT * FROM sync_state")}
    return {
        "status": "ok" if all(i["status"] == "ok" for i in items) else "degraded",
        "plaid_env": settings.plaid_env,
        "items": [
            {
                "item_id": i["item_id"],
                "institution": i["institution_name"],
                "status": i["status"],
                "error_code": i["error_code"],
                "last_sync_at": (sync_rows.get(i["item_id"]) or {}).get("last_sync_at"),
            }
            for i in items
        ],
    }


# ---------- Link flow ----------

@app.post("/link/token")
async def create_link_token(req: LinkTokenRequest):
    settings = get_settings()
    access_token = None
    if req.item_id:
        item = db.get_item(settings.db_path, req.item_id)
        if not item:
            raise HTTPException(404, f"unknown item {req.item_id}")
        access_token = item["access_token"]
    elif settings.plaid_env == "production" and not settings.allow_production_link:
        # Trial-plan Items are permanent; require an explicit opt-in.
        raise HTTPException(403, "production Link disabled; set ALLOW_PRODUCTION_LINK=1 to connect a new institution")

    async with _plaid(settings) as pc:
        try:
            resp = await pc.create_link_token(access_token=access_token)
        except PlaidError as e:
            raise HTTPException(502, str(e))
    return {"link_token": resp["link_token"], "update_mode": access_token is not None}


@app.post("/link/exchange")
async def exchange(req: LinkExchangeRequest):
    settings = get_settings()
    _person(settings, req.person_id)
    async with _plaid(settings) as pc:
        try:
            ex = await pc.exchange_public_token(req.public_token)
            access_token, item_id = ex["access_token"], ex["item_id"]

            item_resp = await pc.get_item(access_token)
            institution_id = (item_resp.get("item") or {}).get("institution_id")
            institution_name = None
            if institution_id:
                try:
                    inst = await pc.get_institution(institution_id)
                    institution_name = (inst.get("institution") or {}).get("name")
                except PlaidError:
                    pass

            db.insert_item(
                settings.db_path,
                item_id=item_id,
                access_token=access_token,
                institution_id=institution_id,
                institution_name=institution_name,
                environment=settings.plaid_env,
                person_id=req.person_id,
            )

            accounts = (await pc.get_accounts(access_token)).get("accounts", [])
            for acct in accounts:
                db.upsert_account(settings.db_path, item_id, acct)

            item = dict(db.get_item(settings.db_path, item_id))
            sync_result = await sync_item(pc, settings.db_path, item)
        except PlaidError as e:
            raise HTTPException(502, str(e))

    return {
        "item_id": item_id,
        "institution_name": institution_name,
        "accounts": len(accounts),
        "initial_sync": sync_result,
    }


# ---------- sync / balances / snapshots ----------

@app.post("/sync")
async def sync_all(item_id: str | None = None):
    settings = get_settings()
    items = [dict(i) for i in db.get_items(settings.db_path)]
    if item_id:
        items = [i for i in items if i["item_id"] == item_id]
        if not items:
            raise HTTPException(404, f"unknown item {item_id}")
    if not items:
        return {"results": [], "note": "no items connected"}

    results = []
    async with _plaid(settings) as pc:
        for item in items:
            results.append(await sync_item(pc, settings.db_path, item))
    return {"results": results}


@app.post("/refresh/balances")
async def refresh_balances():
    settings = get_settings()
    results = []
    async with _plaid(settings) as pc:
        for item in db.get_items(settings.db_path):
            try:
                accounts = (await pc.get_balances(item["access_token"])).get("accounts", [])
                for acct in accounts:
                    db.upsert_account(settings.db_path, item["item_id"], acct)
                results.append({"item_id": item["item_id"], "accounts": len(accounts), "status": "ok"})
            except PlaidError as e:
                if e.error_code == "ITEM_LOGIN_REQUIRED":
                    db.set_item_status(settings.db_path, item["item_id"], "login_required", e.error_code)
                results.append({"item_id": item["item_id"], "status": f"error:{e.error_code}"})
    return {"results": results}


@app.post("/snapshot")
async def snapshot():
    settings = get_settings()
    today = db.local_today().isoformat()
    refreshed = await refresh_balances()
    refreshed_ids = {result["item_id"] for result in refreshed["results"] if result["status"] == "ok"}
    skipped_ids = {result["item_id"] for result in refreshed["results"] if result["status"] != "ok"}
    count = 0
    for acct in db.get_accounts(settings.db_path):
        if acct["item_id"] not in refreshed_ids:
            continue
        db.upsert_snapshot(
            settings.db_path,
            account_id=acct["account_id"],
            snapshot_date=today,
            current_balance=acct["current_balance"],
            available_balance=acct["available_balance"],
            credit_limit=acct["credit_limit"],
            currency=acct["currency"] or "USD",
        )
        count += 1
    return {"snapshot_date": today, "accounts": count, "skipped_item_ids": sorted(skipped_ids),
            "skipped_items": len(skipped_ids), "refresh": refreshed["results"]}


# ---------- accounts / transactions ----------

@app.get("/accounts")
async def accounts(person: int | None = None, books: Books = "personal", include_all: bool = False):
    settings = get_settings()
    person = _person(settings, person)
    rows = db.get_accounts(settings.db_path, person_id=None if books == "business" or include_all else person)
    return {"accounts": [dict(a) for a in rows if include_all or bool(a["is_business"]) == (books == "business")]}


@app.patch("/accounts/{account_id}/owner")
async def set_account_owner(account_id: str, body: OwnerPatch):
    settings = get_settings()
    _person(settings, body.person_id)
    with db.connect(settings.db_path) as conn:
        cur = conn.execute("UPDATE accounts SET person_id = ? WHERE account_id = ?", (body.person_id, account_id))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "unknown account")
    return {"account_id": account_id, "person_id": body.person_id}


@app.get("/transactions")
async def transactions(
    start: str | None = None,
    end: str | None = None,
    account_id: str | None = None,
    category: str | None = None,
    categories: str | None = None,
    flows: str | None = None,
    search: str | None = None,
    pending: bool | None = None,
    uncategorized: bool = False,
    needs_review: bool = False,
    income: bool = False,
    this_month: bool = False,
    cursor: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    person: int | None = None,
    books: Books = "personal",
    event_id: int | None = None,
    any_books: bool = False,
):
    settings = get_settings()
    clauses, params = ["a.hidden = 0"], []
    if event_id is not None:
        clauses.append("t.event_id = ?"); params.append(event_id)
    if _person(settings, person) is not None and books == "personal":
        clauses.append("a.person_id = ?"); params.append(person)
    if this_month:
        today = db.local_today()
        clauses.extend(["t.date >= ?", "t.date <= ?"])
        params.extend([today.replace(day=1).isoformat(), today.isoformat()])
    if start:
        clauses.append("t.date >= ?"); params.append(start)
    if end:
        clauses.append("t.date <= ?"); params.append(end)
    if account_id:
        clauses.append("t.account_id = ?"); params.append(account_id)
    if search:
        clauses.append("(t.name LIKE ? OR t.merchant_name LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%"])
    if pending is not None:
        clauses.append("t.pending = ?"); params.append(int(pending))
    if needs_review:
        clauses.extend(["t.date >= ?"])
        params.append((db.local_today() - timedelta(days=30)).isoformat())
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""

    with db.connect(settings.db_path) as conn:
        rows = conn.execute(
            f"""SELECT t.*, a.name AS account_name, a.mask, a.person_id, a.is_business, a.type AS acct_kind
                FROM transactions t JOIN accounts a ON a.account_id = t.account_id
                {where} ORDER BY t.date DESC, t.transaction_id""",
            params,
        ).fetchall()
        rules = {r["merchant_normalized"]: r["category"]
                 for r in conn.execute("SELECT * FROM category_overrides")}
        merchant_rules = book_rules.rules(conn)
        data, cfg = _finance_data()
        _date_range(start, end)
        all_txns = data._load_txns(conn)
        data.classify(all_txns, cfg)
        flow_map = {t["transaction_id"]: t for t in all_txns}
        flow_rules = {r[0]: r[1] for r in conn.execute("SELECT merchant_normalized, flow FROM flow_rules")}
        from finance_mcp import rules as transaction_rules
        conditional = transaction_rules.load_rules(conn)
        # Retain owner-flow annotations for excluded legs; single-person peer
        # transfers otherwise follow the same classification as agent reports.
        if person is not None and books == "personal":
            flow_map.update({t["transaction_id"]: t for t in
                             data.load_classified(conn, cfg, person_id=person, books=books)})

    out = []
    for r in rows:
        d = transaction_rules.apply(dict(r), conditional, rules, merchant_rules, flow_rules)
        if needs_review and d["effectively_reviewed"]:
            continue
        classified = flow_map.get(d["transaction_id"], {})
        d.update({k: classified.get(k) for k in ("flow", "flow_source", "flow_label")})
        # Events span both books: a business expense on a trip still counts.
        if event_id is None and not any_books and not book_rules.in_books(d, books):
            continue
        merchant_key = normalize_merchant(d.get("merchant_name") or d.get("name"))
        cat, provenance = d["category"], d["category_source"]
        d["effective_category"] = cat
        d["category_provenance"] = provenance
        d["category_label"] = PFC_PRIMARY.get(cat, cat.replace("_", " ").title())
        if d["pending"]:
            # Provisional singleton classification must never change settled
            # transfer associations or contribute to the Flow-compatible totals.
            provisional = {**d, "category": cat, "flow_rule": d["flow_rule"]}
            data.classify([provisional], cfg)
            d.update({k: provisional[k] for k in ("flow", "flow_source", "flow_label")})
        label = {
            "income": "Income", "card_payment_unlinked": "Card payment", "internal": "Transfer",
            "external_transfer_out": "Transfer", "other_inflow": "Unclassified inflow",
            "owner_draw": "Owner draw", "owner_contribution": "Owner contribution",
            "investment": "Investment",
        }.get(d["flow"], d["category_label"])
        if d["flow"] == "internal" and (
            d.get("pfc_detailed") == data.CARD_PAYMENT
            or data._incoming_card_payment({**d, "category": cat})
        ):
            label = "Card payment"
        d["display_label"] = label
        d["display_name"] = display_name(d.get("merchant_name") or d.get("name"))
        out.append(d)

    # Category filtering happens after resolution so overrides are honored.
    if category:
        out = [d for d in out if d["effective_category"] == category]
    if categories:
        out = [d for d in out if d["effective_category"] in categories.split(",")]
    if flows:
        out = [d for d in out if (not d["pending"] or pending is True) and d["flow"] in flows.split(",")]
    if income:
        out = [d for d in out if d["flow"] == "income"]
    if uncategorized:
        out = [d for d in out if d["effective_category"] == UNCATEGORIZED]
    # Whole filtered set, before pagination. Integer cents match money_flow;
    # refunds net spending, unlinked card payments count as spending, and
    # transfers/equity/investments/unclassified deposits never become income.
    cents = lambda value: int(round(value * 100))
    settled = [d for d in out if not d["pending"] and d["flow"] is not None]
    summary = {
        "count": len(out),
        "spent": sum(cents(d["amount"]) for d in settled
                     if d["flow"] in ("spending", "card_payment_unlinked")) / 100,
        "income": -sum(cents(d["amount"]) for d in settled if d["flow"] == "income") / 100,
        "pending_count": sum(bool(d["pending"]) for d in out),
    }
    day_cents = {}
    for d in out:
        day_cents.setdefault(d["date"], 0)
        if not d["pending"]:
            day_cents[d["date"]] -= cents(d["amount"])
    if cursor:
        try:
            cursor_date, cursor_id = json.loads(cursor)
            if not isinstance(cursor_date, str) or not isinstance(cursor_id, str):
                raise ValueError()
            date.fromisoformat(cursor_date)
        except (ValueError, TypeError):
            raise HTTPException(422, "invalid transaction cursor")
        out = [d for d in out if d["date"] < cursor_date
               or (d["date"] == cursor_date and d["transaction_id"] > cursor_id)]
    page = out[offset:offset + limit]
    has_more = len(out) > offset + limit
    next_cursor = json.dumps([page[-1]["date"], page[-1]["transaction_id"]]) if has_more and page else None
    return {"transactions": page, "summary": summary,
            "days": {day: amount / 100 for day, amount in day_cents.items()},
            "has_more": has_more, "next_cursor": next_cursor}


@app.patch("/transactions/{transaction_id}/flow")
async def patch_flow(transaction_id: str, patch: FlowPatch):
    if patch.flow is not None and patch.flow not in OVERRIDABLE_FLOWS:
        raise HTTPException(422, "unknown flow")
    with db.connect(get_settings().db_path) as conn:
        row = conn.execute("SELECT amount, merchant_name, name FROM transactions WHERE transaction_id=?", (transaction_id,)).fetchone()
        if not row:
            raise HTTPException(404, "unknown transaction")
        if patch.flow is not None and not compatible(patch.flow, row['amount']):
            raise HTTPException(422, "flow incompatible with transaction amount")
        writer = Writer(conn, 'user', 'web')
        writer.set('transaction', transaction_id, 'flow_override', patch.flow)
        key = normalize_merchant(row['merchant_name'] or row['name'])
        if patch.apply_to_merchant and patch.flow is not None and key:
            writer.set('merchant_flow_rule', key, 'flow', patch.flow)
        conn.commit()
    return {'transaction_id': transaction_id, 'flow': patch.flow}


@app.get("/flow-rules")
async def get_flow_rules():
    with db.connect(get_settings().db_path) as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM flow_rules ORDER BY merchant_normalized")]


@app.put("/flow-rules/{merchant_key}")
async def put_flow_rule(merchant_key: str, patch: FlowRulePut):
    if patch.flow not in OVERRIDABLE_FLOWS:
        raise HTTPException(422, "unknown flow")
    key = normalize_merchant(merchant_key)
    if not key: raise HTTPException(422, "empty merchant")
    with db.connect(get_settings().db_path) as conn:
        Writer(conn, 'user', 'web').set('merchant_flow_rule', key, 'flow', patch.flow)
        conn.commit()
    return {'merchant_normalized': key, 'flow': patch.flow}


@app.delete("/flow-rules/{merchant_key}")
async def delete_flow_rule(merchant_key: str):
    key = normalize_merchant(merchant_key)
    with db.connect(get_settings().db_path) as conn:
        Writer(conn, 'user', 'web').set('merchant_flow_rule', key, 'flow', None)
        conn.commit()
    return {'merchant_normalized': key}


@app.patch("/transactions/{transaction_id}/category")
async def patch_category(transaction_id: str, patch: CategoryPatch):
    settings = get_settings()
    if patch.category is not None and not is_valid_category(patch.category):
        raise HTTPException(422, f"unknown category {patch.category}")

    with db.connect(settings.db_path) as conn:
        row = conn.execute(
            "SELECT * FROM transactions WHERE transaction_id = ?", (transaction_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "unknown transaction")
        Writer(conn, 'user', 'web').set_txn_category(transaction_id, patch.category, patch.apply_to_merchant)
        conn.commit()
    return {"transaction_id": transaction_id, "category": patch.category,
            "applied_to_merchant": patch.apply_to_merchant}


@app.patch("/transactions/{transaction_id}/reviewed")
async def patch_reviewed(transaction_id: str, patch: ReviewedPatch):
    with db.connect(get_settings().db_path) as conn:
        try:
            Writer(conn, 'user', 'web').set_reviewed(transaction_id, patch.reviewed)
        except KeyError:
            raise HTTPException(404, "unknown transaction")
        conn.commit()
    return {"transaction_id": transaction_id, "reviewed": patch.reviewed}


@app.get("/categories")
async def categories(person: int | None = None, books: Books = "personal"):
    settings = get_settings()
    month = db.local_today().isoformat()[:7]
    spend = _month_spend(settings.db_path, month, _person(settings, person), books)
    return {
        "categories": [
            {"code": code, "label": label, "month_spend": round(spend.get(code, 0.0), 2)}
            for code, label in {**PFC_PRIMARY, UNCATEGORIZED: "Uncategorized"}.items()
        ]
    }


# ---------- budgets ----------

def _finance_data():
    module = chat.finance_tools()
    return module.data, module.CFG


def _date_range(start, end):
    try:
        for value in (start, end):
            if value is not None and date.fromisoformat(value).isoformat() != value:
                raise ValueError("dates must be YYYY-MM-DD")
        if start and end and start > end:
            raise ValueError("start must be on or before end")
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def _month_spend(db_path: str, month: str, person_id: int | None = None, books: Books = "personal") -> dict[str, float]:
    data, cfg = _finance_data()
    try:
        first, last = data._month_bounds(month)
    except (ValueError, TypeError):
        raise HTTPException(422, "month must be YYYY-MM")
    with db.connect(db_path) as conn:
        txns = data.load_classified(conn, cfg, first.isoformat(), last.isoformat(), person_id, books)
    spend: dict[str, float] = {}
    for t in txns:
        if t["flow"] in ("spending", "card_payment_unlinked"):
            spend[t["category"]] = spend.get(t["category"], 0.0) + t["amount"]
    return spend


def _budget_pace(spent: float, limit: float, today: date) -> tuple[float | None, str | None]:
    """A deliberately quiet estimate: the first three calendar days are noise."""
    if today.day <= 3 or not limit:
        return None, None
    days = calendar.monthrange(today.year, today.month)[1]
    projected = round(spent / today.day * days, 2)
    if projected <= limit or spent <= 0:
        return projected, None
    daily = spent / today.day
    exceed = min(days, max(today.day, int(limit / daily) + 1))
    return projected, today.replace(day=exceed).isoformat()


@app.get("/budgets")
async def budgets(month: str | None = None, person: int | None = None, books: Books = "personal"):
    """One person's budgets vs their spending, or (no person) every category's
    limits summed across people vs everyone's spending, with a per-person split."""
    settings = get_settings()
    month = month or db.local_today().isoformat()[:7]
    person = _person(settings, person)
    spend = _month_spend(settings.db_path, month, person, books)
    if books == "business":
        return {"month": month, "person": None, "budgets": [], "unbudgeted_spend": round(sum(spend.values()), 2),
                "spending_by_category": [{"category": c, "label": PFC_PRIMARY.get(c, c), "amount": round(v, 2)} for c, v in sorted(spend.items(), key=lambda x: -x[1])]}
    with db.connect(settings.db_path) as conn:
        if person is not None:
            rows = conn.execute(
                "SELECT category, monthly_limit FROM budgets WHERE person_id = ? ORDER BY category", (person,)
            ).fetchall()
            split: dict[str, list] = {}
        else:
            rows = conn.execute(
                "SELECT category, SUM(monthly_limit) AS monthly_limit FROM budgets GROUP BY category ORDER BY category"
            ).fetchall()
            split = {}
            for r in conn.execute("SELECT person_id, category, monthly_limit FROM budgets ORDER BY person_id"):
                split.setdefault(r["category"], []).append(
                    {"person_id": r["person_id"], "monthly_limit": r["monthly_limit"]})

    budgeted = []
    for r in rows:
        spent = round(spend.get(r["category"], 0.0), 2)
        is_current = month == db.local_today().isoformat()[:7]
        projected, projected_exceed_date = _budget_pace(spent, r["monthly_limit"], db.local_today()) if is_current else (None, None)
        budgeted.append({
            "category": r["category"],
            "label": PFC_PRIMARY.get(r["category"], r["category"]),
            "monthly_limit": r["monthly_limit"],
            "spent": spent,
            "remaining": round(r["monthly_limit"] - spent, 2),
            "pct": round(spent / r["monthly_limit"] * 100, 1) if r["monthly_limit"] else None,
            "by_person": split.get(r["category"]),
            "projected_spend": projected,
            "projected_exceed_date": projected_exceed_date,
        })
    budgeted_cats = {b["category"] for b in budgeted}
    unbudgeted = round(sum(v for c, v in spend.items() if c not in budgeted_cats), 2)
    return {"month": month, "person": person, "budgets": budgeted, "unbudgeted_spend": unbudgeted}


@app.get("/safe-to-spend")
async def safe_to_spend(person: int | None = None, books: Books = "personal"):
    """Cash after known bills and the unspent portion of this month's budgets."""
    settings = get_settings()
    person = _person(settings, person)
    today = db.local_today()
    month = today.isoformat()[:7]
    end_of_month = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    account_rows = db.get_accounts(
        settings.db_path, include_hidden=False,
        person_id=None if books == "business" else person,
    )
    scoped_accounts = [a for a in account_rows if bool(a["is_business"]) == (books == "business")]
    # Savings and money-market balances are part of net worth, but are not cash
    # someone can safely use for day-to-day spending.  These are the transactional
    # depository subtypes Plaid supplies; unknown subtypes stay out deliberately.
    spending_subtypes = {"checking", "paypal", "prepaid", "cash management"}
    spending_accounts = [
        a for a in scoped_accounts
        if a["type"] == "depository" and (a["subtype"] or "").strip().lower() in spending_subtypes
    ]
    account_ids = [a["account_id"] for a in spending_accounts]
    has_checking_account = any((a["subtype"] or "").strip().lower() == "checking" for a in scoped_accounts)
    data, cfg = _finance_data()
    with db.connect(settings.db_path) as conn:
        classified = data.load_classified(
            conn, cfg, (today - timedelta(days=120)).isoformat(), today.isoformat(), person, books,
        )
        deposits: dict[date, float] = {}
        for txn in classified:
            if txn["flow"] == "income":
                deposit_date = date.fromisoformat(txn["date"])
                deposits[deposit_date] = deposits.get(deposit_date, 0) - txn["amount"]
        typical_deposit = median(deposits.values()) if deposits else 0
        paydays = sorted(day for day, amount in deposits.items() if amount >= typical_deposit * .25)
        recent_paydays = paydays[-6:]
        gaps = [(later - earlier).days for earlier, later in zip(recent_paydays, recent_paydays[1:])]
        gaps = [gap for gap in gaps if 6 <= gap <= 33]
        payday = None
        if len(paydays) >= 3 and len(gaps) >= 2:
            typical_gap = round(median(gaps))
            if all(abs(gap - typical_gap) <= 3 for gap in gaps):
                most_common_gap, count = Counter(gaps).most_common(1)[0]
                gap = most_common_gap if count > 1 else typical_gap
                payday = paydays[-1] + timedelta(days=gap)
                while payday <= today:
                    payday += timedelta(days=gap)
        cutoff = payday or end_of_month
        cash = sum(
            (a["available_balance"] if a["available_balance"] is not None else a["current_balance"]) or 0
            for a in spending_accounts
        )
        if account_ids:
            placeholders = ",".join("?" for _ in account_ids)
            bills = [dict(r) for r in conn.execute(
                f"""SELECT merchant_name,next_due_date,COALESCE(last_amount,average_amount) amount
                    FROM recurring_streams
                    WHERE is_active=1 AND user_status!='ignored' AND next_due_date>? AND next_due_date<=?
                      AND COALESCE(last_amount,average_amount)>0 AND account_id IN ({placeholders})
                    ORDER BY next_due_date""",
                (today.isoformat(), cutoff.isoformat(), *account_ids),
            )]
        else:
            bills = []
    spend = _month_spend(settings.db_path, month, person, books)
    with db.connect(settings.db_path) as conn:
        if books == "business": budget_remaining = 0
        elif person is None:
            budget_remaining = sum(max(0, r["monthly_limit"] - spend.get(r["category"], 0)) for r in conn.execute("SELECT category,SUM(monthly_limit) monthly_limit FROM budgets GROUP BY category"))
        else:
            budget_remaining = sum(max(0, r["monthly_limit"] - spend.get(r["category"], 0)) for r in conn.execute("SELECT category,monthly_limit FROM budgets WHERE person_id=?", (person,)))
    bills_total = round(sum(r["amount"] for r in bills), 2)
    days = max(1, (cutoff - today).days)
    safe = round(cash - bills_total - budget_remaining, 2)
    return {"as_of": today.isoformat(), "payday": payday.isoformat() if payday else None, "through": cutoff.isoformat(), "fallback": payday is None, "cash": round(cash, 2), "spending_account_count": len(spending_accounts), "has_checking_account": has_checking_account, "upcoming_bills": bills, "bills_total": bills_total, "budget_remaining": round(budget_remaining, 2), "safe_to_spend": safe, "days": days, "per_day": round(safe / days, 2)}


@app.put("/budgets/{category}")
async def put_budget(category: str, body: BudgetPut, person: int = Query(...)):
    settings = get_settings()
    _person(settings, person)
    if not is_valid_category(category):
        raise HTTPException(422, f"unknown category {category}")
    now = db.utcnow()
    with db.connect(settings.db_path) as conn:
        conn.execute(
            """INSERT INTO budgets (person_id, category, monthly_limit, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(person_id, category) DO UPDATE SET
                 monthly_limit = excluded.monthly_limit, updated_at = excluded.updated_at""",
            (person, category, body.monthly_limit, now, now),
        )
        conn.commit()
    return {"category": category, "monthly_limit": body.monthly_limit, "person_id": person}


@app.delete("/budgets/{category}")
async def delete_budget(category: str, person: int = Query(...)):
    settings = get_settings()
    with db.connect(settings.db_path) as conn:
        cur = conn.execute("DELETE FROM budgets WHERE category = ? AND person_id = ?", (category, person))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "no budget for that category")
    return {"deleted": category}


# ---------- recurring ----------

@app.get("/recurring")
async def recurring_list(include_ignored: bool = False, person: int | None = None, books: Books = "personal"):
    settings = get_settings()
    q = """SELECT r.*, a.person_id, a.is_business FROM recurring_streams r
           LEFT JOIN accounts a ON a.account_id = r.account_id WHERE 1 = 1"""
    params: list = []
    if _person(settings, person) is not None and books == "personal":
        q += " AND a.person_id = ?"
        params.append(person)
    q += " ORDER BY r.next_due_date IS NULL, r.next_due_date"
    with db.connect(settings.db_path) as conn:
        rows = conn.execute(q, params).fetchall()
        merchant_rules = book_rules.rules(conn)
        data, cfg = _finance_data()
        txns = data._load_txns(conn)
        data.classify(txns, cfg)
        flows = {t["transaction_id"]: t["flow"] for t in txns}
        out = []
        for r in rows:
            d = dict(r)
            d.update(book_rules.stream_state(conn, d, merchant_rules, flows))
            if book_rules.in_books(d, books):
                out.append(d)
        out = data._drop_duplicate_streams(out)
        oldest_sync = conn.execute("SELECT MIN(last_sync_at) FROM sync_state").fetchone()[0]
        syncs = {r["account_id"]: r["last_sync_at"] for r in conn.execute(
            "SELECT a.account_id, s.last_sync_at FROM accounts a LEFT JOIN sync_state s USING(item_id)")}
        if not include_ignored:
            out = [d for d in out if d["user_status"] != "ignored"]
        for d in out:
            d.update(recurring.price_state(conn, d))
            d["display_name"] = recurring.stream_display_name(conn, d)
            d["monthly_equivalent"] = recurring.monthly_equivalent(d)
            d["status"] = data._stream_status(d, syncs.get(d["account_id"]) or oldest_sync)
            d["charged_after_cancel"] = False
            if d.get("user_status") == "cancelled" and d.get("cancelled_at"):
                charges = conn.execute("SELECT merchant_name, name FROM transactions WHERE account_id=? AND pending=0 AND amount>0 AND date>?",
                                       (d["account_id"], d["cancelled_at"])).fetchall()
                key = normalize_merchant(d["merchant_name"])
                d["charged_after_cancel"] = any(key == normalize_merchant(c["merchant_name"] or c["name"]) for c in charges)
    active = [d for d in out if d["is_active"] and d["user_status"] != "ignored"
              and d["status"] != "possibly_cancelled"
              and not (d.get("flow") or "").startswith("owner_")]
    return {"streams": out, "summary": {
        "monthly_equivalent": round(sum(d["monthly_equivalent"] or 0 for d in active), 2),
        "active_count": len(active),
        "unestimated_count": sum(d["monthly_equivalent"] is None for d in active),
    }}


@app.post("/recurring/{stream_id}/confirm")
async def confirm_stream(stream_id: str):
    return _set_stream_status(stream_id, "confirmed")


@app.post("/recurring/{stream_id}/ignore")
async def ignore_stream(stream_id: str):
    return _set_stream_status(stream_id, "ignored")


@app.patch("/recurring/{stream_id}/cancel")
async def cancel_stream(stream_id: str, body: RecurringCancelPatch):
    cancel_date = body.cancel_date or db.local_today().isoformat()
    try:
        date.fromisoformat(cancel_date)
    except ValueError:
        raise HTTPException(422, "invalid cancel_date")
    with db.connect(get_settings().db_path) as conn:
        cur = conn.execute("UPDATE recurring_streams SET user_status='cancelled', cancelled_at=?, updated_at=? WHERE stream_id=?",
                           (cancel_date, db.utcnow(), stream_id))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "unknown stream")
    return {"stream_id": stream_id, "user_status": "cancelled", "cancelled_at": cancel_date}


def _set_stream_status(stream_id: str, status: str):
    settings = get_settings()
    with db.connect(settings.db_path) as conn:
        cur = conn.execute(
            "UPDATE recurring_streams SET user_status = ?, cancelled_at = NULL, updated_at = ? WHERE stream_id = ?",
            (status, db.utcnow(), stream_id),
        )
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "unknown stream")
    return {"stream_id": stream_id, "user_status": status}


# ---------- net worth / items ----------

@app.get("/networth")
async def get_networth(days: int = Query(365, ge=1, le=3650), person: int | None = None, books: Books = "personal"):
    settings = get_settings()
    person_id = _person(settings, person)
    return {"series": networth.series(settings.db_path, days, person_id, books),
            **networth.coverage(settings.db_path, days, person_id, books),
            **networth.comparison(settings.db_path, days, person_id, books)}


@app.get("/items")
async def items():
    settings = get_settings()
    out = []
    with db.connect(settings.db_path) as conn:
        for i in db.get_items(settings.db_path):
            sync_row = conn.execute(
                "SELECT * FROM sync_state WHERE item_id = ?", (i["item_id"],)
            ).fetchone()
            count = conn.execute(
                "SELECT COUNT(*) c FROM accounts WHERE item_id = ?", (i["item_id"],)
            ).fetchone()["c"]
            out.append({
                "item_id": i["item_id"],
                "institution_id": i["institution_id"],
                "institution_name": i["institution_name"],
                "person_id": i["person_id"],
                "environment": i["environment"],
                "status": i["status"],
                "error_code": i["error_code"],
                "accounts": count,
                "last_sync_at": sync_row["last_sync_at"] if sync_row else None,
                "last_sync_status": sync_row["last_sync_status"] if sync_row else None,
            })
    return {"items": out}


@app.patch("/items/{item_id}/owner")
async def set_item_owner(item_id: str, body: OwnerPatch):
    """Reassign an institution and all of its accounts."""
    settings = get_settings()
    _person(settings, body.person_id)
    with db.connect(settings.db_path) as conn:
        cur = conn.execute("UPDATE items SET person_id = ?, updated_at = ? WHERE item_id = ?",
                           (body.person_id, db.utcnow(), item_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "unknown item")
        conn.execute("UPDATE accounts SET person_id = ? WHERE item_id = ?", (body.person_id, item_id))
        conn.commit()
    return {"item_id": item_id, "person_id": body.person_id}


# ---------- people ----------

@app.get("/people")
async def people():
    settings = get_settings()
    return {"people": [dict(p) for p in db.get_people(settings.db_path)]}


@app.put("/people/{person_id}")
async def put_person(person_id: int, body: PersonPut):
    settings = get_settings()
    _person(settings, person_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "name can't be blank")
    with db.connect(settings.db_path) as conn:
        try:
            conn.execute("UPDATE people SET name = ?, color = ? WHERE id = ?", (name, body.color, person_id))
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(409, f"someone is already called {name}")
    return {"id": person_id, "name": name, "color": body.color}


@app.delete("/items/{item_id}")
async def delete_item(item_id: str, plaid: bool = False):
    settings = get_settings()
    item = db.get_item(settings.db_path, item_id)
    if not item:
        raise HTTPException(404, "unknown item")
    plaid_removed = False
    if plaid:
        # Opt-in only: removing the Item at Plaid does NOT free a Trial slot,
        # and forfeits the connection permanently.
        async with _plaid(settings) as pc:
            try:
                await pc.remove_item(item["access_token"])
                plaid_removed = True
            except PlaidError as e:
                raise HTTPException(502, str(e))
    db.delete_item_local(settings.db_path, item_id)
    return {"item_id": item_id, "deleted_locally": True, "removed_at_plaid": plaid_removed}


# ---------- chat with the finance agent ----------

@app.post("/chat")
async def chat_send(req: ChatRequest):
    settings = get_settings()
    for pid in (req.asker_id, req.view_person_id):
        _person(settings, pid)
    if req.conversation_id is not None and not chat.conversation_exists(settings.db_path, req.conversation_id):
        raise HTTPException(404, "unknown conversation")
    stream = chat.chat_stream(settings.db_path, message=req.message, conversation_id=req.conversation_id,
                              asker_id=req.asker_id, view_person_id=req.view_person_id, books=req.books)
    return StreamingResponse(stream, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/chat/conversations")
async def chat_conversations():
    settings = get_settings()
    with db.connect(settings.db_path) as conn:
        rows = conn.execute(
            "SELECT id, person_id, title, created_at, updated_at FROM chat_conversations ORDER BY updated_at DESC LIMIT 100"
        ).fetchall()
    return {"conversations": [dict(r) for r in rows]}


@app.get("/chat/conversations/{conv_id}")
async def chat_conversation(conv_id: int):
    """Messages for display: user turns and assistant text, with the tools each answer used."""
    settings = get_settings()
    with db.connect(settings.db_path) as conn:
        conv = conn.execute("SELECT id, person_id, title FROM chat_conversations WHERE id = ?", (conv_id,)).fetchone()
        if not conv:
            raise HTTPException(404, "unknown conversation")
        rows = conn.execute(
            "SELECT role, content, tool_calls, created_at FROM chat_messages WHERE conversation_id = ? ORDER BY id",
            (conv_id,)).fetchall()
    out, pending_tools, pending_call_ids = [], [], []
    for r in rows:
        if r["role"] == "assistant" and r["tool_calls"]:
            pending_tools += [c["function"]["name"].removeprefix(chat.TOOL_PREFIX) for c in json.loads(r["tool_calls"])]
            pending_call_ids += [c["id"] for c in json.loads(r["tool_calls"])]
        if r["role"] == "user" or (r["role"] == "assistant" and (r["content"] or "").strip()):
            out.append({"role": r["role"], "content": r["content"], "created_at": r["created_at"],
                        "tools": pending_tools if r["role"] == "assistant" else [],
                        "tool_call_ids": pending_call_ids if r["role"] == "assistant" else []})
            if r["role"] == "assistant":
                pending_tools = []
                pending_call_ids = []
    with db.connect(settings.db_path) as conn:
        cards = proposals.listing(conn, conv_id)
    return {**dict(conv), "messages": out, "proposals": cards}


@app.get("/chat/conversations/{conv_id}/proposals")
async def list_proposals(conv_id: int):
    with db.connect(get_settings().db_path) as conn:
        if not conn.execute("SELECT 1 FROM chat_conversations WHERE id=?", (conv_id,)).fetchone():
            raise HTTPException(404, "unknown conversation")
        return {"proposals": proposals.listing(conn, conv_id)}


@app.post("/proposals/{proposal_id}/apply")
async def apply_proposal(proposal_id: int):
    with db.connect(get_settings().db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM chat_proposals WHERE id=?", (proposal_id,)).fetchone()
        if not row:
            raise HTTPException(404, "unknown proposal")
        if row['status'] != 'pending':
            raise HTTPException(409, "proposal is not pending")
        result = proposals.apply(conn, row)
        conn.commit()
        if result['status'] == 'stale':
            return JSONResponse(status_code=409, content=result)
        return result


@app.post("/proposals/{proposal_id}/dismiss")
async def dismiss_proposal(proposal_id: int):
    with db.connect(get_settings().db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status FROM chat_proposals WHERE id=?", (proposal_id,)).fetchone()
        if not row:
            raise HTTPException(404, "unknown proposal")
        if row['status'] != 'pending':
            raise HTTPException(409, "proposal is not pending")
        conn.execute("UPDATE chat_proposals SET status='dismissed', updated_at=? WHERE id=?", (db.utcnow(), proposal_id))
        conn.commit()
    return {"id": proposal_id, "status": "dismissed"}


@app.post("/chat/conversations/{conv_id}/proposals/apply-all")
async def apply_all_proposals(conv_id: int):
    results = []
    with db.connect(get_settings().db_path) as conn:
        if not conn.execute("SELECT 1 FROM chat_conversations WHERE id=?", (conv_id,)).fetchone():
            raise HTTPException(404, "unknown conversation")
        ids = [r[0] for r in conn.execute("SELECT id FROM chat_proposals WHERE conversation_id=? AND status='pending' ORDER BY created_at, id", (conv_id,))]
        for proposal_id in ids:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM chat_proposals WHERE id=?", (proposal_id,)).fetchone()
            if row and row['status'] == 'pending':
                results.append(proposals.apply(conn, row))
            conn.commit()
    return {"results": results}


@app.delete("/chat/conversations/{conv_id}")
async def chat_delete(conv_id: int):
    settings = get_settings()
    with db.connect(settings.db_path) as conn:
        cur = conn.execute("DELETE FROM chat_conversations WHERE id = ?", (conv_id,))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(404, "unknown conversation")
    return {"deleted": conv_id}


# ---------- shared business books ----------

@app.get("/settings")
async def app_settings():
    with db.connect(get_settings().db_path) as conn:
        return dict(conn.execute("SELECT key, value FROM app_settings"))


@app.put("/settings/business")
async def set_business_label(body: BusinessLabelPut):
    label = body.business_label.strip()
    if not label:
        raise HTTPException(422, "business label cannot be blank")
    with db.connect(get_settings().db_path) as conn:
        conn.execute("UPDATE app_settings SET value = ? WHERE key = 'business_label'", (label,))
        conn.commit()
    return {"business_label": label}


@app.patch("/accounts/{account_id}/business")
async def set_account_business(account_id: str, body: BusinessPatch):
    if body.is_business is None:
        raise HTTPException(422, "account is_business must be true or false")
    with db.connect(get_settings().db_path) as conn:
        try:
            Writer(conn, 'user', 'web').set_account_business(account_id, body.is_business)
        except KeyError:
            raise HTTPException(404, "unknown account")
        conn.commit()
    return {"account_id": account_id, "is_business": body.is_business}


@app.patch("/transactions/{transaction_id}/business")
async def set_transaction_business(transaction_id: str, body: BusinessPatch):
    with db.connect(get_settings().db_path) as conn:
        row = conn.execute("SELECT name, merchant_name FROM transactions WHERE transaction_id = ?", (transaction_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "unknown transaction")
        key = normalize_merchant(row["merchant_name"] or row["name"])
        if body.apply_to_merchant and not key:
            raise HTTPException(422, "transaction has no merchant key")
        # Merchant mode edits the rule and clears this transaction's override,
        # so future rule changes also affect this row. Other explicit overrides win.
        override = None if body.apply_to_merchant else body.is_business
        writer = Writer(conn, 'user', 'web')
        writer.set_txn_business(transaction_id, override)
        if body.apply_to_merchant:
            writer.set_merchant_business_rule(key, body.is_business)
        conn.commit()
    return {"transaction_id": transaction_id, "is_business": body.is_business, "applied_to_merchant": body.apply_to_merchant}


@app.get("/flow")
async def money_flow(start: str, end: str, person: int | None = None, books: Books = "personal"):
    _date_range(start, end)
    settings = get_settings()
    person = _person(settings, person)
    data, cfg = _finance_data()
    with db.connect(settings.db_path) as conn:
        return data.money_flow(conn, cfg, start, end, person, books)


@app.get("/business/profit-and-loss")
async def business_profit_and_loss(start: str, end: str):
    _date_range(start, end)
    data, cfg = _finance_data()
    with db.connect(get_settings().db_path) as conn:
        return data.profit_and_loss(conn, cfg, start, end)


@app.get("/business/tax-report.csv")
async def business_tax_csv(start: str, end: str):
    _date_range(start, end)
    data, cfg = _finance_data()
    with db.connect(get_settings().db_path) as conn:
        txns = data.load_classified(conn, cfg, start, end, books="business")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["date", "merchant", "amount", "category", "account", "owner/whose card"])
    def cell(value):
        # Spreadsheet formula escaping for external bank descriptions.
        text = str(value or "")
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
    for t in txns:
        if t["flow"] in ("spending", "card_payment_unlinked"):
            writer.writerow([t["date"], cell(t["merchant"]), f"{t['amount']:.2f}", cell(cfg.label(t["category"])),
                             cell(f"{t['acct_name']} (…{t['mask']})" if t["mask"] else t["acct_name"]), cell(t["owner"])])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="business-expenses-{start}-{end}.csv"'})

# Household planning and notification routes share the read-only agent math.
from .elevate import router as elevate_router
app.include_router(elevate_router)

from .dashboard import router as dashboard_router
app.include_router(dashboard_router)

from .events import router as events_router
app.include_router(events_router)


def _change_summary(conn, row, old, new):
    def label(value):
        if value is None:
            return '(none)'
        if row['field'] in ('flow', 'flow_override'):
            return FLOW_LABELS.get(value, value)
        if row['field'] in ('category', 'category_override'):
            return PFC_PRIMARY.get(value, 'Uncategorized' if value == UNCATEGORIZED else value)
        return str(value)
    if row['entity_type'] == 'household_fact':
        if new is None:
            return f"Removed fact: {old['text']}"
        person = conn.execute('SELECT name FROM people WHERE id=?', (new['person_id'],)).fetchone() if new['person_id'] is not None else None
        return f"Fact for {person[0] if person else 'Shared'}: {new['text']}"
    if row['field'] == 'reviewed_at':
        return 'Marked reviewed' if new else 'Marked unreviewed'
    change = f'{label(old)} → {label(new)}'
    if row['field'] in ('flow', 'flow_override'):
        change = f'counts as {label(old) if old is not None else "Automatic"} → {label(new) if new is not None else "Automatic"}'
    if row['entity_type'].startswith('merchant_'):
        return f"Rule for '{row['entity_id']}': {change}"
    if row['entity_type'] == 'account':
        account = conn.execute('SELECT name FROM accounts WHERE account_id=?', (row['entity_id'],)).fetchone()
        return f"{account[0] if account else row['entity_id']}: {change}"
    txn = conn.execute('SELECT merchant_name,name,date,amount FROM transactions WHERE transaction_id=?', (row['entity_id'],)).fetchone()
    if not txn:
        return f"{row['entity_id']}: {change}"
    day = date.fromisoformat(txn['date'])
    return f"{display_name(txn['merchant_name'] or txn['name'])} · {day.strftime('%b')} {day.day} · ${abs(txn['amount']):.2f}: {change}"


@app.get('/changes')
async def changes(limit: int = Query(20, ge=1, le=100), before: str | None = None):
    with db.connect(get_settings().db_path) as conn:
        batches = conn.execute('SELECT batch_id, MAX(created_at) AS created_at, MAX(id) AS last_id FROM change_log WHERE (? IS NULL OR created_at < ?) GROUP BY batch_id ORDER BY created_at DESC, last_id DESC LIMIT ?', (before, before, limit + 1)).fetchall()
        result = []
        for batch in batches[:limit]:
            rows = conn.execute('SELECT * FROM change_log WHERE batch_id=? ORDER BY id', (batch['batch_id'],)).fetchall()
            first = rows[0]
            undo = conn.execute('SELECT batch_id FROM change_log WHERE undo_batch_id=? LIMIT 1', (batch['batch_id'],)).fetchone()
            items = []
            for row in rows:
                old, new = decode(row['old_value']), decode(row['new_value'])
                items.append(dict(entity_type=row['entity_type'], entity_id=row['entity_id'], field=row['field'], old=old, new=new, summary=_change_summary(conn, row, old, new)))
            result.append(dict(batch_id=batch['batch_id'], created_at=first['created_at'], actor=first['actor'], source=first['source'], undone=bool(first['undone_at']), undo_of=undo[0] if undo else None, items=items))
        return {'batches': result, 'next_cursor': batches[limit-1]['created_at'] if len(batches) > limit else None}


@app.post('/changes/{batch_id}/undo')
async def undo_change(batch_id: str):
    with db.connect(get_settings().db_path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        rows = conn.execute('SELECT * FROM change_log WHERE batch_id=? ORDER BY id DESC', (batch_id,)).fetchall()
        if not rows:
            raise HTTPException(404, 'unknown batch')
        if any(row['undone_at'] for row in rows):
            raise HTTPException(409, 'batch already undone')
        writer = Writer(conn, 'user', 'undo')
        conflicts = []
        simulated = {}
        for row in rows:
            key = (row['entity_type'], row['entity_id'], row['field'])
            try:
                current = simulated[key] if key in simulated else writer.current(*key)
            except KeyError:
                conflicts.append(dict(entity_type=key[0], entity_id=key[1], field=key[2], current=None, expected=decode(row['new_value'])))
                continue
            if current != decode(row['new_value']):
                conflicts.append(dict(entity_type=key[0], entity_id=key[1], field=key[2], current=current, expected=decode(row['new_value'])))
            simulated[key] = decode(row['old_value'])
            if key[0] == 'household_fact' and simulated[key] is not None:
                simulated[key] = {k: simulated[key][k] for k in ('person_id', 'text')}
        if conflicts:
            raise HTTPException(409, {'message': 'Changes conflict with current values', 'conflicts': conflicts})
        for row in rows:
            writer.set(row['entity_type'], row['entity_id'], row['field'], decode(row['old_value']))
        conn.execute('UPDATE change_log SET undone_at=?, undo_batch_id=? WHERE batch_id=?', (db.utcnow(), writer.batch_id, batch_id))
        conn.commit()
        return {'batch_id': writer.batch_id, 'undo_of': batch_id}

from pydantic import BaseModel, field_validator
from uuid import uuid4

class FactInput(BaseModel):
    person_id: int | None = None
    text: str

    @field_validator('text')
    @classmethod
    def valid_text(cls, value):
        value = value.strip()
        if not value or len(value) > 500:
            raise ValueError('Fact must contain 1 to 500 characters')
        return value

@app.get('/facts')
async def get_facts():
    with db.connect(get_settings().db_path) as conn:
        groups = [{'person_id': p['id'], 'name': p['name'], 'facts': []} for p in conn.execute('SELECT id, name FROM people ORDER BY id')]
        groups.append({'person_id': None, 'name': 'Shared', 'facts': []})
        for row in conn.execute('SELECT fact_id, person_id, text, created_at, updated_at FROM household_facts ORDER BY created_at, fact_id'):
            next(g for g in groups if g['person_id'] == row['person_id'])['facts'].append(dict(row))
        cfg = chat.finance_tools().CFG
        legacy = cfg.notes_path.read_text().strip() if cfg.notes_path and cfg.notes_path.exists() else ''
        return {'groups': groups, 'legacy_notes': legacy}

async def _write_fact(fact_id, value, existing):
    with db.connect(get_settings().db_path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        writer = Writer(conn, 'user', 'web')
        if existing and writer.current('household_fact', fact_id, 'fact') is None:
            raise HTTPException(404, 'Unknown fact')
        if value and value.person_id is not None and not conn.execute('SELECT 1 FROM people WHERE id=?', (value.person_id,)).fetchone():
            raise HTTPException(422, 'Unknown person')
        writer.set('household_fact', fact_id, 'fact', value.model_dump() if value else None)
        conn.commit()
        return {'fact_id': fact_id, 'batch_id': writer.batch_id}

@app.post('/facts')
async def create_fact(value: FactInput):
    return await _write_fact(uuid4().hex, value, False)

@app.put('/facts/{fact_id}')
async def update_fact(fact_id: str, value: FactInput):
    return await _write_fact(fact_id, value, True)

@app.delete('/facts/{fact_id}')
async def delete_fact(fact_id: str):
    return await _write_fact(fact_id, None, True)

@app.get('/data-health')
async def get_data_health(month: str | None = None, person: int | None = None, books: Books = 'personal'):
    data, cfg = _finance_data()
    from finance_mcp import health
    settings = get_settings()
    person = _person(settings, person) if books == 'personal' else None
    try:
        with db.connect(settings.db_path) as conn:
            return health.data_health(conn, cfg, month or db.local_today().strftime('%Y-%m'), person, books)
    except (ValueError, TypeError):
        raise HTTPException(422, 'month must be YYYY-MM')

@app.get('/cleanup-queue')
async def get_cleanup_queue(month: str | None = None, person: int | None = None, books: Books = 'personal', limit: int = Query(50, ge=0, le=200)):
    data, cfg = _finance_data()
    from finance_mcp import health
    settings = get_settings()
    person = _person(settings, person) if books == 'personal' else None
    try:
        with db.connect(settings.db_path) as conn:
            return {'items': health.cleanup_queue(conn, cfg, month or db.local_today().strftime('%Y-%m'), person, books, limit)}
    except (ValueError, TypeError):
        raise HTTPException(422, 'month must be YYYY-MM')

@app.get('/rule-suggestions')
async def get_rule_suggestions(person: int | None = None, books: Books = 'personal'):
    data, cfg = _finance_data()
    from finance_mcp import health
    settings = get_settings()
    person = _person(settings, person) if books == 'personal' else None
    with db.connect(settings.db_path) as conn:
        return health.rule_suggestions(conn, cfg, person, books)

@app.post('/transactions/reviewed-batch')
async def reviewed_batch(body: ReviewedBatch):
    with db.connect(get_settings().db_path) as conn:
        ids = list(dict.fromkeys(body.transaction_ids))
        found = {r[0] for r in conn.execute('SELECT transaction_id FROM transactions WHERE transaction_id IN (%s)' % ','.join('?' for _ in ids), ids)} if ids else set()
        missing = [i for i in ids if i not in found]
        if missing:
            raise HTTPException(404, detail={'unknown_ids': missing})
        writer = Writer(conn, 'user', 'web')
        for txn in ids: writer.set_reviewed(txn, body.reviewed)
        conn.commit()
        return {'transaction_ids': ids, 'reviewed': body.reviewed, 'batch_id': writer.batch_id}

class RuleInput(BaseModel):
    name: str | None = None
    merchant_normalized: str
    amount_min: float | None = None
    amount_max: float | None = None
    direction: str | None = None
    account_id: str | None = None
    category: str | None = None
    is_business: bool | None = None
    flow: str | None = None
    review: str | None = None
    priority: int = 0
    id: int | None = None


def validate_rule(conn, draft):
    import math
    v = draft.model_dump(exclude={'id'})
    v['merchant_normalized'] = normalize_merchant(v['merchant_normalized'])
    if not v['merchant_normalized']:
        raise HTTPException(422, 'merchant_normalized is required')
    if v['category'] is not None and not is_valid_category(v['category']):
        raise HTTPException(422, 'Invalid category')
    if v['direction'] not in (None, 'out', 'in'):
        raise HTTPException(422, 'Invalid direction')
    if v['flow'] is not None and (v['flow'] not in OVERRIDABLE_FLOWS or (v['direction'] and not compatible(v['flow'], 1 if v['direction'] == 'out' else -1))):
        raise HTTPException(422, 'Invalid or incompatible flow')
    for field in ('amount_min', 'amount_max'):
        if v[field] is not None and (not math.isfinite(v[field]) or v[field] < 0):
            raise HTTPException(422, f'{field} must be nonnegative')
    if v['amount_min'] is not None and v['amount_max'] is not None and v['amount_min'] > v['amount_max']:
        raise HTTPException(422, 'amount_min must not exceed amount_max')
    if v['review'] not in (None, 'mark_reviewed', 'needs_review'):
        raise HTTPException(422, 'Invalid review action')
    if all(v[k] is None for k in ('category', 'is_business', 'flow', 'review')):
        raise HTTPException(422, 'At least one action is required')
    if v['account_id'] is not None and not conn.execute('SELECT 1 FROM accounts WHERE account_id=?', (v['account_id'],)).fetchone():
        raise HTTPException(422, 'Unknown account_id')
    if v['is_business'] is not None:
        v['is_business'] = int(v['is_business'])
    return v


def _rule_rows(conn, conditional=None, include_pending=False):
    data, cfg = _finance_data()
    rows = data._load_txns(conn, conditional_rules=conditional, include_hidden=True, include_pending=include_pending)
    data.classify(rows, cfg)
    return rows


@app.get('/rules')
async def list_rules():
    from finance_mcp import rules as rulelib
    with db.connect(get_settings().db_path) as conn:
        rules = rulelib.load_rules(conn)
        rows = [dict(r) for r in conn.execute('SELECT * FROM transactions WHERE pending=0')]
        for rule in rules:
            matched = [r for r in rows if rulelib.matches(rule, r)]
            rule.update(match_count=len(matched), last_matched_date=max((r['date'] for r in matched), default=None))
        return {'rules': rules}


@app.post('/rules/preview')
async def preview_rule(draft: RuleInput):
    from finance_mcp import rules as rulelib
    with db.connect(get_settings().db_path) as conn:
        value = validate_rule(conn, draft)
        rules = rulelib.load_rules(conn)
        previous = next((r for r in rules if r['id'] == draft.id), None) if draft.id is not None else None
        if draft.id is not None and previous is None:
            raise HTTPException(404, 'unknown rule')
        now = db.utcnow()
        value.update(id=draft.id if draft.id is not None else max((r['id'] for r in rules), default=0) + 1, created_at=previous['created_at'] if previous else now, updated_at=now)
        before = _rule_rows(conn, rules)
        after = _rule_rows(conn, [r for r in rules if r['id'] != value['id']] + [value])
        pairs = [(a, b) for a, b in zip(before, after) if rulelib.matches(value, a)]
        keys = {'category': 'category', 'business': 'effective_business', 'flow': 'flow', 'review': 'effectively_reviewed'}
        changes = {k: sum(a.get(f) != b.get(f) for a, b in pairs) for k, f in keys.items()}
        overridden = sum(any(value[action] is not None and a.get(override) is not None for action, override in [('category','category_override'), ('is_business','business_override'), ('flow','flow_override')]) or (value['review'] is not None and a.get('reviewed_at') is not None and (value['review'] == 'mark_reviewed' or a['reviewed_at'] >= value['updated_at'])) for a, _ in pairs)
        def values(row):
            return {k: row.get(k) for k in ('category', 'effective_business', 'flow', 'effectively_reviewed')}
        sample = [dict(transaction_id=a['transaction_id'], date=a['date'], merchant=a['merchant'], amount=a['amount'], before=values(a), after=values(b)) for a, b in sorted(pairs, key=lambda p: (p[0]['date'], p[0]['transaction_id']), reverse=True)[:10]]
        return dict(match_count=len(pairs), total_abs=round(sum(abs(a['amount']) for a, _ in pairs), 2), changes=changes, overridden_count=overridden, sample=sample)


@app.post('/rules')
async def create_rule(draft: RuleInput):
    with db.connect(get_settings().db_path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        value = validate_rule(conn, draft)
        now = db.utcnow()
        value.update(id=conn.execute('SELECT COALESCE(MAX(id), 0)+1 FROM transaction_rules').fetchone()[0], created_at=now, updated_at=now)
        writer = Writer(conn, 'user', 'web'); writer.set('transaction_rule', value['id'], 'rule', value)
        conn.commit()
        return {**value, 'batch_id': writer.batch_id}


@app.put('/rules/{rule_id}')
async def update_rule(rule_id: int, draft: RuleInput):
    with db.connect(get_settings().db_path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        writer = Writer(conn, 'user', 'web'); old = writer.current('transaction_rule', rule_id, 'rule')
        if old is None: raise HTTPException(404, 'unknown rule')
        value = validate_rule(conn, draft)
        value.update(id=rule_id, created_at=old['created_at'], updated_at=db.utcnow())
        writer.set('transaction_rule', rule_id, 'rule', value); conn.commit()
        return {**value, 'batch_id': writer.batch_id}


@app.delete('/rules/{rule_id}')
async def delete_rule(rule_id: int):
    with db.connect(get_settings().db_path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        writer = Writer(conn, 'user', 'web')
        if writer.current('transaction_rule', rule_id, 'rule') is None: raise HTTPException(404, 'unknown rule')
        writer.set('transaction_rule', rule_id, 'rule', None); conn.commit()
        return {'batch_id': writer.batch_id}


@app.post('/transactions/{transaction_id}/rule-draft')
async def transaction_rule_draft(transaction_id: str):
    with db.connect(get_settings().db_path) as conn:
        rows = _rule_rows(conn, include_pending=True)
        row = next ( (r for r in rows if r['transaction_id'] == transaction_id), None)
        if row is None: raise HTTPException(404, 'unknown transaction')
        amount = round(abs(row['amount']), 2)
        return dict(name=f"{row['merchant']} ${amount:.2f}", merchant_normalized=normalize_merchant(row['merchant']), direction='out' if row['amount'] >= 0 else 'in', account_id=row['account_id'], amount_min=amount, amount_max=amount, category=row['category'], flow=row['flow'], is_business=row['effective_business'])
