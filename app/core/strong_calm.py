"""
app/core/strong_calm.py — "Strong 10" Thai paper list (separate from the breakout scanner)
==========================================================================================
Once a month, after the close of the 10th SET trading day: rank SET/mai stocks by 12-month
gain skipping the latest month, and by calmness (lowest daily movement over 252 days). Add
the two ranks. Hold 10, sell a stock when its place drops past 30, split the free money
equally between the new names. Kept stocks are not resized.

Orders are filled on paper at the next SET open. The paper account (costs, dividend tax,
100-share lots, splits, TDEX comparison) is the one Dividend 20 uses. State lives under one
DailyState key, so there is no schema change. A DB read error raises: treating it as
"no state" would restart the account.
"""

from __future__ import annotations

import copy
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests

from app.core.dividend import (BENCH, COST, LOT, START_CASH, _baht, _closed_day, _long, _need, _tv,
                               dividends, new_state, prices, settle, short_name)
from app.core.us_strongest import BKK

log = logging.getLogger(__name__)

STATE_KEY = 'strong_calm10'
HOLD, KEEP_RANK = 10, 30
CHECK_DAY = 10          # trading day of the month whose close makes the list
LAST_CHECK_DAY = 15     # a missed list can still be made up to this trading day
MIN_TURNOVER, MIN_PRICE = 10e6, 1.0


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
        raise RuntimeError('Strong 10: could not save the account to the database')


# ── Dates ─────────────────────────────────────────────────────────────────────
def trading_days(tdex: pd.DataFrame, until: date) -> int:
    """Finished SET trading days so far in the month of `until`.

    Counts price rows, not volume: in 2024 Yahoo had prices but zero volume on many real trading days.
    """
    days = tdex.index[(tdex.Close > 0) & (tdex.index <= pd.Timestamp(until))]
    return int((days >= pd.Timestamp(until.replace(day=1))).sum())


def next_check(state: dict | None, today: date) -> str:
    """About when the next list arrives. Thai holidays are not known here, so it can be a few days later."""
    first = today.replace(day=1)
    for _ in range(2):
        d = pd.bdate_range(first, periods=CHECK_DAY + 1)[-1].date()
        made = bool(state and state['events']) and state['events'][-1]['month'] == first.isoformat()[:7]
        if not made and d >= today:
            break
        first = (first + timedelta(days=32)).replace(day=1)
        d = pd.bdate_range(first, periods=CHECK_DAY + 1)[-1].date()
    return d.isoformat()


# ── The list ──────────────────────────────────────────────────────────────────
def rank(px: dict[str, pd.DataFrame], at: pd.Timestamp) -> list[str]:
    """Every stock that qualifies at the close of `at`, best first."""
    cal = px['TDEX'].index[px['TDEX'].index <= at]
    rows = {}
    for t, f in px.items():
        f = f[(f.index <= at) & (f.Close > 0)]
        traded = f.index[f.Volume > 0]
        if t in BENCH or len(f) < 253 or not len(traded) or traded[-1] < cal[-5]:   # stopped trading: no volume
            continue
        close = f.Close.reindex(cal).ffill()
        ret = ((close + dividends(f).reindex(cal).fillna(0)) / close.shift(1) - 1).tail(252)
        turnover = (f.Close * f.Volume).reindex(cal).fillna(0).tail(60).median()
        if turnover < MIN_TURNOVER or close.iloc[-1] < MIN_PRICE or ret.isna().any() or ret.abs().max() > 0.35:   # over 35% a day: bad price data
            continue
        rows[t] = {'gain': (1 + ret.iloc[:-21]).prod(), 'calm': -ret.std()}
    if not rows:
        return []
    r = pd.DataFrame(rows).T.sort_index().rank()
    return (r.gain + r.calm).sort_values(ascending=False, kind='stable').index.tolist()


def fetch(today: date, held=()) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """(prices of every traded Thai company plus the ones held, company names)."""
    stocks = {r['name']: r for r in _tv(['name', 'description', 'close', 'average_volume_60d_calc'],
                                        filter=[{'left': 'type', 'operation': 'equal', 'right': 'stock'}])
              if '.' not in r['name'] and '-' not in r['name']}
    want = {t for t, r in stocks.items() if (r['close'] or 0) * (r['average_volume_60d_calc'] or 0) >= 2e6}
    if len(want) < 100:
        raise RuntimeError(f'TradingView returned only {len(want)} traded stocks')
    px = prices([*want, *held, *BENCH], today - timedelta(days=460))
    _need(px, BENCH)
    if len(px) < 0.9 * len(want):
        raise RuntimeError(f'Yahoo returned prices for only {len(px)} of {len(want)} stocks')
    lost = sorted(t for t in held if t in stocks and t not in px)
    if lost:
        raise RuntimeError(f"No prices for {', '.join(lost)}; not guessing a sell")
    return px, {t: short_name(r['description'] or t) for t, r in stocks.items()}


