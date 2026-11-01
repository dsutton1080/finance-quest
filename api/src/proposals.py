"""Apply user-approved chat proposals using audited classification writes."""
import json

from . import db
from .classification_writes import Writer


def apply(conn, proposal_row):
    p = proposal_row
    writer = Writer(conn, 'agent', f"chat:{p['conversation_id']}:proposal:{p['id']}")
    conflicts = []
    for entry in json.loads(p['before']):
        try:
            current = ([r[0] for r in conn.execute('SELECT id FROM transaction_rules WHERE merchant_normalized=? ORDER BY id', (entry['entity_id'],))] if entry['entity_type'] == 'transaction_rule_set' else writer.current(entry['entity_type'], entry['entity_id'], entry['field']))
        except KeyError:
            current = None
        if current != entry['value']:
            conflicts.append({**entry, 'current': current})
    if conflicts:
        conn.execute("UPDATE chat_proposals SET status='stale', updated_at=? WHERE id=?", (db.utcnow(), p['id']))
        return {'id': p['id'], 'status': 'stale', 'message': 'Proposal is stale', 'conflicts': conflicts}
    params = json.loads(p['params'])
    if p['kind'] == 'rule':
        now = db.utcnow()
        params.update(id=conn.execute('SELECT COALESCE(MAX(id), 0)+1 FROM transaction_rules').fetchone()[0], created_at=now, updated_at=now)
        writer.set('transaction_rule', params['id'], 'rule', params)
    elif p['kind'] == 'fact':
        writer.set('household_fact', params['fact_id'], 'fact', {'person_id': params['person_id'], 'text': params['text']})
    elif p['kind'] == 'recategorize':
        for txn in params['transaction_ids']:
            writer.set_txn_category(txn, params['category'], params.get('apply_to_merchant', False))
    elif p['kind'] == 'merchant_rule':
        writer.set_merchant_category_rule(params['merchant'], params['category'])
    elif p['kind'] == 'flow':
        if 'merchant' in params:
            writer.set('merchant_flow_rule', params['merchant'], 'flow', params['flow'])
        else:
            for txn in params['transaction_ids']:
                writer.set('transaction', txn, 'flow_override', params['flow'])
    elif p['kind'] == 'business':
        if 'merchant' in params:
            writer.set_merchant_business_rule(params['merchant'], params['is_business'])
        else:
            for txn in params['transaction_ids']:
                writer.set_txn_business(txn, params['is_business'])
    elif p['kind'] == 'mark_reviewed':
        for txn in params['transaction_ids']:
            writer.set_reviewed(txn, True)
    else:
        raise ValueError('unknown proposal kind')
    conn.execute("UPDATE chat_proposals SET status='applied', batch_id=?, updated_at=? WHERE id=?", (writer.batch_id, db.utcnow(), p['id']))
    return {'id': p['id'], 'status': 'applied', 'batch_id': writer.batch_id}


def listing(conn, conv_id):
    rows = conn.execute("""SELECT p.id, p.kind, p.title, p.impact, p.status, p.batch_id,
        EXISTS(SELECT 1 FROM change_log c WHERE c.batch_id=p.batch_id AND c.undone_at IS NOT NULL) AS undone,
        p.tool_call_id, p.created_at FROM chat_proposals p WHERE p.conversation_id=? ORDER BY p.id""", (conv_id,)).fetchall()
    return [{**dict(r), 'impact': json.loads(r['impact']), 'undone': bool(r['undone'])} for r in rows]
