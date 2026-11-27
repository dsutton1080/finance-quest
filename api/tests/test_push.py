"""Web Push: phone subscriptions, routing (phone first, ntfy fallback) and the
encrypted payload exactly as a phone would decrypt it. No real network sends."""
import base64
import json
import os
import re
from datetime import date
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src import alerts, db
from src.main import _finance_data
from test_business import client  # noqa: F401
from test_elevate import alert_fixture


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def unb64u(s):
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


class Phone:
    """A fake browser subscription holding real P-256 keys, so payloads can be decrypted."""
    n = 0

    def __init__(self, host='push.example.com'):
        Phone.n += 1
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.pub = self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.auth = os.urandom(16)
        self.endpoint = f'https://{host}/send/{Phone.n}-{b64u(os.urandom(6))}'
        self.json = {'endpoint': self.endpoint, 'expirationTime': None, 'keys': {'p256dh': b64u(self.pub), 'auth': b64u(self.auth)}}

    def decrypt(self, body):
        salt, idlen = body[:16], body[20]
        as_pub, ct = body[21:21 + idlen], body[21 + idlen:]
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
        hkdf = lambda ikm, salt, info, n: HKDF(hashes.SHA256(), n, salt, info).derive(ikm)
        ikm = hkdf(shared, self.auth, b'WebPush: info\0' + self.pub + as_pub, 32)
        cek = hkdf(ikm, salt, b'Content-Encoding: aes128gcm\0', 16)
        nonce = hkdf(ikm, salt, b'Content-Encoding: nonce\0', 12)
        pt = AESGCM(cek).decrypt(nonce, ct, None).rstrip(b'\0')
        assert pt[-1:] == b'\x02', 'last-record delimiter'
        return json.loads(pt[:-1])


class FakeSession:
    """Stands in for the push service: records requests and answers with `status`."""
    def __init__(self, status=201):
        self.status, self.posts = status, []

    def post(self, url, data=None, headers=None, timeout=None, **kw):
        self.posts.append({'url': url, 'data': data, 'headers': headers})
        r = Mock(status_code=self.status, text='', content=b'', headers={})
        return r


def test_real_payload_is_encrypted_for_the_phone_and_signed_with_the_published_key(tmp_db):
    phone, session = Phone(), FakeSession()
    sub = {'endpoint': phone.endpoint, 'p256dh': phone.json['keys']['p256dh'], 'auth': phone.json['keys']['auth']}
    message = 'Bank: needs attention · “quoted” ✓'
    assert alerts.push_send(tmp_db, sub, {'title': 'Finance Quest · daily alerts', 'body': message, 'url': '/'}, session) == 'ok'
    [post] = session.posts
    assert post['url'] == phone.endpoint
    assert phone.decrypt(post['data']) == {'title': 'Finance Quest · daily alerts', 'body': message, 'url': '/'}
    h = {k.lower(): str(v) for k, v in post['headers'].items()}
    assert h['content-encoding'] == 'aes128gcm' and h['ttl'] == str(alerts.PUSH_TTL_S) and h['urgency'] == 'high'
    # Authorization: vapid t=<ES256 JWT>, k=<public key>
    m = re.fullmatch(r'vapid t=([^,]+),\s*k=(\S+)', h['authorization'])
    assert m, h['authorization']
    jwt, published = m.groups()
    assert published == alerts.vapid(tmp_db)[1]
    head, claims, sig = jwt.split('.')
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64u(published))
    raw = unb64u(sig)
    pub.verify(encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:])), f'{head}.{claims}'.encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(unb64u(claims))
    assert claims['aud'] == 'https://push.example.com' and claims['sub'].startswith(('mailto:', 'https://'))


@pytest.mark.parametrize('status,result', [(410, 'gone'), (404, 'gone'), (500, 'error'), (429, 'error')])
def test_push_service_status_mapping(tmp_db, status, result):
    phone = Phone()
    sub = {'endpoint': phone.endpoint, 'p256dh': phone.json['keys']['p256dh'], 'auth': phone.json['keys']['auth']}
    assert alerts.push_send(tmp_db, sub, {'title': 't'}, FakeSession(status)) == result


