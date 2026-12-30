"""
app/core/push.py — notifications on phones and computers (Web Push)
====================================================================
A device that turned the bell on gives an address at Apple, Google, Mozilla or Microsoft. A message sent there pops up,
also when the site is closed. Nothing about the person is kept, only that address and its keys.

Two DailyState keys, so there is no schema change:
  push_keys      this site's own signing key, made on first use. It never leaves the server
  push_devices   {address: {'p256dh', 'auth', 'since', 'want': the markets switched on there}}
"""

from __future__ import annotations

import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

# Only the real push services. Without this, anyone could make this server send requests anywhere.
SERVICES = re.compile(r'(fcm\.googleapis\.com|([a-z0-9-]+\.)*push\.apple\.com|([a-z0-9-]+\.)*push\.services\.mozilla\.com|([a-z0-9-]+\.)*notify\.windows\.com)')
MOST = 500                   # devices kept
TOPICS = ('th', 'us', 'au', 'gold', 'btc')   # what a person can switch on
NAMES = 4                    # stocks named per line, the page has them all
HOURS = 12                   # a phone that is off gets the message until then
_lock = threading.Lock()


def _load(key: str) -> dict | None:
    from app.core.news import _load as load      # raises on a database error, so the devices are never wiped by one
    return load(key)


def _save(key: str, value: dict) -> None:
    from app.core.news import _save as save
    save(key, value)


# ── Devices ───────────────────────────────────────────────────────────────────
def _keys() -> dict:
    with _lock:
        keys = _load('push_keys')
        if not keys:
            from cryptography.hazmat.primitives import serialization as s
            from py_vapid import Vapid02, b64urlencode
            v = Vapid02()
            v.generate_keys()
            keys = {'private': b64urlencode(v.private_key.private_numbers().private_value.to_bytes(32, 'big')),
                    'public': b64urlencode(v.public_key.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint))}
            _save('push_keys', keys)
        return keys


def public_key() -> str:
    return _keys()['public']


def add(address: str, p256dh: str, auth: str, want: list[str] | None = None) -> dict:
    """Keep a device and what it wants. Without `want` its earlier choice stays, and an unknown device is not kept.
    A new one gets a first message, so people see that it works."""
    u = urlsplit(address)
    if u.scheme != 'https' or u.port or u.username or not SERVICES.fullmatch(u.hostname or ''):
        raise ValueError('not a push service')
    with _lock:
        devices = _load('push_devices') or {}
        new = address not in devices
        if new and not want:
            return {'new': False, 'want': []}
        if new and len(devices) >= MOST:
            raise OverflowError('too many devices')
        old = devices.get(address, {'since': datetime.now(timezone.utc).date().isoformat()})
        now = {**old, 'p256dh': p256dh, 'auth': auth, 'want': [t for t in TOPICS if t in want] if want else old['want']}
        if now != old:
            devices[address] = now
            _save('push_devices', devices)
    if new:
        send('Notifications are on', 'You get a message when there is something to do.', 'hello', only=address)
    return {'new': new, 'want': now['want']}


def remove(address: str) -> None:
    with _lock:
        devices = _load('push_devices') or {}
        if devices.pop(address, None):
            _save('push_devices', devices)


# ── Sending ───────────────────────────────────────────────────────────────────
def _one(address: str, device: dict, data: str, key: str, site: str) -> str:
    """'sent', 'gone' (turned off on the device) or 'failed'."""
    from pywebpush import WebPushException, webpush
    try:
        webpush({'endpoint': address, 'keys': {'p256dh': device['p256dh'], 'auth': device['auth']}}, data, vapid_private_key=key,
                vapid_claims={'sub': site}, ttl=HOURS * 3600, headers={'Urgency': 'high'}, timeout=10)
        return 'sent'
    except WebPushException as e:
        code = getattr(e.response, 'status_code', None)
        if code in (404, 410):
            return 'gone'
        log.warning('notification refused (%s)', code)
    except Exception as e:           # never the address: it is what reaches that person
        log.warning('notification not sent (%s)', type(e).__name__)
    return 'failed'


