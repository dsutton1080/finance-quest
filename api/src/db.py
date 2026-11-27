from __future__ import annotations

import sqlite3
import os
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    access_token TEXT NOT NULL,
    institution_id TEXT,
    institution_name TEXT,
    environment TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ok',
    error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES items(item_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    official_name TEXT,
    mask TEXT,
    type TEXT NOT NULL,
    subtype TEXT,
    currency TEXT DEFAULT 'USD',
    current_balance REAL,
    available_balance REAL,
    credit_limit REAL,
    balance_updated_at TEXT,
    hidden INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    amount REAL NOT NULL,
    iso_currency TEXT DEFAULT 'USD',
    date TEXT NOT NULL,
    datetime TEXT,
    authorized_date TEXT,
    name TEXT NOT NULL,
    merchant_name TEXT,
    pending INTEGER NOT NULL DEFAULT 0,
    pending_transaction_id TEXT,
    payment_channel TEXT,
    pfc_primary TEXT,
    pfc_detailed TEXT,
    category_override TEXT,
    recurring_stream_id TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_txn_date ON transactions(date);
CREATE INDEX IF NOT EXISTS idx_txn_account ON transactions(account_id);
CREATE INDEX IF NOT EXISTS idx_txn_merchant ON transactions(merchant_name);

CREATE TABLE IF NOT EXISTS balance_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    snapshot_date TEXT NOT NULL,
    current_balance REAL,
    available_balance REAL,
    credit_limit REAL,
    currency TEXT DEFAULT 'USD',
    taken_at TEXT NOT NULL,
    UNIQUE(account_id, snapshot_date)
);