def test_real_push_sender_refuses_in_tests(tmp_db):
    with pytest.raises(RuntimeError, match='disabled in tests'):
        alerts.push_send(tmp_db, {'endpoint': 'https://x/y', 'p256dh': '', 'auth': ''}, {})


def test_vapid_key_is_generated_once_and_persisted(tmp_db):
    alerts._vapid_cache.clear()
    first = alerts.vapid(tmp_db)[1]
    alerts._vapid_cache.clear()
    assert alerts.vapid(tmp_db)[1] == first
    raw = unb64u(first)
    assert len(raw) == 65 and raw[0] == 4


def test_long_digest_is_trimmed_to_fit_a_push():
    body = alerts.push_body('é' * 4000)
    assert len(body.encode()) <= alerts.PUSH_BODY_MAX and body.endswith('Open Finance Quest for details.')
    assert alerts.push_body('short') == 'short'


async def test_subscribe_move_unsubscribe_and_counts(client, tmp_db):
    key = (await client.get('/alerts/push/key')).json()['public_key']
    assert len(unb64u(key)) == 65
    phone = Phone()
    devices = lambda r: {p['person_id']: p['push_devices'] for p in r.json()['preferences']}
    assert (await client.post('/alerts/push/1', json=phone.json)).json() == {'push_devices': 1}
    assert devices(await client.get('/alerts/settings')) == {1: 1, 2: 0}
    # The same phone picking the other person moves, not duplicates.
    assert (await client.post('/alerts/push/2', json=phone.json)).json() == {'push_devices': 1}
    assert devices(await client.get('/alerts/settings')) == {1: 0, 2: 1}
    # Unsubscribing under the wrong person is a no-op.
    await client.request('DELETE', '/alerts/push/1', json={'endpoint': phone.endpoint})
    assert devices(await client.get('/alerts/settings')) == {1: 0, 2: 1}
    assert (await client.request('DELETE', '/alerts/push/2', json={'endpoint': phone.endpoint})).json() == {'push_devices': 0}


async def test_subscription_validation(client):
    phone = Phone()
    for endpoint in ['http://push.example.com/x', 'ftp://x/y', 'not a url', 'https://']:
        assert (await client.post('/alerts/push/1', json={**phone.json, 'endpoint': endpoint})).status_code == 422
    assert (await client.post('/alerts/push/1', json={**phone.json, 'keys': {'p256dh': 'short', 'auth': phone.json['keys']['auth']}})).status_code == 422
    assert (await client.post('/alerts/push/999', json=phone.json)).status_code == 404


async def test_test_send_prefers_the_phone_over_ntfy(client, tmp_db, monkeypatch):
    ntfy, pusher = Mock(), Mock(return_value='ok')
    monkeypatch.setattr(alerts, 'publish', ntfy)
    monkeypatch.setattr(alerts, 'push_send', lambda path, sub, payload: pusher(sub, payload))
    await client.put('/alerts/settings/1', json={'topic': 'fq-staging-test-unit'})
    phone = Phone()
    await client.post('/alerts/push/1', json=phone.json)
    r = await client.post('/alerts/test/1')
    assert r.status_code == 200 and r.json()['via'] == 'push'
    ntfy.assert_not_called()
    sub, payload = pusher.call_args.args
    assert sub['endpoint'] == phone.endpoint
    assert payload == {'title': 'Finance Quest test', 'body': 'Notifications are connected. This is a test.', 'url': '/'}


async def test_expired_phone_is_removed_and_ntfy_takes_over(client, monkeypatch):
    ntfy = Mock()
    monkeypatch.setattr(alerts, 'publish', ntfy)
    monkeypatch.setattr(alerts, 'push_send', lambda *a: 'gone')
    await client.put('/alerts/settings/1', json={'topic': 'fq-staging-test-unit'})
    await client.post('/alerts/push/1', json=Phone().json)
    r = await client.post('/alerts/test/1')
    assert r.json()['via'] == 'ntfy' and ntfy.call_count == 1
    assert (await client.get('/alerts/settings')).json()['preferences'][0]['push_devices'] == 0


async def test_temporary_failure_is_502_without_an_ntfy_duplicate(client, monkeypatch):
    ntfy = Mock()
    monkeypatch.setattr(alerts, 'publish', ntfy)
    monkeypatch.setattr(alerts, 'push_send', lambda *a: 'error')
    await client.put('/alerts/settings/1', json={'topic': 'fq-staging-test-unit'})
    await client.post('/alerts/push/1', json=Phone().json)
    assert (await client.post('/alerts/test/1')).status_code == 502
    ntfy.assert_not_called()
    assert (await client.get('/alerts/settings')).json()['preferences'][0]['push_devices'] == 1


