from src import db


def _seed_item(path, item_id="item-1"):
    db.insert_item(
        path,
        item_id=item_id,
        access_token="access-token-1",
        institution_id="ins_1",
        institution_name="Test Bank",
        environment="sandbox",
    )


ACCT = {
    "account_id": "acct-1",
    "name": "Checking",
    "official_name": "Free Checking",
    "mask": "1234",
    "type": "depository",
    "subtype": "checking",
    "balances": {"current": 500.25, "available": 480.10, "limit": None, "iso_currency_code": "USD"},
}


def test_schema_and_item_roundtrip(tmp_db):
    _seed_item(tmp_db)
    items = db.get_items(tmp_db)
    assert len(items) == 1
    assert items[0]["status"] == "ok"
    # sync_state row auto-created with NULL cursor
    assert db.get_cursor(tmp_db, "item-1") is None


def test_v6_migration_adds_review_and_settlement_columns(tmp_db):
    with db.connect(tmp_db) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == max(db.MIGRATIONS)
        transaction_columns = {r[1] for r in conn.execute("PRAGMA table_info(transactions)")}
        event_columns = {r[1] for r in conn.execute("PRAGMA table_info(events)")}
        recurring_columns = {r[1] for r in conn.execute("PRAGMA table_info(recurring_streams)")}
    assert {"reviewed_at"} <= transaction_columns
    assert {"settlement_people"} <= event_columns
    assert {"cancelled_at"} <= recurring_columns


def test_v7_change_log_schema(tmp_db):
    with db.connect(tmp_db) as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0] >= 7
        columns = {r[1] for r in conn.execute('PRAGMA table_info(change_log)')}
        assert {'batch_id', 'old_value', 'new_value', 'undone_at', 'undo_batch_id'} <= columns
        assert len(conn.execute('PRAGMA index_list(change_log)').fetchall()) >= 2


def test_v8_chat_proposals_schema_and_cascade(tmp_db):
    import sqlite3
    import pytest

    with db.connect(tmp_db) as conn:
        conn.execute("INSERT INTO chat_conversations (title, created_at, updated_at) VALUES ('test', 'now', 'now')")
        conv_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute("INSERT INTO chat_proposals (conversation_id, kind, params, title, impact, before, created_at, updated_at) VALUES (?, 'test', '{}', 'test', '{}', '[]', 'now', 'now')", (conv_id,))
        assert conn.execute('SELECT status FROM chat_proposals').fetchone()[0] == 'pending'
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE chat_proposals SET status='invalid'")
        conn.execute('DELETE FROM chat_conversations WHERE id=?', (conv_id,))
        assert conn.execute('SELECT count(*) FROM chat_proposals').fetchone()[0] == 0


def test_account_upsert_idempotent(tmp_db):
    _seed_item(tmp_db)
    db.upsert_account(tmp_db, "item-1", ACCT)
    updated = dict(ACCT)
    updated["balances"] = {**ACCT["balances"], "current": 600.00}
    db.upsert_account(tmp_db, "item-1", updated)

    accounts = db.get_accounts(tmp_db)
    assert len(accounts) == 1
    assert accounts[0]["current_balance"] == 600.00
    assert accounts[0]["institution_name"] == "Test Bank"


def test_snapshot_upsert_idempotent(tmp_db):
    _seed_item(tmp_db)
    db.upsert_account(tmp_db, "item-1", ACCT)
    for bal in (100.0, 150.0):
        db.upsert_snapshot(
            tmp_db,
            account_id="acct-1",
            snapshot_date="2026-06-12",
            current_balance=bal,
            available_balance=bal,
            credit_limit=None,
        )
    with db.connect(tmp_db) as conn:
        rows = conn.execute("SELECT * FROM balance_snapshots").fetchall()
    assert len(rows) == 1
    assert rows[0]["current_balance"] == 150.0


def test_cascade_delete(tmp_db):
    _seed_item(tmp_db)
    db.upsert_account(tmp_db, "item-1", ACCT)
    db.upsert_snapshot(
        tmp_db, account_id="acct-1", snapshot_date="2026-06-12",
        current_balance=1.0, available_balance=1.0, credit_limit=None,
    )
    assert db.delete_item_local(tmp_db, "item-1") == 1
    with db.connect(tmp_db) as conn:
        assert conn.execute("SELECT COUNT(*) c FROM accounts").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) c FROM balance_snapshots").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) c FROM sync_state").fetchone()["c"] == 0


def test_item_status_update(tmp_db):
    _seed_item(tmp_db)
    db.set_item_status(tmp_db, "item-1", "login_required", "ITEM_LOGIN_REQUIRED")
    item = db.get_item(tmp_db, "item-1")
    assert item["status"] == "login_required"
    assert item["error_code"] == "ITEM_LOGIN_REQUIRED"


def test_sync_result_keeps_cursor_on_null(tmp_db):
    _seed_item(tmp_db)
    db.save_sync_result(tmp_db, "item-1", cursor="cursor-A", status="ok", added=5)
    assert db.get_cursor(tmp_db, "item-1") == "cursor-A"
    # error result with cursor=None must not clobber the saved cursor
    db.save_sync_result(tmp_db, "item-1", cursor=None, status="error:ITEM_LOGIN_REQUIRED")
    assert db.get_cursor(tmp_db, "item-1") == "cursor-A"