def send(title: str, body: str, tag: str, page: str = '/#signal', only: str = '') -> dict:
    """Send to every device that switched this market on: the tag is its code. Never raises: Discord and the orders must not depend on this.
    The same tag replaces the message before."""
    try:
        from output.notifications import get_chart_url
        devices = _load('push_devices') or {}
        devices = {a: d for a, d in devices.items() if (a == only if only else tag in d['want'])}
        if not devices:
            return {'sent': 0}
        key, data = _keys()['private'], json.dumps({'title': title, 'body': body, 'tag': tag, 'url': page}, ensure_ascii=False)
        with ThreadPoolExecutor(8) as pool:
            got = dict(zip(devices, pool.map(lambda x: _one(x[0], x[1], data, key, get_chart_url().rstrip('/')), devices.items())))
        gone = {a for a, r in got.items() if r == 'gone'}
        if gone:
            with _lock:
                now = _load('push_devices') or {}
                _save('push_devices', {a: d for a, d in now.items() if a not in gone})
        return {k: list(got.values()).count(k) for k in ('sent', 'gone', 'failed')}
    except Exception as e:
        log.warning('notifications not sent (%s)', type(e).__name__)
        return {'sent': 0}


# ── Words ─────────────────────────────────────────────────────────────────────
def _names(words: list[str]) -> str:
    return ', '.join(words[:NAMES]) + (f' and {len(words) - NAMES} more' if len(words) > NAMES else '')


def order_message(state: dict, orders: list[dict], fill_from: str, today: bool = False, m: str = 'th') -> tuple[str, str]:
    """(title, text) for the orders: the title says what to do, the text how much and when."""
    from app.core import markets as k
    c, info = k.MARKETS[m], m != 'th'
    opens = k.opens_at(m, fill_from).astimezone(_bangkok())
    note, where = ('\nInformation only', f"{c['name']}: ") if info else ('', '')
    on = f"{opens:%A} {opens.day} {opens:%b}"
    clock = f'{opens:%H:%M} Thai time'
    sells, buys = ([o for o in orders if o['o'] == x] for x in ('SELL', 'BUY'))
    if len(orders) == 1:
        o, name = orders[0], k.code(orders[0]['t'])
        dot, do = ('🔴', f'{where}Sell all {name}') if sells else ('🟢', f'{where}Buy {name}')
        title = f"{dot} {do} {'today' if today else f'on {on}'}"
        if sells:
            result = f"{'−' if o['g'] < 0 else '+'}{abs(o['g']):.0f}%"
            why = f"fell {round(c['trail'] * 100)}% from its high" if o['why'] == 'trail' else 'is no longer among the strongest'
            return title, f"From {clock}. It {why}\nResult: {result}{note}"
        return title, f"Use {k._share(state, o)} of your account, from {clock}\nLast close {c['cur']}{k._price(o['px'])}, {'one of the strongest stocks' if info else 'a new 2-year high'}{note}"
    lines = []
    if sells:
        lines.append(f"🔴 Sell all {_names([k.code(o['t']) for o in sells])}{' first' if buys else ''}")
    if buys:
        lines.append(f"🟢 Buy {_names([f'''{k.code(o['t'])} {k._share(state, o)}''' for o in buys])}")
    lines.append(f"{'The market opens at' if today else 'From'} {clock}{note}")
    count = f'{len(orders)} orders' if info else f'{len(orders)} Thai orders'
    return f'Today: {count}' if today else f'{where}{count} for {on}', '\n'.join(lines)


def orders(m: str, state: dict) -> dict:
    """The message after the check."""
    return send(*order_message(state, state['message']['list'], state['message']['fill_from'], m=m), m)


def late(next_try: str) -> dict:
    at = datetime.fromisoformat(next_try).astimezone(_bangkok()) if next_try else None
    day = '' if at and at.date() == datetime.now(_bangkok()).date() else f'{at:%A} ' if at else ''
    return send("🟠 Don't trade Thailand yet", f"The prices are late\n{f'Next try {day}at {at:%H:%M} Thai time' if at else 'It tries again by itself'}", 'th')


def solved() -> dict:
    return send('Thai prices arrived: no new orders', 'Nothing new to do.', 'th')


def _bangkok():
    import pytz
    return pytz.timezone('Asia/Bangkok')


def changed(name: str, on: bool, why: str, tag: str) -> dict:
    return send(f"{'🟢' if on else '🔴'} {name} changed to {'Buy' if on else 'Sell'}",
                f"{why}\nInformation only, {'you choose the amount' if on else 'the rule sells all of it'}", tag)


def remind(now: datetime | None = None) -> dict:
    """09:45 on the day of the orders: they were sent the evening before, or before a long holiday."""
    from app.core import markets as k
    s, here = k.load('th'), (now or datetime.now(timezone.utc)).astimezone(_bangkok())
    waiting = (s or {}).get('orders')
    if not waiting or k.opens_at('th', waiting['fill_from']).date() != here.date():
        return {'skipped': 'no orders today'}
    return {'orders': len(waiting['list']), **send(*order_message(s, waiting['list'], waiting['fill_from'], today=True), 'th')}