async def test_one_working_phone_is_enough(client, monkeypatch):
    bad, good = Phone(), Phone()
    monkeypatch.setattr(alerts, 'push_send', lambda path, sub, payload: 'error' if sub['endpoint'] == bad.endpoint else 'ok')
    await client.post('/alerts/push/1', json=bad.json)
    await client.post('/alerts/push/1', json=good.json)
    assert (await client.post('/alerts/test/1')).json()['via'] == 'push'


async def test_nothing_configured_explains_what_to_set_up(client):
    r = await client.post('/alerts/test/2')
    assert r.status_code == 422 and 'Turn on notifications for this phone' in r.json()['detail']


def _subscribe(path, pid, phone):
    with db.connect(path) as c:
        c.execute('INSERT INTO push_subscriptions VALUES(?,?,?,?,?)', (phone.endpoint, pid, phone.json['keys']['p256dh'], phone.json['keys']['auth'], db.utcnow()))
        c.commit()


def test_daily_digest_reaches_a_phone_only_person_once(tmp_db):
    alert_fixture(tmp_db); cfg = _finance_data()[1]; today = date(2026, 6, 15)
    with db.connect(tmp_db) as c:
        c.execute("UPDATE alert_preferences SET topic='' WHERE person_id=2"); c.commit()
    phone = Phone(); _subscribe(tmp_db, 2, phone)
    ntfy, pusher = Mock(), Mock(return_value='ok')
    r = alerts.run(tmp_db, cfg, today, publisher=ntfy, pusher=pusher)
    by = {x['person_id']: x for x in r['results']}
    assert by[1]['via'] == 'ntfy' and by[2]['via'] == 'push'
    assert ntfy.call_count == 1 and ntfy.call_args.args[0] == 'fq-staging-test-1'
    sub, payload = pusher.call_args.args
    assert sub['endpoint'] == phone.endpoint and payload['title'] == 'Finance Quest · daily alerts' and 'partner' in payload['body']
    alerts.run(tmp_db, cfg, today, publisher=ntfy, pusher=pusher)
    assert pusher.call_count == 1  # daily limit still applies


def test_digest_push_failure_is_recorded_like_an_ntfy_failure(tmp_db):
    alert_fixture(tmp_db); cfg = _finance_data()[1]; today = date(2026, 6, 15)
    _subscribe(tmp_db, 1, Phone())
    ntfy, pusher = Mock(), Mock(return_value='error')
    by = {x['person_id']: x for x in alerts.run(tmp_db, cfg, today, publisher=ntfy, pusher=pusher)['results']}
    assert by[1]['status'] == 'failed'
    assert [c.args[0] for c in ntfy.call_args_list] == ['fq-staging-test-2']  # person 1 got no ntfy duplicate
    with db.connect(tmp_db) as c:
        assert c.execute("SELECT status FROM alert_deliveries WHERE person_id=1").fetchone()[0] == 'failed'
        assert not c.execute('SELECT 1 FROM sent_alerts WHERE person_id=1').fetchone()


def test_vapid_subject_from_an_https_address_with_a_port_is_accepted_by_py_vapid(tmp_db, monkeypatch):
    # Regression: py_vapid refused "https://host:8444" as the contact, so every real push failed.
    from py_vapid import _check_sub
    subject = alerts.vapid_subject('https://host.example.ts.net:8444')
    assert subject == 'https://host.example.ts.net' and _check_sub(subject)
    assert alerts.vapid_subject('http://localhost:8440').startswith('mailto:')
    assert alerts.vapid_subject('https://x:1', 'mailto:me@example.com') == 'mailto:me@example.com'
    monkeypatch.setattr(alerts, 'VAPID_SUBJECT', subject)
    phone = Phone()
    sub = {'endpoint': phone.endpoint, 'p256dh': phone.json['keys']['p256dh'], 'auth': phone.json['keys']['auth']}
    assert alerts.push_send(tmp_db, sub, {'title': 't'}, FakeSession()) == 'ok'
