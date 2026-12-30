from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core import markets as k, push

APPLE = 'https://web.push.apple.com/abc'
ALL = list(push.TOPICS)
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b'=').decode()


class Phone:
    """A device with real keys, so the test reads a message exactly as a phone does."""

    def __init__(self):
        from cryptography.hazmat.primitives import serialization as s
        from cryptography.hazmat.primitives.asymmetric import ec
        self.key, self.secret = ec.generate_private_key(ec.SECP256R1()), b'0123456789abcdef'
        self.p256dh = b64(self.key.public_key().public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint))
        self.auth = b64(self.secret)

    def read(self, data):
        import http_ece
        return json.loads(http_ece.decrypt(data, private_key=self.key, auth_secret=self.secret, version='aes128gcm'))


class Answer:
    def __init__(self, code):
        self.status_code, self.text, self.reason, self.headers = code, '', '', {}


@pytest.fixture
def box(monkeypatch):
    """Everything saved is in memory, and everything sent is kept instead of leaving the computer."""
    import requests
    b = {'saved': {}, 'out': [], 'codes': {}}
    monkeypatch.setattr(push, '_load', lambda key: json.loads(json.dumps(b['saved'].get(key))))
    monkeypatch.setattr(push, '_save', lambda key, value: b['saved'].__setitem__(key, json.loads(json.dumps(value))))

    def post(url, data=None, headers=None, **kw):
        b['out'].append((url, data, headers))
        return Answer(b['codes'].get(url, 201))
    monkeypatch.setattr(requests, 'post', post)
    return b


def test_a_phone_can_read_what_is_sent(box):
    me = Phone()
    assert push.add(APPLE, me.p256dh, me.auth, ALL) == {'new': True, 'want': ALL}
    url, data, headers = box['out'][0]
    assert url == APPLE and me.read(data)['title'] == 'Notifications are on'
    sent = {key.lower(): value for key, value in headers.items()}
    assert sent['authorization'].startswith('vapid ') and int(sent['ttl']) == 12 * 3600
    assert push.add(APPLE, me.p256dh, me.auth, ALL)['new'] is False and len(box['out']) == 1      # the page tells it again on every visit


@pytest.mark.parametrize('address', ['http://web.push.apple.com/a', 'https://evil.com/a', 'https://web.push.apple.com.evil.com/a', 'https://web.push.apple.com@evil.com/a',
                                     'https://web.push.apple.com:8080/a', 'https://127.0.0.1/a', 'https://notpush.apple.com/a', 'nonsense'])
def test_only_real_push_services_are_accepted(box, address):
    with pytest.raises(ValueError):
        push.add(address, 'x', 'y')
    assert not box['out'] and not box['saved']


def test_a_device_gets_only_what_it_switched_on(box):
    me = Phone()
    push.add(APPLE + 'all', me.p256dh, me.auth, ALL)
    push.add(APPLE + 'two', me.p256dh, me.auth, ['btc', 'gold'])
    assert push.add(APPLE + 'two', me.p256dh, me.auth)['want'] == ['gold', 'btc']     # a normal visit does not change the choice
    box['out'].clear()
    push.orders('th', thai(buy('KBANK')))
    push.late(None)
    push.solved()
    assert {url for url, *_ in box['out']} == {APPLE + 'all'} and len(box['out']) == 3
    push.changed('Bitcoin', True, 'why', 'btc')
    assert [url for url, *_ in box['out'][3:]].count(APPLE + 'two') == 1


def test_a_device_that_turned_it_off_is_forgotten_but_not_one_with_a_passing_problem(box):
    me = Phone()
    for name in 'abc':
        push.add(APPLE + name, me.p256dh, me.auth, ALL)
    box['codes'] = {APPLE + 'a': 410, APPLE + 'b': 500}
    assert push.send('t', 'b', 'th') == {'sent': 1, 'gone': 1, 'failed': 1}
    assert set(box['saved']['push_devices']) == {APPLE + 'b', APPLE + 'c'}
    push.remove(APPLE + 'c')
    assert set(box['saved']['push_devices']) == {APPLE + 'b'}


def test_a_broken_device_or_database_never_stops_the_check(box, monkeypatch):
    box['saved']['push_devices'] = {APPLE: {'p256dh': 'broken', 'auth': 'x', 'want': ['th']}}
    assert push.send('t', 'b', 'th')['failed'] == 1

    def down(key):
        raise RuntimeError('database down')
    monkeypatch.setattr(push, '_load', down)
    assert push.send('t', 'b', 'th') == {'sent': 0}


def test_there_is_a_limit_on_devices(box, monkeypatch):
    me = Phone()
    monkeypatch.setattr(push, 'MOST', 1)
    push.add(APPLE, me.p256dh, me.auth, ALL)
    with pytest.raises(OverflowError):
        push.add(APPLE + '2', me.p256dh, me.auth, ALL)


# ── Words ─────────────────────────────────────────────────────────────────────
def thai(*orders):
    s = k.new_state('th')
    s['message'] = {'date': '2027-01-18', 'fill_from': '2027-01-19', 'list': list(orders), 'up': True, 'keep': 0, 'sent': False}
    s['orders'] = {'fill_from': '2027-01-19', 'list': list(orders)}
    return s


def buy(name, n=1000):
    return {'o': 'BUY', 't': name + '.BK', 'n': n, 'px': 100.0, 'why': 'high', 'from': '2027-01-19'}


def sell(name, g=-10.2):
    return {'o': 'SELL', 't': name + '.BK', 'n': 1000, 'px': 100.0, 'g': g, 'why': 'trail', 'from': '2027-01-19'}


