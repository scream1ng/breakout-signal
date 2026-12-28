"""
app/core/us_strongest.py — "Strongest 20" US paper list (separate from the Thai scanner)
=======================================================================================
Once a month (first Monday, 08:00 BKK): rank S&P 500 members by 12-month gain skipping
the latest month, hold 20, sell a stock when its rank drops past 40, split the sale money
equally between the new names. Kept stocks are not resized. Paper only, whole shares.

Orders are filled on paper at the next US open with COST per side. State lives under one
DailyState key, so there is no schema change. A DB read error raises: treating it as
"no state" would restart the account.
"""

from __future__ import annotations

import copy
import json
import logging
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser

import pandas as pd
import pytz
import requests

log = logging.getLogger(__name__)

STATE_KEY = 'us_strongest20'
START_CASH = 20_000.0
HOLD, KEEP_RANK, COST = 20, 40, 0.0025
CATCH_UP_DAYS = 6   # a missed first Monday can still be made later that week
BENCH = ('SPY', 'SPMO')
NY, BKK = pytz.timezone('America/New_York'), pytz.timezone('Asia/Bangkok')
WIKI = 'https://en.wikipedia.org/wiki/List_of_S%26P_500_companies'


# ── Dates ─────────────────────────────────────────────────────────────────────
def first_monday(y: int, m: int) -> date:
    d = date(y, m, 1)
    return d + timedelta(days=(7 - d.weekday()) % 7)


def next_list_date(state: dict | None, today: date) -> date:
    """The next first Monday that still needs a list."""
    y, m = today.year, today.month
    made = bool(state) and state['months'][-1]['date'][:7] == f'{y}-{m:02d}'
    if made or today > first_monday(y, m):
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return first_monday(y, m)


def next_open_text(now: datetime) -> str:
    """'tonight 9:30 pm' in Bangkok time, allowing for US summer time and Monday holidays."""
    ny = now.astimezone(NY)
    d = ny.date() if (ny.hour, ny.minute) < (9, 30) else ny.date() + timedelta(days=1)
    while d.weekday() > 4 or _is_first_week_holiday(d):
        d += timedelta(days=1)
    o = NY.localize(datetime(d.year, d.month, d.day, 9, 30)).astimezone(BKK)
    day = 'tonight' if o.date() == now.astimezone(BKK).date() else o.strftime('%a')
    return f"{day} {o.strftime('%I:%M').lstrip('0')} {o.strftime('%p').lower()}"


def _is_first_week_holiday(d: date) -> bool:
    """US market holidays that can land on the first Monday."""
    md, monday = (d.month, d.day), d.weekday() == 0
    return md in ((1, 1), (7, 4)) or (monday and (md in ((1, 2), (7, 5)) or (d.month == 9 and d.day <= 7)))


def _last_complete_day(now: datetime) -> date:
    """Newest US date whose close is final."""
    ny = now.astimezone(NY)
    return ny.date() if (ny.hour, ny.minute) >= (16, 30) else ny.date() - timedelta(days=1)


# ── State ─────────────────────────────────────────────────────────────────────
def load() -> dict | None:
    from app.storage.db import SessionLocal
    from app.storage.models import DailyState
    db = SessionLocal()
    try:
        row = db.get(DailyState, STATE_KEY)
        return json.loads(row.state_json) if row else None
    finally:
        db.close()


def save(state: dict) -> None:
    from app.storage.state import save_state
    if not save_state(STATE_KEY, state):
        raise RuntimeError('Strongest 20: could not save the list to the database')