CREATE TABLE IF NOT EXISTS recurring_streams (
    stream_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    account_id TEXT REFERENCES accounts(account_id) ON DELETE CASCADE,
    merchant_name TEXT NOT NULL,
    description TEXT,
    pfc_primary TEXT,
    pfc_detailed TEXT,
    frequency TEXT NOT NULL,
    average_amount REAL,
    last_amount REAL,
    previous_amount REAL,
    first_date TEXT,
    last_date TEXT,
    next_due_date TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    price_increased INTEGER NOT NULL DEFAULT 0,
    price_increase_pct REAL,
    user_status TEXT NOT NULL DEFAULT 'detected',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS category_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_normalized TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS budgets (
    category TEXT PRIMARY KEY,
    monthly_limit REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_state (
    item_id TEXT PRIMARY KEY REFERENCES items(item_id) ON DELETE CASCADE,
    cursor TEXT,
    last_sync_at TEXT,
    last_sync_status TEXT,
    last_added INTEGER,
    last_modified INTEGER,
    last_removed INTEGER
);
"""


def local_today(now: datetime | None = None) -> date:
    """Household calendar day, independent of the host/container UTC timezone."""
    return (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(os.environ.get('FINANCE_TIMEZONE', 'America/Chicago'))).date()


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# Household profiles (v1). Existing data belongs to person 1. Owner lives on
# the item (default for new accounts) and on each account (reassignable, e.g.
# a joint account). Budgets become per-person.
MIGRATIONS: dict[int, str] = {
    1: """
CREATE TABLE people (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    color TEXT NOT NULL,
    created_at TEXT NOT NULL
);
INSERT INTO people (id, name, color, created_at) VALUES
    (1, 'User 1', '#d97d22', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    (2, 'User 2', '#7c6cf0', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));
ALTER TABLE items ADD COLUMN person_id INTEGER NOT NULL DEFAULT 1;
ALTER TABLE accounts ADD COLUMN person_id INTEGER NOT NULL DEFAULT 1;
CREATE INDEX idx_accounts_person ON accounts(person_id);

CREATE TABLE budgets_v1 (
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    monthly_limit REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (person_id, category)
);
INSERT INTO budgets_v1 (person_id, category, monthly_limit, created_at, updated_at)
    SELECT 1, category, monthly_limit, created_at, updated_at FROM budgets;
DROP TABLE budgets;
ALTER TABLE budgets_v1 RENAME TO budgets;
""",
    # Web chat with the finance agent. person_id = who was asking (nullable).
    2: """
CREATE TABLE chat_conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT,
    tool_calls TEXT,
    tool_call_id TEXT,
    name TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_chat_messages_conv ON chat_messages(conversation_id, id);
""",
    3: """
ALTER TABLE accounts ADD COLUMN is_business INTEGER NOT NULL DEFAULT 0 CHECK (is_business IN (0, 1));
ALTER TABLE transactions ADD COLUMN business_override INTEGER CHECK (business_override IN (0, 1));
CREATE TABLE business_rules (
    merchant_normalized TEXT PRIMARY KEY,
    is_business INTEGER NOT NULL CHECK (is_business IN (0, 1)),
    created_at TEXT NOT NULL
);
CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO app_settings VALUES ('business_label', 'Business');
UPDATE accounts SET is_business = 1
WHERE (name = 'ACME BUS CHECKING' AND mask = '1111')
   OR (name = 'ACME BUS TOTAL SAV' AND mask = '2222');
""",
    4: """
CREATE TABLE alert_preferences (
    person_id INTEGER PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
    topic TEXT NOT NULL DEFAULT '',
    connection INTEGER NOT NULL DEFAULT 1 CHECK(connection IN (0,1)),
    sync_failure INTEGER NOT NULL DEFAULT 1 CHECK(sync_failure IN (0,1)),
    bills INTEGER NOT NULL DEFAULT 1 CHECK(bills IN (0,1)),
    unusual INTEGER NOT NULL DEFAULT 1 CHECK(unusual IN (0,1)),
    budgets INTEGER NOT NULL DEFAULT 1 CHECK(budgets IN (0,1)),
    recap INTEGER NOT NULL DEFAULT 1 CHECK(recap IN (0,1))
);
INSERT INTO alert_preferences(person_id) SELECT id FROM people;
CREATE TABLE alert_deliveries (
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','sent','failed')),
    created_at TEXT NOT NULL,
    PRIMARY KEY(person_id, day)
);
CREATE TABLE sent_alerts (
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    subject TEXT NOT NULL,
    period TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY(person_id, type, subject, period)
);
CREATE TABLE goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 80),
    person_id INTEGER REFERENCES people(id),
    books TEXT NOT NULL DEFAULT 'personal' CHECK(books IN ('personal','business')),
    target_amount REAL NOT NULL CHECK(target_amount > 0),
    target_date TEXT,
    source TEXT NOT NULL CHECK(source IN ('accounts','manual')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK(books != 'business' OR person_id IS NULL)
);
CREATE TABLE goal_accounts (
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    PRIMARY KEY(goal_id, account_id)
);
CREATE TABLE goal_contributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    amount REAL NOT NULL CHECK(amount > 0),
    date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX idx_goal_contributions ON goal_contributions(goal_id, date);
""",
    # Events (trips, weddings…): household-wide; a transaction joins at most one.
    5: """
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 60),
    emoji TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    target_amount REAL CHECK(target_amount IS NULL OR target_amount > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK(start_date <= end_date)
);
ALTER TABLE transactions ADD COLUMN event_id INTEGER REFERENCES events(id) ON DELETE SET NULL;
CREATE INDEX idx_transactions_event ON transactions(event_id);
""",
    6: """
ALTER TABLE transactions ADD COLUMN reviewed_at TEXT;
ALTER TABLE events ADD COLUMN settlement_people TEXT;
ALTER TABLE recurring_streams ADD COLUMN cancelled_at TEXT;
CREATE INDEX idx_transactions_reviewed_date ON transactions(reviewed_at, date);
""",

    7: """
CREATE TABLE change_log (id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, created_at TEXT NOT NULL, actor TEXT NOT NULL CHECK(actor IN ('user','agent')), source TEXT NOT NULL, entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, field TEXT NOT NULL, old_value TEXT, new_value TEXT, undone_at TEXT, undo_batch_id TEXT);
CREATE INDEX idx_change_log_batch ON change_log(batch_id);
CREATE INDEX idx_change_log_created ON change_log(created_at);
""",
    8: """
