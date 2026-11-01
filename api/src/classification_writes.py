"""Atomic, auditable writes to user classification state."""
import json
from datetime import datetime, timezone
from uuid import uuid4

from . import db
from .categorize import normalize_merchant

FIELDS = {
    ('transaction_rule', 'rule'): ('transaction_rules', 'id'),
    ('household_fact', 'fact'): ('household_facts', 'fact_id'),
    ('transaction', 'flow_override'): ('transactions', 'transaction_id'),
    ('merchant_flow_rule', 'flow'): ('flow_rules', 'merchant_normalized'),
    ('transaction', 'category_override'): ('transactions', 'transaction_id'),
    ('transaction', 'business_override'): ('transactions', 'transaction_id'),
    ('transaction', 'reviewed_at'): ('transactions', 'transaction_id'),
    ('account', 'is_business'): ('accounts', 'account_id'),
    ('merchant_category_rule', 'category'): ('category_overrides', 'merchant_normalized'),
    ('merchant_business_rule', 'is_business'): ('business_rules', 'merchant_normalized'),
}


def encode(value):
    return None if value is None else json.dumps(value)


def decode(value):
    return None if value is None else json.loads(value)


class Writer:
    def __init__(self, conn, actor, source, batch_id=None):
        self.conn, self.actor, self.source = conn, actor, source
        self.batch_id = batch_id or uuid4().hex
        self.created_at = datetime.now(timezone.utc).isoformat(timespec='microseconds')

    def current(self, entity, key, field):
        table, pk = FIELDS[entity, field]
        if entity == 'transaction_rule':
            row = self.conn.execute('SELECT * FROM transaction_rules WHERE id=?', (key,)).fetchone()
            return dict(row) if row else None
        if entity == 'household_fact':
            row = self.conn.execute('SELECT person_id, text FROM household_facts WHERE fact_id=?', (key,)).fetchone()
            return dict(row) if row else None
        row = self.conn.execute(f'SELECT {field} FROM {table} WHERE {pk}=?', (key,)).fetchone()
        if row is None and entity in ('transaction', 'account'):
            raise KeyError(key)
        return row[0] if row else None

    def set(self, entity, key, field, value):
        table, pk = FIELDS[entity, field]
        old = self.current(entity, key, field)
        if old == value:
            return
        if entity == 'transaction_rule':
            if value is None:
                self.conn.execute('DELETE FROM transaction_rules WHERE id=?', (key,))
            else:
                columns = list(value)
                updates = ', '.join(f'{c}=excluded.{c}' for c in columns if c != 'id')
                self.conn.execute(f"INSERT INTO transaction_rules ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) ON CONFLICT(id) DO UPDATE SET {updates}", tuple(value[c] for c in columns))
        elif entity == 'household_fact':
            if value is None:
                old = dict(self.conn.execute('SELECT person_id, text, created_at, updated_at FROM household_facts WHERE fact_id=?', (key,)).fetchone())
                self.conn.execute('DELETE FROM household_facts WHERE fact_id=?', (key,))
            else:
                now = db.utcnow()
                self.conn.execute('INSERT INTO household_facts (fact_id, person_id, text, created_at, updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(fact_id) DO UPDATE SET person_id=excluded.person_id, text=excluded.text, updated_at=excluded.updated_at', (key, value['person_id'], value['text'], value.get('created_at', now), value.get('updated_at', now)))
        elif entity.startswith('merchant_'):
            if value is None:
                self.conn.execute(f'DELETE FROM {table} WHERE {pk}=?', (key,))
            else:
                self.conn.execute(f'INSERT INTO {table} ({pk}, {field}, created_at) VALUES (?, ?, ?) ON CONFLICT({pk}) DO UPDATE SET {field}=excluded.{field}', (key, value, db.utcnow()))
        elif entity == 'transaction':
            self.conn.execute(f'UPDATE {table} SET {field}=?, updated_at=? WHERE {pk}=?', (value, db.utcnow(), key))
        else:
            self.conn.execute(f'UPDATE {table} SET {field}=? WHERE {pk}=?', (value, key))
        self.conn.execute('INSERT INTO change_log (batch_id,created_at,actor,source,entity_type,entity_id,field,old_value,new_value) VALUES (?,?,?,?,?,?,?,?,?)', (self.batch_id,self.created_at,self.actor,self.source,entity,str(key),field,encode(old),encode({k: value[k] for k in ('person_id', 'text')} if entity == 'household_fact' and value is not None else value)))

    def set_txn_category(self, txn_id, category, apply_to_merchant=False):
        self.set('transaction', txn_id, 'category_override', category)
        if apply_to_merchant and category is not None:
            row = self.conn.execute('SELECT merchant_name,name FROM transactions WHERE transaction_id=?', (txn_id,)).fetchone()
            key = normalize_merchant(row['merchant_name'] or row['name'])
            if key:
                self.set_merchant_category_rule(key, category)

    def set_txn_business(self, txn_id, value):
        self.set('transaction', txn_id, 'business_override', None if value is None else int(value))

    def set_merchant_category_rule(self, key, category):
        self.set('merchant_category_rule', key, 'category', category)

    def set_merchant_business_rule(self, key, value):
        self.set('merchant_business_rule', key, 'is_business', None if value is None else int(value))

    def set_account_business(self, key, value):
        self.set('account', key, 'is_business', int(value))

    def set_reviewed(self, key, value):
        old = self.current('transaction', key, 'reviewed_at')
        self.set('transaction', key, 'reviewed_at', (old or db.utcnow()) if value else None)


def next_rule_id(conn):
    """Never reuse a rule id, so undoing a deletion can't collide with a newer rule."""
    return conn.execute("""SELECT MAX(COALESCE((SELECT MAX(id) FROM transaction_rules), 0),
        COALESCE((SELECT MAX(CAST(entity_id AS INTEGER)) FROM change_log WHERE entity_type='transaction_rule'), 0)) + 1""").fetchone()[0]