# ── Market data ───────────────────────────────────────────────────────────────
class _Table(HTMLParser):
    """Rows of the page's first table with id 'constituents'."""

    def __init__(self):
        super().__init__()
        self.rows, self._in, self._cell = [], False, None

    def handle_starttag(self, tag, attrs):
        if tag == 'table' and dict(attrs).get('id') == 'constituents':
            self._in = True
        elif self._in and tag == 'tr':
            self.rows.append([])
        elif self._in and tag in ('td', 'th') and self.rows:
            self._cell = []

    def handle_endtag(self, tag):
        if tag == 'table':
            self._in = False
        elif tag in ('td', 'th') and self._cell is not None:
            self.rows[-1].append(''.join(self._cell).strip())
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _constituents() -> list[list[str]]:
    r = requests.get(WIKI, timeout=30, headers={'User-Agent': 'Mozilla/5.0 (strongest-20 paper list)'})
    r.raise_for_status()
    p = _Table()
    p.feed(r.text)
    return [[row[0].replace('.', '-'), *row[1:]] for row in p.rows[1:] if len(row) > 2]


def fetch_members() -> dict[str, str]:
    """{ticker: company name} for today's S&P 500."""
    out = {row[0]: row[1] for row in _constituents()}
    if not 480 <= len(out) <= 520:
        raise RuntimeError(f'S&P 500 list looks wrong: {len(out)} names')
    return out


def _download(tickers: list[str], start: date, adjust: bool) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    out: dict[str, pd.DataFrame] = {}
    for _ in range(2):   # Yahoo drops a few names from big batches; ask once more
        need = [t for t in tickers if t not in out]
        if not need:
            break
        raw = yf.download(need, start=start.isoformat(), auto_adjust=adjust, actions=not adjust,
                          group_by='ticker', progress=False, threads=8)
        have = set(raw.columns.get_level_values(0)) if len(raw) else set()
        for t in need:
            if t in have and len(d := raw[t].dropna(subset=['Close'])):
                d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
                out[t] = d
    return out


def rank(members: list[str], now: datetime) -> tuple[list[str], dict[str, float]]:
    """(tickers strongest first, last close). Same formula as the backtest."""
    last = _last_complete_day(now)
    px = {t: d[d.index <= pd.Timestamp(last)] for t, d in
          _download(sorted(members), last - timedelta(days=400), adjust=True).items()}
    px = {t: d.Close for t, d in px.items() if len(d)}
    if len(px) < 0.95 * len(members):
        raise RuntimeError(f'Yahoo returned prices for only {len(px)} of {len(members)} stocks')
    newest = max(c.index[-1] for c in px.values())
    score = {t: c.iloc[-22] / c.iloc[-253] - 1 for t, c in px.items() if len(c) >= 253 and c.index[-1] == newest}
    return sorted(score, key=lambda t: -score[t]), {t: float(c.iloc[-1]) for t, c in px.items()}


# ── Trend (information only: never changes what is bought or sold) ────────────
SECTORS = {'Information Technology': 'Technology', 'Health Care': 'Health care', 'Consumer Staples': 'Everyday goods',
           'Consumer Discretionary': 'Shopping and leisure', 'Communication Services': 'Media and telecom'}


def fetch_sectors() -> dict[str, str]:
    return {row[0]: SECTORS.get(row[2], row[2]) for row in _constituents()}


def trend(tickers, now: datetime) -> dict[str, list[bool]]:
    """{ticker: [close above SMA50, close above SMA200]}, SPY included."""
    last = _last_complete_day(now)
    out = {}
    for t, d in _download(sorted({*tickers, 'SPY'}), last - timedelta(days=330), adjust=True).items():
        c = d.Close[d.index <= pd.Timestamp(last)]
        if len(c) >= 200:
            out[t] = [bool(c.iloc[-1] > c.tail(n).mean()) for n in (50, 200)]
    return out


def _weak(tr: dict[str, list[bool]]) -> list[str]:
    return sorted(t for t, above in tr.items() if t != 'SPY' and not any(above))


def _market(tr: dict[str, list[bool]]) -> dict | None:
    if 'SPY' not in tr:
        return None
    a50, a200 = tr['SPY']
    if a50 == a200:
        icon, mood, where = ('📈', 'strong', 'above') if a50 else ('📉', 'weak', 'below')
        return {'icon': icon, 'mood': mood, 'text': f'S&P 500 is {where} its SMA50 and SMA200'}
    up, down = ('SMA50', 'SMA200') if a50 else ('SMA200', 'SMA50')
    return {'icon': '📊', 'mood': 'mixed', 'text': f'S&P 500 is above its {up} but below its {down}'}