def test_the_title_says_what_to_do_and_the_text_how_much_and_when():
    words = lambda *o, **kw: push.order_message(thai(*o), list(o), '2027-01-19', **kw)
    assert words(buy('KBANK')) == ('🟢 Buy KBANK', 'Tuesday 19 Jan, from 10:00 Thai time\nUse 10% of your account\nLast close ฿100.00, a new 2-year high')
    assert words(sell('PTT')) == ('🔴 Sell all PTT', 'Tuesday 19 Jan, from 10:00 Thai time\nFell 15% from its high. Result −10%')
    assert words(buy('KBANK'), today=True)== ('🟢 Today: Buy KBANK', 'From 10:00 Thai time\nUse 10% of your account\nLast close ฿100.00, a new 2-year high')
    title, text = words(sell('PTT'), *[buy(f'S{i}') for i in range(6)])
    assert title == '🔴🟢 7 Thai orders'
    assert text == 'Tuesday 19 Jan, from 10:00 Thai time\n🔴 Sell all PTT first\n🟢 Buy S0 10%, S1 10%, S2 10%, S3 10% and 2 more'


def test_usa_and_australia_say_which_market_and_that_it_is_information():
    s, first = k.new_state('us'), {**buy('NVDA', 50), 't': 'NVDA', 'why': 'list'}
    words = lambda *o, m='us': push.order_message(s, list(o), '2027-01-19', m=m)
    assert words(first) == ('🟢 USA: Buy NVDA', 'Tuesday 19 Jan, from 21:30 Thai time\nUse 5% of your account\nLast close $100.00, one of the strongest\nInformation only')
    assert words({**sell('NVDA', 12), 't': 'NVDA', 'why': 'list'})[1] == 'Tuesday 19 Jan, from 21:30 Thai time\nNo longer a top stock. Result +12%\nInformation only'
    title, text = words(*[{**first, 't': f'S{i}'} for i in range(15)], m='au')
    assert title == '🟢 Australia: 15 orders' and text.startswith('Tuesday 19 Jan, from 06:00 Thai time') and text.endswith('S3 5% and 11 more\nInformation only')


def test_the_evening_message_goes_once_even_when_discord_fails(monkeypatch):
    s, pops, saved = thai(buy('KBANK')), [], []
    monkeypatch.setattr(push, 'orders', lambda m, state: pops.append(1))
    monkeypatch.setattr(k, 'save', lambda m, state: saved.append(json.loads(json.dumps(state))))
    monkeypatch.setattr(k, 'webhook', lambda m: 'x')

    def fail(*a):
        raise RuntimeError('Discord is down')
    monkeypatch.setattr(k, '_send', fail)
    evening = datetime(2027, 1, 18, 11, 10, tzinfo=timezone.utc).astimezone(push._bangkok())
    with pytest.raises(RuntimeError):
        k._post('th', s, evening)
    monkeypatch.setattr(k, '_send', lambda *a: None)
    assert k._post('th', saved[-1], evening) and pops == [1]


def test_orders_that_are_too_late_do_not_pop_up(monkeypatch):
    pops = []
    monkeypatch.setattr(push, 'orders', lambda m, state: pops.append(1))
    monkeypatch.setattr(k, 'save', lambda m, state: None)
    monkeypatch.setattr(k, 'webhook', lambda m: '')
    k._post('th', thai(buy('KBANK')), datetime(2027, 1, 19, 11, 10, tzinfo=timezone.utc).astimezone(push._bangkok()))
    assert pops == []


def test_the_reminder_comes_only_on_the_day_of_the_orders(monkeypatch):
    out = []
    monkeypatch.setattr(push, 'send', lambda *a, **kw: out.append(a) or {'sent': 1})
    monkeypatch.setattr(k, 'load', lambda m: thai(buy('KBANK')))
    assert 'skipped' in push.remind(datetime(2027, 1, 18, 2, 45, tzinfo=timezone.utc)) and not out
    assert push.remind(datetime(2027, 1, 19, 2, 45, tzinfo=timezone.utc))['orders'] == 1
    assert out[0][0] == '🟢 Today: Buy KBANK'
    monkeypatch.setattr(k, 'load', lambda m: None)
    assert 'skipped' in push.remind()


# ── Web addresses ─────────────────────────────────────────────────────────────
def test_api_and_worker(box):
    from main_app import app
    web, me = TestClient(app), Phone()
    key = web.get('/api/push/key').json()['key']
    assert len(key) == 87 and key == web.get('/api/push/key').json()['key'] and box['saved']['push_keys']['private'] not in web.get('/api/push/key').text
    device = {'endpoint': APPLE, 'expirationTime': None, 'keys': {'p256dh': me.p256dh, 'auth': me.auth}}
    assert web.post('/api/push/on', json=device).json() == {'new': False, 'want': []} and 'push_devices' not in box['saved']      # unknown, and nothing chosen
    assert web.post('/api/push/on', json={**device, 'want': ALL}).json() == {'new': True, 'want': ALL}
    assert web.post('/api/push/on', json={**device, 'want': ['btc']}).json() == {'new': False, 'want': ['btc']}
    assert [web.post('/api/push/on', json={**device, 'want': w}).status_code for w in ([], ['uk'], 'th')] == [422] * 3
    assert web.post('/api/push/on', json={**device, 'endpoint': 'https://evil.com/x'}).status_code == 400
    assert web.post('/api/push/on', json={**device, 'keys': {'p256dh': '<script>', 'auth': 'x'}}).status_code == 422
    assert web.post('/api/push/off', json={'endpoint': APPLE}).status_code == 200 and box['saved']['push_devices'] == {}
    worker = web.get('/sw.js')
    assert worker.headers['content-type'].startswith('text/javascript') and 'showNotification' in worker.text
    for file in ('app.webmanifest', 'icon-192.png', 'icon-512.png', 'badge.png'):
        assert web.get('/static/' + file).status_code == 200
