"""
app/core/dividend.py — "Dividend 20" Thai paper list (separate from the breakout scanner)
=========================================================================================
List, made from month-end prices: the 100 most-traded SET/mai stocks -> the 50 highest
12-month dividend yields -> the 20 calmest (lowest daily movement over 252 days).

A stock is reviewed only on its own XD date. Still on the list: keep it. Otherwise sell at
that day's open and buy the calmest listed stock not held. No purchase takes a stock above
1/20 of the account; spare cash tops up the smallest listed holdings when a swap happens.

Paper only: 100-share lots, COST per side, dividends less 10% tax and counted on the XD date.
Before a sell, TradingView and Yahoo must agree on the XD date. State lives under one
DailyState key, so there is no schema change. A DB read error raises: treating it as
"no state" would restart the account.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests

from app.core.us_strongest import BKK, _download

log = logging.getLogger(__name__)

STATE_KEY = 'dividend20'
START = date(2027, 1, 4)
START_CASH = 1_000_000.0
HOLD, COST, TAX, LOT, TOP_UP_MIN = 20, 0.004, 0.10, 100, 5_000
LIQUID, HIGH_YIELD = 100, 50
XD_LATE_DAYS = 10       # a missed XD date can still be acted on this much later
NO_DIVIDEND_DAYS = 400  # no XD date for this long: review the stock anyway
BENCH = ('1DIV', 'TDEX')
TV = 'https://scanner.tradingview.com/thailand/scan'
DAY = pd.Timedelta(days=1)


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
        raise RuntimeError('Dividend 20: could not save the account to the database')


def new_state() -> dict:
    return {'cash': START_CASH, 'pos': {}, 'events': [], 'curve': [], 'last': None, 'paid': [], 'xd': {},
            'list': None, 'names': {}, 'next': {}, 'info': {}, 'warned': [], 'unsure': [], 'checked': None}


# ── Market data ───────────────────────────────────────────────────────────────
def _tv(columns: list[str], **query) -> list[dict]:
    r = requests.post(TV, json={'columns': columns, 'range': [0, 3000], **query}, timeout=30)
    r.raise_for_status()
    return [dict(zip(columns, x['d'])) for x in r.json().get('data', [])]


def prices(tickers, start: date) -> dict[str, pd.DataFrame]:
    """Split-adjusted prices with Dividends and Stock Splits columns, keyed without '.BK'."""
    return {t[:-3]: d for t, d in _download([f'{t}.BK' for t in sorted(set(tickers))], start, adjust=False).items()}


def _day(ts) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(BKK).date().isoformat() if ts else None


def fetch_xd(tickers) -> dict[str, list]:
    """{ticker: [[XD date, baht a share], ...]} from TradingView: the latest and the next one."""
    out = {}
    for r in _tv(['name', 'dividend_ex_date_recent', 'dividend_amount_recent',
                  'dividend_ex_date_upcoming', 'dividend_amount_upcoming'],
                 symbols={'tickers': [f'SET:{t}' for t in sorted(tickers)]}):
        out[r['name']] = [[_day(r[f'dividend_ex_date_{k}']), r[f'dividend_amount_{k}']]
                          for k in ('recent', 'upcoming') if r[f'dividend_ex_date_{k}']]
    return out


def fetch_yahoo_xd(ticker: str) -> str | None:
    """Yahoo's latest announced XD date."""
    import yfinance as yf
    d = (yf.Ticker(f'{ticker}.BK').calendar or {}).get('Ex-Dividend Date')
    return d.isoformat() if d else None


def dividends(frame: pd.DataFrame | None) -> pd.Series:
    """Dividends paid. Yahoo sometimes repeats one a few days later; the repeat is dropped."""
    if frame is None or 'Dividends' not in frame:
        return pd.Series(dtype=float)
    d, keep = frame['Dividends'], []
    d = d[d > 0]
    for i in range(len(d)):
        if not (keep and (d.index[i] - d.index[keep[-1]]).days <= 10 and abs(d.iloc[i] / d.iloc[keep[-1]] - 1) < 0.02):
            keep.append(i)
    return d.iloc[keep]


def short_name(name: str) -> str:
    return re.sub(r',?\s*(Public|PCL|Plc)\b.*$', '', name, flags=re.I).strip() or name