def _add_info(state: dict, now: datetime) -> None:
    """Add trend marks and company types to the newest list. A failure only leaves them out."""
    m = state['months'][-1]
    sold, kept, bought = [o['t'] for o in m['sell']], m['keep'], [o['t'] for o in m['buy']]
    try:
        tr = trend(kept + bought, now)
        m['weak'], m['market'] = _weak(tr), _market(tr)
    except Exception as e:
        log.warning('Strongest 20: no trend marks this month (%s)', type(e).__name__)
    if not (sold or kept):
        return   # first list: nothing to compare with
    try:
        sec = fetch_sectors()
        old, new = (Counter(sec[t] for t in g if t in sec) for g in (sold + kept, kept + bought))
        m['mix'] = sorted(([k, old[k], new[k]] for k in {*old, *new} if old[k] != new[k]),
                          key=lambda r: (-abs(r[2] - r[1]), r[0]))
    except Exception as e:
        log.warning('Strongest 20: no company types this month (%s)', type(e).__name__)


# ── Paper account ─────────────────────────────────────────────────────────────
def new_state() -> dict:
    return {'cash': START_CASH, 'pos': {}, 'months': [], 'curve': [], 'last': None}


def settle(state: dict, px: dict[str, pd.DataFrame], until: date) -> dict:
    """Fill the waiting orders at the first open, then value the account at every close to `until`.

    `px` is split-adjusted but not dividend-adjusted, with Dividends and Stock Splits columns.
    """
    s = copy.deepcopy(state)
    if not s['months']:
        return s
    m = s['months'][-1]
    after = pd.Timestamp(s['last']) if s['last'] else pd.Timestamp(m['fill_from']) - pd.Timedelta(days=1)
    spy = px['SPY']
    days = [d for d in spy.index if after < d <= pd.Timestamp(until)]
    if not days:
        return s

    def cell(t, d, col, default):
        f = px.get(t)
        v = f[col].get(d) if f is not None and col in f else None
        return default if v is None or v != v else float(v)

    # Yahoo restates old prices for later splits, so move shares to today's basis first.
    def split(t):
        f, r = px.get(t), 1.0
        if f is not None and 'Stock Splits' in f:
            for v in f['Stock Splits'][(f.index > after) & (f.index <= days[-1])]:
                r *= v if v and v == v else 1.0
        return r
    for t, p in s['pos'].items():
        k = split(t)
        p['sh'], p['cost'], p['px'] = p['sh'] * k, p['cost'] / k, p['px'] / k

    for d in days:
        for t, p in s['pos'].items():
            s['cash'] += p['sh'] * cell(t, d, 'Dividends', 0.0)
        if not m['filled'] and d >= pd.Timestamp(m['fill_from']):
            for o in m['sell']:
                p = s['pos'].pop(o['t'])
                got = cell(o['t'], d, 'Open', p['px']) * (1 - COST)
                s['cash'] += p['sh'] * got
                o['g'] = round((got / p['cost'] - 1) * 100, 1)
            for o in m['buy']:
                k = split(o['t'])
                price = cell(o['t'], d, 'Open', o['px'] / k) * (1 + COST)
                sh = min(o['sh'] * k, s['cash'] // price)   # opened higher: buy what the cash covers
                o['sh'], o['usd'] = round(sh / k), round(sh * price)
                if sh > 0:
                    s['cash'] -= sh * price
                    s['pos'][o['t']] = {'sh': sh, 'cost': price, 'px': price, 'date': d.date().isoformat()}
            m['buy'] = [o for o in m['buy'] if o['sh'] > 0]
            m['filled'] = d.date().isoformat()
        for t, p in s['pos'].items():
            p['px'] = cell(t, d, 'Close', p['px'])
        prev = s['curve'][-1] if s['curve'] else None
        point = {'d': d.date().isoformat(),
                 'us': (s['cash'] + sum(p['sh'] * p['px'] for p in s['pos'].values())) / START_CASH}
        for b in BENCH:
            c = px[b]['Adj Close'][:d]
            if prev:
                point[b] = prev[b] * float(c.iloc[-1] / px[b]['Adj Close'][:prev['d']].iloc[-1])
            else:
                point[b] = float(px[b].Close[d] / px[b].Open[d])
        s['curve'].append(point)
        s['last'] = point['d']
    return s


def plan(state: dict, ranked: list[str], close: dict[str, float], names: dict[str, str],
         today: date, fill_from: date) -> dict:
    """Add this month's order list. Share counts are based on the last close."""
    s = copy.deepcopy(state)
    pos, rk = {t: p['sh'] for t, p in s['pos'].items()}, {t: i + 1 for i, t in enumerate(ranked)}
    sell = [t for t in pos if rk.get(t, 999) > KEEP_RANK]
    keep = sorted((t for t in pos if t not in sell), key=rk.get)
    price = lambda t: close.get(t) or s['pos'][t]['px']
    cash = s['cash'] + sum(pos[t] * price(t) * (1 - COST) for t in sell)
    new = [t for t in ranked[:KEEP_RANK] if t not in pos][:HOLD - len(keep)]
    buy, skip = [], []
    for j, t in enumerate(new):
        p = close[t] * (1 + COST)
        sh = int(cash / (len(new) - j) // p)
        if sh < 1:
            skip.append(t)
            continue
        cash -= sh * p
        buy.append({'t': t, 'rank': rk[t], 'sh': sh, 'usd': round(sh * p), 'px': close[t]})
    last = s['curve'][-1] if s['curve'] else {}
    s['months'].append({
        'date': today.isoformat(), 'fill_from': fill_from.isoformat(), 'filled': None, 'sent': False,
        'sell': [{'t': t, 'rank': rk.get(t), 'sh': round(pos[t]),
                  'g': round((price(t) * (1 - COST) / s['pos'][t]['cost'] - 1) * 100, 1)} for t in sell],
        'buy': buy, 'keep': keep, 'skip': skip,
        'from': {k: last.get(k, 1.0) for k in ('us', *BENCH)},
        'ranks': {t: rk[t] for t in keep + [b['t'] for b in buy]},
    })
    s['names'] = {**s.get('names', {}), **{t: names[t] for t in sell + keep + new if t in names}}
    return s


def _refresh(state: dict, now: datetime) -> dict:
    """Settle up to the last finished US session."""
    if not state['months']:
        return state
    until, m = _last_complete_day(now), state['months'][-1]
    start = date.fromisoformat(state['last'] or m['fill_from'])
    if until <= start and state['last']:
        return state
    tickers = sorted({*state['pos'], *(b['t'] for b in m['buy']), *BENCH})
    px = _download(tickers, start - timedelta(days=7), adjust=False)
    if any(b not in px for b in BENCH):
        raise RuntimeError('Yahoo returned no prices for SPY or SPMO')
    lost = [t for t in tickers if t not in px]
    if len(lost) > 2:   # one or two can be real delistings; more is a bad download
        raise RuntimeError(f'Yahoo returned no prices for {", ".join(lost)}')
    return settle(state, px, until)


# ── Discord ───────────────────────────────────────────────────────────────────
def _pct(x: float) -> str:
    return f"{'+' if x >= 0 else '−'}{abs(x):.1f}%"


def _shares(n) -> str:
    return f'{n:,} share' + ('' if n == 1 else 's')


def month_result(state: dict, i: int) -> dict:
    a = state['months'][i]['from']
    b = state['months'][i + 1]['from'] if i + 1 < len(state['months']) else (state['curve'] or [a])[-1]
    return {k: round((b[k] / a[k] - 1) * 100, 1) for k in ('us', *BENCH)}


def build_embed(state: dict, now: datetime) -> dict:
    from output.notifications import DISCORD_COLOR_EOD, get_chart_url
    m, first = state['months'][-1], len(state['months']) == 1
    weak, mk = set(m.get('weak') or []), m.get('market')
    mark = lambda t: '\u00a0❗' if t in weak else ''   # no-break space keeps the mark beside its stock
    out = [f"{mk['icon']} **Market is {mk['mood']}**\n{mk['text']}"] if mk else []
    if first:
        out.append(f'**First list. Start with ${START_CASH:,.0f} on paper.**')
    if m['sell']:
        out.append(f"**SELL {len(m['sell'])} · fell out of the top {KEEP_RANK}**\n" + '\n'.join(
            f"🔴 **{o['t']}** all {_shares(o['sh'])} · {_pct(o['g'])}" for o in m['sell']))
    if m['buy']:
        out.append(f"**BUY {len(m['buy'])}**\n" + '\n'.join(
            f"🟢 **{o['t']}** {_shares(o['sh'])} · about ${o['usd']:,}{mark(o['t'])}" for o in m['buy']))
    if not m['sell'] and not m['buy']:
        out.append('**Nothing to buy or sell this month**')
    if m['keep']:
        out.append(f"**KEEP {len(m['keep'])}**\n" + ' · '.join(t + mark(t) for t in sorted(m['keep'], key=weak.__contains__)))
    if weak:
        out[-1] += '\n❗ price is below its SMA50 and SMA200'
    if m['skip']:
        out.append(f"Skipped {', '.join(m['skip'])}: one share costs too much")
    if m.get('mix'):
        out.append('**What changed**\n' + ' · '.join(f'{k} {a} → {b}' for k, a, b in m['mix']))
    if not first:
        r = month_result(state, len(state['months']) - 2)
        out.append(f"**Last month**\n{_pct(r['us'])} · S&P 500 {_pct(r['SPY'])} · SPMO {_pct(r['SPMO'])}")
    out.append(f'🔗 [Open the page]({get_chart_url()}?tab=us)')
    month = date.fromisoformat(m['date']).strftime('%B %Y')
    return {
        'color': DISCORD_COLOR_EOD,
        'author': {'name': f"▲ {month} · {len(m['sell'])} sell · {len(m['buy'])} buy"},
        'description': '\n\n'.join(out),
        'footer': {'text': f'Paper only · US opens {next_open_text(now)}'},
    }


def _webhook() -> str:
    from app.config import DISCORD_WEBHOOK_STRONGEST as url
    if not url:
        raise RuntimeError('DISCORD_WEBHOOK_STRONGEST is not set, so nothing was sent')
    return url


def _send(embed: dict) -> None:
    from output.notifications import _persist_notification_event
    url = _webhook()
    try:
        r = requests.post(url, json={'username': 'Strongest 20', 'embeds': [embed]}, timeout=10)
        error = None if r.status_code in (200, 204) else f'Discord answered {r.status_code}'
    except requests.RequestException as e:
        error = type(e).__name__   # never str(e): it contains the webhook link
    _persist_notification_event('discord', 'strongest20', 'Strongest 20', embed, error is None, error)
    if error:
        raise RuntimeError(f'Strongest 20 message not sent: {error}')


# ── Entry points ──────────────────────────────────────────────────────────────
def run_month(job_context: dict | None = None, now: datetime | None = None) -> dict:
    """Make and send this month's list. Safe to call again: it never makes a second list."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(BKK).date()
    state = load() or new_state()
    done = bool(state['months']) and state['months'][-1]['date'][:7] == today.isoformat()[:7]
    if not done:
        if not 0 <= (today - first_monday(today.year, today.month)).days <= CATCH_UP_DAYS:
            return {'skipped': 'not the first Monday, or the week after it'}
        try:
            members = fetch_members()
        except Exception:
            members = state.get('members')   # last month's list is close enough
            if not members:
                raise
        state = _refresh(state, now)
        ranked, close = rank(list(members), now)
        lost = [t for t in state['pos'] if t in members and t not in close]
        if lost:
            raise RuntimeError(f'No price for {", ".join(lost)}; not guessing a sell')
        ny = now.astimezone(NY)
        fill_from = ny.date() + timedelta(days=(ny.hour, ny.minute) >= (9, 30))
        state = plan(state, ranked, close, members, today, fill_from)
        state['members'] = members
        _add_info(state, now)
        save(state)
    m = state['months'][-1]
    if not m['sent']:
        _send(build_embed(state, now))
        m['sent'] = True
        save(state)
    _cache.clear()
    return {'stocks_scanned': len(state.get('members', {})), 'signals_found': len(m['buy']), 'new_list': not done}


def send_test(now: datetime | None = None) -> None:
    """Post today's list marked TEST. Saves nothing and does not start the account."""
    _webhook()   # fail now rather than after ranking 500 stocks
    now = now or datetime.now(timezone.utc)
    members = fetch_members()
    ranked, close = rank(list(members), now)
    today = now.astimezone(BKK).date()
    state = plan(new_state(), ranked, close, members, today, today)
    _add_info(state, now)
    embed = build_embed(state, now)
    embed['author']['name'] = 'TEST · ' + embed['author']['name']
    embed['footer']['text'] = 'Test only, nothing was saved or bought'
    _send(embed)


_cache: dict = {}
_TTL = 1800


def view(now: datetime | None = None) -> dict:
    """Everything the page shows. Prices are refreshed at most every 30 minutes; nothing is saved."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(BKK).date()
    hit = _cache.get('view')
    if hit and time.time() - hit[0] < _TTL:
        return hit[1]
    state = load()
    out = {'started': bool(state), 'next_list': next_list_date(state, today).isoformat(), 'start_cash': START_CASH}
    if state:
        warning = None
        try:
            state = _refresh(state, now)
        except Exception as e:
            warning = f'Latest prices not available ({type(e).__name__}). Showing the last saved values.'
        curve, peak, drop = state['curve'], 1.0, 0.0
        for p in curve:
            peak = max(peak, p['us'])
            drop = max(drop, 1 - p['us'] / peak)
        ranks, names, last = state['months'][-1]['ranks'], state.get('names', {}), (curve or [{}])[-1]
        out.update({
            'warning': warning, 'as_of': state['last'], 'names': names,
            'value': round(last.get('us', 1) * START_CASH),
            'total': {k: round((last.get(k, 1) - 1) * 100, 1) for k in ('us', *BENCH)},
            'drop': round(drop * 100, 1),
            'curve': curve,
            'months': [{**{k: v for k, v in m.items() if k not in ('from', 'ranks', 'sent', 'weak', 'market', 'mix')},
                        'ret': month_result(state, i)} for i, m in enumerate(state['months'])],
            'stocks': sorted(({'t': t, 'rank': ranks.get(t), 'sh': round(p['sh'], 2), 'cost': round(p['cost'], 2),
                               'value': round(p['sh'] * p['px']), 'g': round((p['px'] / p['cost'] - 1) * 100, 1)}
                              for t, p in state['pos'].items()), key=lambda r: r['rank'] or 999),
        })
        if warning:
            return out
    _cache['view'] = (time.time(), out)
    return out


def current_ranks(now: datetime | None = None) -> dict:
    """Today's rank and trend marks of the held stocks. Slow (downloads all members), so kept for one US session."""
    now = now or datetime.now(timezone.utc)
    day = _last_complete_day(now).isoformat()
    hit = _cache.get('ranks')
    if hit and hit[0] == day:
        return hit[1]
    state = load()
    if not state or not state.get('members'):
        return {'ranks': {}}
    ranked, _ = rank(list(state['members']), now)
    rk = {t: i + 1 for i, t in enumerate(ranked)}
    held = {*state['pos'], *state['months'][-1]['ranks']}
    out = {'ranks': {t: rk[t] for t in held if t in rk}, 'as_of': day}
    try:
        tr = trend(list(state['pos']), now)
        out.update(weak=_weak(tr), market=_market(tr))
    except Exception as e:
        log.warning('Strongest 20: no trend marks on the page (%s)', type(e).__name__)
    _cache['ranks'] = (day, out)
    return out