CREATE TABLE chat_proposals (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,
    message_id TEXT,
    tool_call_id TEXT,
    kind TEXT NOT NULL,
    params TEXT NOT NULL,
    title TEXT NOT NULL,
    impact TEXT NOT NULL,
    before TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','applied','dismissed','stale')),
    batch_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_chat_proposals_conversation ON chat_proposals(conversation_id, id);
""",
    11: """CREATE TABLE transaction_rules (
        id INTEGER PRIMARY KEY, name TEXT, merchant_normalized TEXT NOT NULL,
        amount_min REAL CHECK(amount_min IS NULL OR amount_min >= 0),
        amount_max REAL CHECK(amount_max IS NULL OR amount_max >= 0),
        direction TEXT CHECK(direction IN ('out','in')),
        account_id TEXT REFERENCES accounts(account_id), category TEXT,
        is_business INTEGER CHECK(is_business IN (0,1)), flow TEXT,
        review TEXT CHECK(review IN ('mark_reviewed','needs_review')),
        priority INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        CHECK(amount_min IS NULL OR amount_max IS NULL OR amount_min <= amount_max),
        CHECK(category IS NOT NULL OR is_business IS NOT NULL OR flow IS NOT NULL OR review IS NOT NULL)
    );""",
    10: """ALTER TABLE transactions ADD COLUMN flow_override TEXT; CREATE TABLE flow_rules (merchant_normalized TEXT PRIMARY KEY, flow TEXT NOT NULL, created_at TEXT NOT NULL);""",
    12: """
CREATE TABLE push_subscriptions (
    endpoint TEXT PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX push_subscriptions_person ON push_subscriptions(person_id);
CREATE TABLE app_secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL)""",
    13: """
CREATE TABLE purchase_sharing (
    person_id INTEGER PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
    recipient_id INTEGER REFERENCES people(id) ON DELETE SET NULL,
    fast_food INTEGER NOT NULL DEFAULT 0 CHECK(fast_food IN (0,1)),
    groceries INTEGER NOT NULL DEFAULT 0 CHECK(groceries IN (0,1)),
    extra_fast_food TEXT NOT NULL DEFAULT '[]',
    extra_groceries TEXT NOT NULL DEFAULT '[]',
    enabled_at TEXT
);
CREATE TABLE purchase_alerts (
    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    recipient_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    purchase_key TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY(person_id, recipient_id, purchase_key)
)""",
    9: "CREATE TABLE household_facts (fact_id TEXT PRIMARY KEY, person_id INTEGER REFERENCES people(id), text TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);",
}


def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.commit()
        migrate(conn)


def migrate(conn: sqlite3.Connection) -> None:
    """Versioned via PRAGMA user_version; each step is one transaction."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for v in sorted(MIGRATIONS):
        if v <= version:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            # executescript() would COMMIT first; run statements one by one instead.
            for stmt in (x.strip() for x in MIGRATIONS[v].split(";")):
                if stmt:
                    conn.execute(stmt)
            conn.execute(f"PRAGMA user_version = {v}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise


@contextmanager
def connect(db_path: str) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        yield conn
    finally:
        conn.close()


# ---------- items / accounts ----------

def insert_item(
    db_path: str,
    *,
    item_id: str,
    access_token: str,
    institution_id: str | None,
    institution_name: str | None,
    environment: str,
    person_id: int = 1,
) -> None:
    now = utcnow()
    with connect(db_path) as conn:
        conn.execute(
            """INSERT INTO items
               (item_id, access_token, institution_id, institution_name, environment,
                status, created_at, updated_at, person_id)
               VALUES (?, ?, ?, ?, ?, 'ok', ?, ?, ?)""",
            (item_id, access_token, institution_id, institution_name, environment, now, now, person_id),
        )
        conn.execute(
            "INSERT OR IGNORE INTO sync_state (item_id) VALUES (?)", (item_id,)
        )
        conn.commit()


def set_item_status(db_path: str, item_id: str, status: str, error_code: str | None = None) -> None:
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE items SET status = ?, error_code = ?, updated_at = ? WHERE item_id = ?",
            (status, error_code, utcnow(), item_id),
        )
        conn.commit()


def get_items(db_path: str) -> list[sqlite3.Row]:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM items ORDER BY created_at").fetchall()


def get_item(db_path: str, item_id: str) -> sqlite3.Row | None:
    with connect(db_path) as conn:
        return conn.execute("SELECT * FROM items WHERE item_id = ?", (item_id,)).fetchone()


def delete_item_local(db_path: str, item_id: str) -> int:
    with connect(db_path) as conn:
        cur = conn.execute("DELETE FROM items WHERE item_id = ?", (item_id,))
        conn.commit()
        return cur.rowcount


def upsert_account(db_path: str, item_id: str, acct: dict[str, Any]) -> None:
    bal = acct.get("balances") or {}
    with connect(db_path) as conn:
        conn.execute(
            """INSERT INTO accounts
               (account_id, item_id, name, official_name, mask, type, subtype, currency,
                current_balance, available_balance, credit_limit, balance_updated_at, person_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                       COALESCE((SELECT person_id FROM items WHERE item_id = ?), 1))
               ON CONFLICT(account_id) DO UPDATE SET
                 name = excluded.name,
                 official_name = excluded.official_name,
                 mask = excluded.mask,
                 type = excluded.type,
                 subtype = excluded.subtype,
                 currency = excluded.currency,
                 current_balance = excluded.current_balance,
                 available_balance = excluded.available_balance,
                 credit_limit = excluded.credit_limit,
                 balance_updated_at = excluded.balance_updated_at""",
            (
                acct["account_id"],
                item_id,
                acct.get("name") or "Account",
                acct.get("official_name"),
                acct.get("mask"),
                acct.get("type") or "other",
                acct.get("subtype"),
                bal.get("iso_currency_code") or "USD",
                bal.get("current"),
                bal.get("available"),
                bal.get("limit"),
                utcnow(),
                item_id,
            ),
        )
        conn.commit()


def get_accounts(db_path: str, include_hidden: bool = True, person_id: int | None = None) -> list[sqlite3.Row]:
    q = """SELECT a.*, i.institution_name, i.status AS item_status
           FROM accounts a JOIN items i ON i.item_id = a.item_id WHERE 1 = 1"""
    params: list[Any] = []
    if not include_hidden:
        q += " AND a.hidden = 0"
    if person_id is not None:
        q += " AND a.person_id = ?"
        params.append(person_id)
    with connect(db_path) as conn:
        return conn.execute(q + " ORDER BY i.institution_name, a.name", params).fetchall()


# ---------- people ----------

def get_people(db_path: str) -> list[sqlite3.Row]:
    with connect(db_path) as conn:
        return conn.execute("SELECT id, name, color FROM people ORDER BY id").fetchall()


def person_exists(db_path: str, person_id: int) -> bool:
    with connect(db_path) as conn:
        return conn.execute("SELECT 1 FROM people WHERE id = ?", (person_id,)).fetchone() is not None


# ---------- snapshots ----------

def upsert_snapshot(
    db_path: str,
    *,
    account_id: str,
    snapshot_date: str,
    current_balance: float | None,
    available_balance: float | None,
    credit_limit: float | None,
    currency: str = "USD",
) -> None:
    with connect(db_path) as conn:
        conn.execute(
            """INSERT INTO balance_snapshots
               (account_id, snapshot_date, current_balance, available_balance,
                credit_limit, currency, taken_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(account_id, snapshot_date) DO UPDATE SET
                 current_balance = excluded.current_balance,
                 available_balance = excluded.available_balance,
                 credit_limit = excluded.credit_limit,
                 taken_at = excluded.taken_at""",
            (account_id, snapshot_date, current_balance, available_balance,
             credit_limit, currency, utcnow()),
        )
        conn.commit()


# ---------- sync state ----------

def get_cursor(db_path: str, item_id: str) -> str | None:
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT cursor FROM sync_state WHERE item_id = ?", (item_id,)
        ).fetchone()
    return row["cursor"] if row else None


def save_sync_result(
    db_path: str,
    item_id: str,
    *,
    cursor: str | None,
    status: str,
    added: int = 0,
    modified: int = 0,
    removed: int = 0,
) -> None:
    with connect(db_path) as conn:
        conn.execute(
            """INSERT INTO sync_state
               (item_id, cursor, last_sync_at, last_sync_status, last_added, last_modified, last_removed)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(item_id) DO UPDATE SET
                 cursor = COALESCE(excluded.cursor, sync_state.cursor),
                 last_sync_at = excluded.last_sync_at,
                 last_sync_status = excluded.last_sync_status,
                 last_added = excluded.last_added,
                 last_modified = excluded.last_modified,
                 last_removed = excluded.last_removed""",
            (item_id, cursor, utcnow(), status, added, modified, removed),
        )
        conn.commit()