# ── The list ──────────────────────────────────────────────────────────────────
def pick(px: dict[str, pd.DataFrame], at: pd.Timestamp) -> list[str]:
    """The calm 20 at the close of `at`, calmest first. Same rule as the backtest."""
    cal = px['TDEX'].index[px['TDEX'].index <= at]
    rows = []
    for t, f in px.items():
        f = f[f.index <= at]
        f = f[f.Close > 0]
        if t in BENCH or len(f) < 252 or f.index[-1] < cal[-5]:
            continue
        close = f.Close.reindex(cal).ffill()
        div = dividends(f)
        ret = (close + div.reindex(cal).fillna(0)) / close.shift(1) - 1
        turnover = (f.Close * f.Volume).reindex(cal).fillna(0).tail(60).median()
        if turnover < 5e6 or close.iloc[-1] < 0.5 or ret.tail(252).abs().max() > 0.35:   # over 35% a day: bad price data
            continue
        rows.append((t, turnover, div[div.index > at - pd.Timedelta(days=365)].sum() / close.iloc[-1], ret.tail(252).std()))
    rows = sorted(rows, key=lambda r: -r[1])[:LIQUID]
    rows = sorted(rows, key=lambda r: -r[2])[:HIGH_YIELD]
    return [r[0] for r in sorted(rows, key=lambda r: r[3])[:HOLD]]


def make_list(today: date, held=()) -> tuple[dict, dict[str, str]]:
    """(list from the last trading day of the previous month, company names)."""
    stocks = {r['name']: r for r in _tv(['name', 'description', 'close', 'average_volume_60d_calc'],
                                        filter=[{'left': 'type', 'operation': 'equal', 'right': 'stock'}])
              if '.' not in r['name'] and '-' not in r['name']}
    want = [t for t, r in stocks.items() if (r['close'] or 0) * (r['average_volume_60d_calc'] or 0) >= 2e6]
    if len(want) < LIQUID:
        raise RuntimeError(f'TradingView returned only {len(want)} traded stocks')
    px = prices([*want, *BENCH], today - timedelta(days=460))
    if 'TDEX' not in px or len(px) < 0.9 * len(want):
        raise RuntimeError(f'Yahoo returned prices for only {len(px)} of {len(want)} stocks')
    lost = [t for t in held if t in want and t not in px]
    if lost:
        raise RuntimeError(f"No prices for {', '.join(lost)}; not guessing a sell")
    days = px['TDEX'].index
    at = days[days < pd.Timestamp(today.replace(day=1))][-1]
    top = pick(px, at)
    if len(top) < HOLD:
        raise RuntimeError(f'Only {len(top)} stocks qualified for the list')
    return {'month': today.isoformat()[:7], 'at': at.date().isoformat(), 'tickers': top}, \
           {t: short_name(r['description'] or t) for t, r in stocks.items()}


# ── Paper account ─────────────────────────────────────────────────────────────
def _paid(state: dict, t: str, d: pd.Timestamp, amount: float) -> bool:
    """Same date, or the same amount again within 10 days."""
    return any(p[0] == t and (pd.Timestamp(p[1]) == d or (abs((pd.Timestamp(p[1]) - d).days) <= 10
                                                          and abs(p[2] / amount - 1) < 0.02)) for p in state['paid'])