# ── Orders ────────────────────────────────────────────────────────────────────
def plan(state: dict, ranked: list[str], close: dict[str, float], fill_from: date, month: str) -> dict:
    """Add this month's order list. Share counts are based on the last close."""
    s = copy.deepcopy(state)
    pos, rk = s['pos'], {t: i + 1 for i, t in enumerate(ranked)}
    price = lambda t: close.get(t) or pos[t]['px']
    out = [t for t in pos if rk.get(t, 9999) > KEEP_RANK]
    keep = sorted((t for t in pos if t not in out), key=rk.get)
    sell, cash = [], s['cash']
    for t in out:
        p, got = pos[t], pos[t]['sh'] * price(t) * (1 - COST)
        cash += got
        sell.append({'t': t, 'rank': rk.get(t), 'sh': round(p['sh']), 'profit': round(got - p['sh'] * p['cost'] + p['got'])})
    slot = (cash + sum(pos[t]['sh'] * price(t) for t in keep)) / HOLD
    buy = []
    for t in ranked[:KEEP_RANK]:
        free = HOLD - len(keep) - len(buy)
        if not free:
            break
        cost = close[t] * (1 + COST)
        sh = int(min(slot, cash / free) // (cost * LOT)) * LOT
        if t in pos or sh * cost < slot / 4:   # held already, or too little money left for a useful purchase
            continue
        cash -= sh * cost
        buy.append({'t': t, 'rank': rk[t], 'sh': sh, 'thb': round(sh * cost), 'px': close[t]})
    s['events'].append({'date': fill_from.isoformat(), 'month': month, 'filled': None, 'sent': False, 'first': not pos,
                        'sell': sell, 'buy': buy, 'keep': keep, 'ranks': {t: rk[t] for t in [*keep, *(o['t'] for o in buy)]}})
    return s


# ── Discord ───────────────────────────────────────────────────────────────────
def build_embed(state: dict, late: bool = False) -> dict:
    from output.notifications import DISCORD_COLOR_EOD, get_chart_url
    e, out = state['events'][-1], []
    if late:
        out.append(f"**This message is late.** The paper account traded at the SET open on {_long(e['date'])}.")
    if e['first']:
        out.append(f'**First list. Start with ฿{START_CASH:,.0f} on paper.**')
    if e['sell']:
        out.append(f"**SELL {len(e['sell'])} · fell out of the top {KEEP_RANK}**\n" + '\n'.join(
            f"🔴 **{o['t']}** all {o['sh']:,} shares · about {_baht(o['profit'])}" for o in e['sell']))
    if e['buy']:
        out.append(f"**BUY {len(e['buy'])}**\n" + '\n'.join(
            f"🟢 **{o['t']}** {o['sh']:,} shares · about ฿{o['thb']:,}" for o in e['buy']))
    if not e['sell'] and not e['buy']:
        out.append('**Nothing to buy or sell this month**')
    if e['keep']:
        out.append(f"**KEEP {len(e['keep'])}**\n" + ' · '.join(e['keep']))
    out.append(f'🔗 [Open the page]({get_chart_url()}?tab=strong)')
    return {
        'color': DISCORD_COLOR_EOD,
        'author': {'name': f"▲ {_long(e['date'])} · {len(e['sell'])} sell · {len(e['buy'])} buy"},
        'description': '\n\n'.join(out),
        'footer': {'text': 'Paper only' if late else 'Paper only · trade at the next SET open, 10:00 am'},
    }


def _webhook() -> str:
    from app.config import DISCORD_WEBHOOK_STRONG_CALM as url
    if not url:
        raise RuntimeError('DISCORD_WEBHOOK_STRONG_CALM is not set, so nothing was sent')
    return url


def _send(embed: dict) -> None:
    from output.notifications import _persist_notification_event
    url = _webhook()
    try:
        r = requests.post(url, json={'username': 'Strong 10', 'embeds': [embed]}, timeout=10)
        error = None if r.status_code in (200, 204) else f'Discord answered {r.status_code}'
    except requests.RequestException as e:
        error = type(e).__name__   # never str(e): it contains the webhook link
    _persist_notification_event('discord', 'strong10', 'Strong 10', embed, error is None, error)
    if error:
        raise RuntimeError(f'Strong 10 message not sent: {error}')


# ── Entry points ──────────────────────────────────────────────────────────────
def _last_close(px: dict[str, pd.DataFrame], until: date) -> dict[str, float]:
    out = {}
    for t, f in px.items():
        c = f.Close[(f.index <= pd.Timestamp(until)) & (f.Close > 0)]
        if len(c):
            out[t] = float(c.iloc[-1])
    return out


def run_day(job_context: dict | None = None, now: datetime | None = None) -> dict:
    """Every weekday morning; makes a list once a month. Safe to call again: it never makes a second one."""
    now = now or datetime.now(timezone.utc)
    here = now.astimezone(BKK)
    today, month, until = here.date(), here.date().isoformat()[:7], _closed_day(now)
    state = load() or new_state()
    done = bool(state['events']) and state['events'][-1]['month'] == month
    if not done:
        if until.isoformat()[:7] != month or until.day < CHECK_DAY:
            return {'skipped': f'waits for trading day {CHECK_DAY} of the month'}
        cal = prices(BENCH, until - timedelta(days=45))
        _need(cal, BENCH)
        n = trading_days(cal['TDEX'], until)
        if not CHECK_DAY <= n <= LAST_CHECK_DAY:
            return {'skipped': f'{n} trading days so far this month; the list is made after day {CHECK_DAY}'}
        px, names = fetch(today, state['pos'])
        if state['events']:
            waiting = [o['t'] for o in state['events'][-1]['buy']] if not state['events'][-1]['filled'] else []
            lost = [t for t in waiting if t not in px]
            if lost:
                px.update(prices(lost, today - timedelta(days=460)))
                _need(px, BENCH)
                gone = sorted(t for t in waiting if t in names and t not in px)
                if gone:
                    raise RuntimeError(f"No prices for {', '.join(gone)}; not guessing a sell")
            state = settle(state, px, until)
            if not state['events'][-1]['filled']:
                raise RuntimeError("Last month's orders are still not filled; not adding new ones")
        ranked = rank(px, pd.Timestamp(until))
        if len(ranked) < KEEP_RANK:
            raise RuntimeError(f'Only {len(ranked)} stocks qualified for the list')
        fill_from = today if here.hour < 10 else today + timedelta(days=1)   # after the open: the next one
        state = plan(state, ranked, _last_close(px, until), fill_from, month)
        e = state['events'][-1]
        state['names'] = {t: names.get(t, state['names'].get(t, t))
                          for t in {*state['names'], *state['pos'], *(o['t'] for o in e['buy'])}}
        tdex = px['TDEX']
        state['checked'] = tdex.index[(tdex.Close > 0) & (tdex.index <= pd.Timestamp(until))][-1].date().isoformat()
        save(state)
        _cache.clear()
    e = state['events'][-1]
    if not e['sent']:
        _send(build_embed(state, late=here.replace(tzinfo=None) >= datetime.fromisoformat(e['date'] + 'T10:00')))
        e['sent'] = True
        save(state)
    return {'stocks_scanned': HOLD, 'signals_found': 0 if done else len(e['sell']) + len(e['buy']), 'new_list': not done}


def send_test(now: datetime | None = None) -> None:
    """Post today's first list marked TEST. Saves nothing and does not start the account."""
    _webhook()   # fail now rather than after downloading prices
    now = now or datetime.now(timezone.utc)
    today, until = now.astimezone(BKK).date(), _closed_day(now)
    px, _ = fetch(today)
    embed = build_embed(plan(new_state(), rank(px, pd.Timestamp(until)), _last_close(px, until), today, 'test'))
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
    out = {'started': bool(state and state['events']), 'start_cash': START_CASH, 'keep_rank': KEEP_RANK,
           'next': next_check(state, now.astimezone(BKK).date())}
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
        last, e = (state['curve'] or [{}])[-1], state['events'][-1]
        ranks = e['ranks']
        out.update({
            'warning': warning, 'as_of': state['last'], 'checked': state['checked'], 'names': state['names'],
            'value': round(last.get('us', 1) * START_CASH),
            'total': {k: round((last.get(k, 1) - 1) * 100, 1) for k in ('us', 'TDEX')},
            'dividends': sum(p[3] for p in state['paid']),
            'curve': state['curve'],
            'waiting': None if e['filled'] else {k: e[k] for k in ('date', 'sell', 'buy')},
            'changes': [{k: x[k] for k in ('date', 'sell', 'buy')} for x in state['events'] if x['filled'] and (x['sell'] or x['buy'])],
            'stocks': sorted(({'t': t, 'rank': ranks.get(t), 'date': p['date'], 'sh': round(p['sh']),
                               'value': round(p['sh'] * p['px']), 'g': round((p['px'] / p['cost'] - 1) * 100, 1),
                               'got': round(p['got'])} for t, p in state['pos'].items()), key=lambda r: r['rank'] or 9999),
        })
        if warning:
            return out
    _cache['view'] = (time.time(), out)
    return out