def settle(state: dict, px: dict[str, pd.DataFrame], until: date) -> dict:
    """Credit dividends, fill waiting orders at the open, value the account at every close to `until`."""
    s = copy.deepcopy(state)
    if not s['events']:
        return s
    e = s['events'][-1]
    after = pd.Timestamp(s['last']) if s['last'] else pd.Timestamp(e['date']) - DAY
    days = [d for d in px['TDEX'].index if after < d <= pd.Timestamp(until)]
    if not days:
        return s

    def cell(t, d, col, default):
        f = px.get(t)
        v = f[col].get(d) if f is not None and col in f else None
        return float(v) if v is not None and v > 0 else default   # Yahoo has some empty and zero prices

    # Yahoo restates old prices for later splits, so move shares to today's basis first.
    def split(t):
        f, r = px.get(t), 1.0
        if f is not None and 'Stock Splits' in f:
            for v in f['Stock Splits'][(f.index > after) & (f.index <= days[-1])]:
                r *= v if v and v == v else 1.0
        return r
    ks = {t: split(t) for t in {*s['pos'], *(o['t'] for o in e['buy'])}}
    for t, p in s['pos'].items():
        p['sh'], p['cost'], p['px'] = p['sh'] * ks[t], p['cost'] / ks[t], p['px'] / ks[t]

    paid = {t: dividends(px.get(t)) for t in {*s['pos'], *(o['t'] for o in e['buy']), *BENCH}}
    for d in days:
        for t, p in s['pos'].items():
            # Yahoo can be a few days late, so look back; the confirmed XD date covers a stock sold today.
            due = [(x, float(v)) for x, v in paid[t].items() if d - 20 * DAY < x <= d]
            if t in s['xd']:
                x, v = s['xd'][t]
                due.append((pd.Timestamp(x), v / ks[t]))
            for x, v in due:
                if pd.Timestamp(p['date']) < x <= d and not _paid(s, t, x, v):
                    got = p['sh'] * v * (1 - TAX)
                    s['cash'] += got
                    p['got'] += got
                    s['paid'].append([t, x.date().isoformat(), v, round(got)])
        if not e['filled'] and d >= pd.Timestamp(e['date']):
            for o in e['sell']:
                p = s['pos'].pop(o['t'])
                price = cell(o['t'], d, 'Open', p['px']) * (1 - COST)
                s['cash'] += p['sh'] * price
                o['sh'], o['profit'] = round(p['sh']), round(p['sh'] * (price - p['cost']) + p['got'])
            for o in e['buy']:
                t, k = o['t'], ks[o['t']]
                price = cell(t, d, 'Open', o['px'] / k) * (1 + COST)
                sh = min(o['sh'] * k, s['cash'] // (price * LOT) * LOT)   # opened higher: buy what the cash covers
                o['sh'], o['thb'] = round(sh), round(sh * price)
                if sh > 0:
                    s['cash'] -= sh * price
                    p = s['pos'].setdefault(t, {'sh': 0, 'cost': 0.0, 'px': price, 'date': d.date().isoformat(),
                                                'seen': d.date().isoformat(), 'got': 0.0})
                    p['cost'] = (p['cost'] * p['sh'] + sh * price) / (p['sh'] + sh)
                    p['sh'] += sh
            e['buy'] = [o for o in e['buy'] if o['sh'] > 0]
            e['filled'] = d.date().isoformat()
        for t, p in s['pos'].items():
            p['px'] = cell(t, d, 'Close', p['px'])
        point = {'d': d.date().isoformat(),
                 'us': (s['cash'] + sum(p['sh'] * p['px'] for p in s['pos'].values())) / START_CASH}
        for b in BENCH:
            close, prev, div = px[b].Close[px[b].Close > 0], s['curve'][-1] if s['curve'] else None, 0.0
            now = float(close[:d].iloc[-1])
            was = float(close[:prev['d']].iloc[-1]) if prev else cell(b, d, 'Open', now)
            for x, v in paid[b].items():   # same look-back as the stocks
                if d - 20 * DAY < x <= d and x > pd.Timestamp(s['curve'][0]['d'] if prev else d) and not _paid(s, b, x, float(v)):
                    div += float(v)
                    s['paid'].append([b, x.date().isoformat(), float(v), 0])
            point[b] = (prev[b] if prev else 1.0) * (now + div * (1 - TAX)) / was
        s['curve'].append(point)
        s['last'] = point['d']
    s['xd'] = {t: v for t, v in s['xd'].items() if t in s['pos']}
    s['paid'] = s['paid'][-400:]
    return s


def plan(state: dict, sells: list[dict], close: dict[str, float], today: date) -> dict:
    """Add an order list: sell `sells`, fill the empty places, top up with what is left."""
    s = copy.deepcopy(state)
    pos, top = s['pos'], s['list']['tickers']
    out = {o['t'] for o in sells}
    price = lambda t: close.get(t) or pos[t]['px']
    cash = s['cash']
    for o in sells:
        p, div = pos[o['t']], o['div'] or 0.0
        if o['xd'] == today.isoformat():
            o['cash'] = round(p['sh'] * div * (1 - TAX))
            got, at = p['got'] + o['cash'], price(o['t']) - div      # opens lower by about the dividend
            cash += o['cash']
        else:
            o['cash'], got, at = 0, p['got'], price(o['t'])
        cash += p['sh'] * at * (1 - COST)
        o['sh'], o['profit'] = round(p['sh']), round(p['sh'] * (at * (1 - COST) - p['cost']) + got)
    held = {t: p['sh'] * price(t) for t, p in pos.items() if t not in out}
    slot = (cash + sum(held.values())) / HOLD
    new = [t for t in top if t not in pos and t in close][:HOLD - len(held)]
    buy = []

    def add(t, budget, more):
        nonlocal cash
        cost = close[t] * (1 + COST)
        sh = int(min(budget, cash) // (cost * LOT)) * LOT
        if sh > 0:
            cash -= sh * cost
            buy.append({'t': t, 'sh': sh, 'thb': round(sh * cost), 'px': close[t], 'more': more})

    for j, t in enumerate(new):
        add(t, min(cash / (len(new) - j), slot), False)
    if sells:
        for t in sorted((t for t in held if t in top and t in close), key=held.get):
            if min(cash, slot - held[t]) > TOP_UP_MIN:
                add(t, slot - held[t], True)
    s['events'].append({'date': today.isoformat(), 'filled': None, 'sent': False, 'first': not pos,
                        'sell': sells, 'buy': buy, 'keep': len(held) - sum(o['more'] for o in buy)})
    return s


# ── XD dates ──────────────────────────────────────────────────────────────────
def review(state: dict, tv: dict[str, list], hist: dict[str, pd.Series], today: date) -> tuple[list[dict], list[dict]]:
    """(stocks to sell now, stocks whose XD date the two sources disagree on). Updates `state`."""
    now, top, sells, unsure = today.isoformat(), set(state['list']['tickers']), [], []
    oldest = (today - timedelta(days=XD_LATE_DAYS)).isoformat()
    for t, p in state['pos'].items():
        due = lambda d: d and max(p['seen'], oldest) < d <= now
        dates = {d: a for d, a in tv.get(t, [])}
        here = max((d for d in dates if due(d)), default=None)
        if t in top:
            p['seen'] = here or p['seen']
            continue
        yahoo = {d.date().isoformat() for d in hist.get(t, pd.Series(dtype=float)).index}
        try:
            yahoo.add(fetch_yahoo_xd(t))
        except Exception as e:
            log.warning('Dividend 20: no Yahoo date for %s (%s)', t, type(e).__name__)
        there = max((d for d in yahoo if due(d)), default=None)
        if here and here in yahoo and dates[here]:
            sells.append({'t': t, 'xd': here, 'div': dates[here]})
            state['xd'][t] = [here, dates[here]]
        elif here or there:
            # Show each source's nearest date, not only a date that is already due.
            near = lambda ds: min((d for d in ds if d and d > oldest), default=None)
            unsure.append({'t': t, 'tv': here or near(dates), 'yahoo': there or near(yahoo)})
        elif (today - date.fromisoformat(p['seen'])).days >= NO_DIVIDEND_DAYS:
            sells.append({'t': t, 'xd': None, 'div': None})
    return sells, unsure


def _add_info(state: dict, tv: dict[str, list], hist: dict[str, pd.Series], close: dict[str, float], today: date) -> None:
    """Next XD date, yearly dividend and the one-time-dividend mark for the page."""
    at = pd.Timestamp(today)
    state['next'], state['info'] = {}, {}
    for t in {*state['pos'], *(o['t'] for e in state['events'][-1:] for o in e['buy'])}:
        ahead = [d for d, _ in tv.get(t, []) if d >= today.isoformat()]
        d = hist.get(t, pd.Series(dtype=float))
        year = d[d.index > at - 365 * DAY]
        guess = [x + 364 * DAY for x in year.index if x + 364 * DAY > at]
        if ahead or guess:
            state['next'][t] = [min(ahead), True] if ahead else [min(guess).date().isoformat(), False]
        before = d[(d.index > at - 1095 * DAY) & (d.index <= at - 365 * DAY)]
        state['info'][t] = {'y': round(year.sum() / close[t] * 100, 1) if t in close else None,
                            'big': bool(len(year) and len(before) and year.max() >= 2 * before.max())}


# ── Discord ───────────────────────────────────────────────────────────────────
def _baht(x: float) -> str:
    return f"{'+' if x >= 0 else '−'}฿{abs(x):,.0f}"


def _long(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f'{d.day} {d:%B %Y}'


def build_embed(state: dict) -> dict:
    from output.notifications import DISCORD_COLOR_EOD, get_chart_url
    e, out = state['events'][-1], []
    if e['first']:
        out.append(f'**First list. Start with ฿{START_CASH:,.0f} on paper.**')
    if e['sell']:
        why = 'XD today' if all(o['xd'] == e['date'] for o in e['sell']) else 'XD date passed'
        lines = []
        for o in e['sell']:
            lines.append(f"🔴 **{o['t']}** all {o['sh']:,} shares · about {_baht(o['profit'])}")
            if o['cash']:
                lines.append(f"💰 Dividend ฿{o['div']:g} a share · ฿{o['cash']:,} after tax")
        out.append(f"**SELL {len(e['sell'])} · {why}, no longer in the calm 20**\n" + '\n'.join(lines))
    if e['buy']:
        out.append(f"**BUY {len(e['buy'])}**\n" + '\n'.join(
            f"🟢 **{o['t']}** {o['sh']:,} shares{' more' if o['more'] else ''} · about ฿{o['thb']:,}" for o in e['buy']))
    if e['keep']:
        out.append(f"**KEEP the other {e['keep']}**")
    out.append(f'🔗 [Open the page]({get_chart_url()}?tab=dividend)')
    return {
        'color': DISCORD_COLOR_EOD,
        'author': {'name': f"▲ {_long(e['date'])} · {len(e['sell'])} sell · {len(e['buy'])} buy"},
        'description': '\n\n'.join(out),
        'footer': {'text': 'Paper only · SET opens 10:00 am today'},
    }


def build_warning(unsure: list[dict]) -> dict:
    say = lambda d: f'XD {_long(d)}' if d else 'no XD date'
    return {
        'color': 0xE0A72B,
        'author': {'name': f"⚠️ Check this date · {', '.join(u['t'] for u in unsure)}"},
        'description': '\n\n'.join(f"**{u['t']}**\nTradingView says {say(u['tv'])}\nYahoo says {say(u['yahoo'])}"
                                   for u in unsure) + '\n\nNo sell until they agree.',
        'footer': {'text': 'Paper only'},
    }


def _webhook() -> str:
    from app.config import DISCORD_WEBHOOK_DIVIDEND as url
    if not url:
        raise RuntimeError('DISCORD_WEBHOOK_DIVIDEND is not set, so nothing was sent')
    return url


def _send(embed: dict) -> None:
    from output.notifications import _persist_notification_event
    url = _webhook()
    try:
        r = requests.post(url, json={'username': 'Dividend 20', 'embeds': [embed]}, timeout=10)
        error = None if r.status_code in (200, 204) else f'Discord answered {r.status_code}'
    except requests.RequestException as e:
        error = type(e).__name__   # never str(e): it contains the webhook link
    _persist_notification_event('discord', 'dividend20', 'Dividend 20', embed, error is None, error)
    if error:
        raise RuntimeError(f'Dividend 20 message not sent: {error}')


# ── Entry points ──────────────────────────────────────────────────────────────
def _closed_day(now: datetime) -> date:
    """Newest Thai date whose close is final."""
    t = now.astimezone(BKK)
    return t.date() if t.hour >= 18 else t.date() - timedelta(days=1)


def _need(px: dict, tickers) -> None:
    lost = sorted(t for t in tickers if t not in px)
    if any(b in lost for b in BENCH) or len(lost) > 2:   # one or two can be real delistings; more is a bad download
        raise RuntimeError(f"Yahoo returned no prices for {', '.join(lost)}")


def run_day(job_context: dict | None = None, now: datetime | None = None) -> dict:
    """Every weekday morning. Safe to call again: it never makes a second order list for a day."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(BKK).date()
    if today < START or today.weekday() > 4:
        return {'skipped': f'starts {START.isoformat()}, weekdays only'}
    state = load() or new_state()
    if state['checked'] != today.isoformat():
        fresh = not state['list'] or state['list']['month'] != today.isoformat()[:7]
        if fresh:
            state['list'], names = make_list(today, state['pos'])
            state['names'] = {t: names.get(t, state['names'].get(t, t)) for t in {*state['pos'], *state['list']['tickers']}}
        waiting = [o['t'] for o in state['events'][-1]['buy']] if state['events'] else []
        want = {*state['pos'], *waiting, *state['list']['tickers'], *BENCH}
        px = prices(want, today - timedelta(days=1130))
        _need(px, want)
        until = _closed_day(now)
        state = settle(state, px, min(until, today - timedelta(days=1)))
        hist = {t: dividends(f) for t, f in px.items()}
        close = {t: float(f.Close[(f.index <= pd.Timestamp(until)) & (f.Close > 0)].iloc[-1]) for t, f in px.items()}
        tv = fetch_xd({*state['pos'], *state['list']['tickers']})
        idle = not state['events'] or state['events'][-1]['filled']   # never stack orders on unfilled ones
        sells, state['unsure'] = review(state, tv, hist, today) if idle else ([], state['unsure'])
        if idle and (sells or not state['pos'] or (fresh and len(state['pos']) < HOLD)):
            state = plan(state, sells, close, today)
            e = state['events'][-1]
            if not e['sell'] and not e['buy']:
                state['events'].pop()
        _add_info(state, tv, hist, close, today)
        state['checked'] = today.isoformat()
        save(state)
        _cache.clear()
    e = state['events'][-1] if state['events'] else None
    if e and not e['sent']:
        _send(build_embed(state))
        e['sent'] = True
        save(state)
    # One warning for each pair of dates, not one every morning.
    news = [u for u in state['unsure'] if u not in state['warned']]
    if news:
        _send(build_warning(news))
        state['warned'] = (state['warned'] + news)[-40:]
        save(state)
    made = bool(e) and e['date'] == today.isoformat()
    return {'stocks_scanned': len(state['pos']), 'signals_found': len(e['sell']) + len(e['buy']) if made else 0}


def send_test(now: datetime | None = None) -> None:
    """Post today's first list marked TEST. Saves nothing and does not start the account."""
    _webhook()   # fail now rather than after downloading prices
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(BKK).date()
    state = new_state()
    state['list'], _ = make_list(today)
    px = prices([*state['list']['tickers'], *BENCH], today - timedelta(days=14))
    state = plan(state, [], {t: float(f.Close[f.Close > 0].iloc[-1]) for t, f in px.items()}, today)
    embed = build_embed(state)
    embed['author']['name'] = 'TEST · ' + embed['author']['name']
    embed['footer']['text'] = 'Test only, nothing was saved or bought'
    _send(embed)


_cache: dict = {}
_TTL = 1800


def view(now: datetime | None = None) -> dict:
    """Everything the page shows. Prices are refreshed at most every 30 minutes; nothing is saved."""
    now = now or datetime.now(timezone.utc)
    hit = _cache.get('view')
    if hit and time.time() - hit[0] < _TTL:
        return hit[1]
    state = load()
    out = {'started': bool(state and state['events']), 'start': START.isoformat(), 'start_cash': START_CASH}
    if out['started']:
        warning, until = None, _closed_day(now)
        since = date.fromisoformat(state['last'] or state['events'][-1]['date'])
        try:
            if until > since or (until == since and not state['last']):
                want = {*state['pos'], *(o['t'] for o in state['events'][-1]['buy']), *BENCH}
                px = prices(want, since - timedelta(days=30))
                _need(px, want)
                state = settle(state, px, until)
        except Exception as e:
            warning = f'Latest prices not available ({type(e).__name__}). Showing the last saved values.'
        last, top, e = (state['curve'] or [{}])[-1], state['list']['tickers'], state['events'][-1]
        far = lambda t: state['next'].get(t, ['9999'])[0]
        out.update({
            'warning': warning, 'as_of': state['last'], 'names': state['names'], 'unsure': state['unsure'],
            'value': round(last.get('us', 1) * START_CASH),
            'total': {k: round((last.get(k, 1) - 1) * 100, 1) for k in ('us', *BENCH)},
            'dividends': sum(p[3] for p in state['paid']),
            'curve': state['curve'],
            'waiting': None if e['filled'] else {k: e[k] for k in ('date', 'sell', 'buy')},
            'swaps': [{k: x[k] for k in ('date', 'sell', 'buy')} for x in state['events'] if x['filled'] and x['sell']],
            'stocks': sorted(({'t': t, 'on': t in top, 'next': state['next'].get(t), **state['info'].get(t, {}),
                               'sh': round(p['sh']), 'value': round(p['sh'] * p['px']),
                               'g': round((p['px'] / p['cost'] - 1) * 100, 1), 'got': round(p['got'])}
                              for t, p in state['pos'].items()), key=lambda r: (bool(r.get('big')), far(r['t']))),
        })
        if warning:
            return out
    _cache['view'] = (time.time(), out)
    return out
