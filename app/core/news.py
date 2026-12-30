"""
app/core/news.py — market news: one call each for the USA, Australia, gold and Bitcoin, and the record of every call
====================================================================================================================
Rules, on finished daily closes and followed at the next close:
  keep   always hold the index fund. Selling in falls made less in tests (see BACKTEST); the trend is information only.
  year   once a month: own it while the price is higher than 12 months ago (gold).
  band   buy 3% above the 200-day average, sell 3% below it, in between nothing changes (Bitcoin).

Two DailyState keys, so there is no schema change:
  market_news   today's calls and what following them has made since the first day
  signal_log    every call of every market, Thai orders included, with what the price did 1 week, 1 month and 3 months later
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytz

from app.core import markets

log = logging.getLogger(__name__)

BAND = .03
VERSION = '2026-12-29'                       # change it when a rule changes, so the record can compare rules
AFTER = {'1w': 7, '1m': 30, '3m': 91}        # days after the first close that follows a call
STALE_DAYS = 6                               # no price for this long means the data is late, not that nothing happened
CHECKS = ('08:05', '09:35')                   # Bangkok time, every day
KEEP = 3000                                  # calls and daily checks kept
ASSETS = {
    'us':   dict(name='USA', flag='🇺🇸', ticker='SPY', what='S&P 500 fund', cur='US$', rule='keep', fee=.001),
    'au':   dict(name='Australia', flag='🇦🇺', ticker='STW.AX', what='ASX 200 fund', cur='A$', rule='keep', fee=.001),
    'gold': dict(name='Gold', flag='🟡', ticker='GC=F', what='Gold, one ounce', cur='US$', rule='year', fee=.001),
    'btc':  dict(name='Bitcoin', flag='🟠', ticker='BTC-USD', what='Bitcoin', cur='US$', rule='band', fee=.003),
}
# Yearly gain and worst fall to 28 December 2026, from switches() below: [following the calls, just holding].
# For the USA and Australia the first pair is the band rule, which is why it is not used there.
BACKTEST = {'us': dict(since=1994, year=[9.8, 10.9], fall=[-21, -55]), 'au': dict(since=2009, year=[3.9, 9.4], fall=[-19, -34]),
            'gold': dict(since=2001, year=[9.9, 10.7], fall=[-33, -44]), 'btc': dict(since=2015, year=[59.2, 56.2], fall=[-64, -83])}
_lock = threading.Lock()                     # the market jobs and this one all add to the same record


# ── Rules ─────────────────────────────────────────────────────────────────────
def switches(rule: str, price: pd.Series, today: pd.Timestamp) -> pd.Series:
    """{day: own it?} for the days the rule has an opinion. Days with no opinion keep the last call."""
    if rule == 'band':
        average = price.rolling(200).mean()
        return pd.concat([average[price > average * (1 + BAND)] * 0 + 1, average[price < average * (1 - BAND)] * 0]).sort_index() > 0
    ends = price.groupby(price.index.to_period('M')).tail(1)
    ends = ends[ends.index < today.replace(day=1)]                      # only months that are over
    ago = pd.Series([price.asof(d - pd.DateOffset(years=1)) for d in ends.index], ends.index, dtype=float).dropna()
    return ends[ago.index] > ago


# ── The record ────────────────────────────────────────────────────────────────
def _load(key: str) -> dict | None:
    from app.storage.db import SessionLocal
    from app.storage.models import DailyState
    db = SessionLocal()                      # an error is raised, never read as "empty": that would wipe the record
    try:
        row = db.get(DailyState, key)
        return markets.json.loads(row.state_json) if row else None
    finally:
        db.close()


def _save(key: str, value: dict) -> None:
    from app.storage.state import save_state
    if not save_state(key, value):
        raise RuntimeError(f'could not save {key} to the database')


def _change_log(change) -> dict:
    with _lock:
        book = _load('signal_log') or {'calls': [], 'checks': {}}
        change(book)
        book['calls'] = book['calls'][-KEEP:]
        book['checks'] = {a: rows[-KEEP:] for a, rows in book['checks'].items()}
        _save('signal_log', book)
        return book


def _entry(market: str, ticker: str, name: str, call: str, day: str, price: float, why: dict, key: str = '') -> dict:
    return {'id': f'{market}|{ticker}|{call}|{key or day}', 'day': day, 'market': market, 'ticker': ticker, 'name': name, 'call': call,
            'price': price, 'why': why, 'rules': VERSION, 'after': {}, 'fund': {}}


def _add(book: dict, entries: list[dict]) -> None:
    seen = {c['id'] for c in book['calls']}
    book['calls'] += [e for e in entries if e['id'] not in seen]


def record_orders(m: str, state: dict) -> None:
    """Put a market account's orders in the record. An order still waiting from an earlier day is already there."""
    msg = state['message']
    entries = [_entry(m, o['t'], state['names'].get(o['t'], ''), o['o'], msg['date'], o['px'],
                      {'reason': {'high': 'new 2-year high', 'list': 'top of the list', 'trail': 'fell too far below its high', 'rank': 'left the top of the list'}[o['why']],
                       'place': o.get('rank'), 'limit': state['limit'], 'shares': o['n'], 'fund_above_200_day_average': msg['up']}, o['from'])
               for o in msg['list']]
    if entries:
        _change_log(lambda book: _add(book, entries))


def _measure(calls: list[dict], today: date) -> None:
    """Fill in what the price did after each call, once enough days have passed. Dividends count."""
    due = [(c, k) for c in calls for k, n in AFTER.items() if k not in c['after'] and date.fromisoformat(c['day']) + timedelta(days=n + 5) < today]
    if not due:
        return
    fund = {m: c['fund'] for m, c in markets.MARKETS.items()}
    need = {c['ticker'] for c, _ in due} | {fund[c['market']] for c, _ in due if c['market'] in fund}
    px = markets.prices(need, min(date.fromisoformat(c['day']) for c, _ in due) - timedelta(days=10))
    growth = {t: markets.total_return(f[f.index < pd.Timestamp(today)]) for t, f in px.items()}

    def moved(t: str, c: dict, n: int) -> float | None:
        g = growth.get(t)
        g = g[g.index > pd.Timestamp(c['day'])] if g is not None else []
        if not len(g) or g.index[-1] < g.index[0] + pd.Timedelta(days=n):
            return None
        return round((g.asof(g.index[0] + pd.Timedelta(days=n)) / g.iloc[0] - 1) * 100, 1)
    for c, k in due:
        got = moved(c['ticker'], c, AFTER[k])
        if got is not None:
            c['after'][k] = got
            c['fund'][k] = moved(fund[c['market']], c, AFTER[k]) if c['market'] in fund else None
        elif date.fromisoformat(c['day']) + timedelta(days=AFTER[k] + 45) < today:
            c['after'][k] = None              # delisted or renamed: stop asking


def score(calls: list[dict]) -> list[dict]:
    """How the finished calls did, per market. A buy is right when the price rose, a sell when it fell."""
    out = []
    for m, call in sorted({(c['market'], c['call']) for c in calls}):
        mine = [c for c in calls if (c['market'], c['call']) == (m, call)]
        row = {'market': m, 'call': call, 'calls': len(mine)}
        for k in AFTER:
            done = [c for c in mine if c['after'].get(k) is not None]
            if done:
                moves, beat = [c['after'][k] for c in done], [c['after'][k] - c['fund'][k] for c in done if c['fund'].get(k) is not None]
                row[k] = {'finished': len(done), 'average': round(sum(moves) / len(done), 1),
                          'right_percent': round(100 * sum((x > 0) == (call == 'BUY') for x in moves) / len(done)),
                          'average_against_fund': round(sum(beat) / len(beat), 1) if beat else None}
        out.append(row)
    return out


# ── Words ─────────────────────────────────────────────────────────────────────
def call(x: dict) -> str:
    """Buy and Sell for a week after a change, then Hold and Wait."""
    new = x['changed'] and date.fromisoformat(x['last']) - date.fromisoformat(x['changed']) <= timedelta(days=7)
    return ('Buy' if new else 'Hold') if x['on'] else ('Sell' if new else 'Wait')


def reason(a: str, x: dict) -> str:
    cur, gap = ASSETS[a]['cur'], (x['price'] / x['average'] - 1) * 100
    side = f"{abs(gap):.0f}% {'above' if gap > 0 else 'below'} its 200-day average" if abs(gap) >= 1 else 'Right at its 200-day average'
    if ASSETS[a]['rule'] == 'keep':
        return f"{side}. Selling in falls made less in tests."
    if ASSETS[a]['rule'] == 'band':
        level = x['average'] * (1 - BAND if x['on'] else 1 + BAND)
        return f"{side}. {'Sell below' if x['on'] else 'Buy above'} about {cur}{level:,.0f}."
    move = (x['price'] / x['year_ago'] - 1) * 100
    return f"{abs(move):.0f}% {'higher' if move > 0 else 'lower'} than a year ago. Next check at the end of the month."


def _pct(v: float) -> str:
    return f"{'−' if v < 0 else '+'}{abs(v):.1f}%"


def strongest(m: str) -> str:
    """The first five stocks a paper account holds and when its list is next checked, for the weekly summary."""
    try:
        s = markets.load(m)
    except Exception as e:                   # the summary goes out without them
        log.warning('%s list not read (%s)', m, type(e).__name__)
        return ''
    held = [markets.code(t) for t in s['top'] if t in s['pos']][:5] if s else []      # never a stock that was not bought
    top = f"\nStrongest stocks held: {', '.join(held)}" if held else ''
    at = markets.next_check(m, s, datetime.now(timezone.utc))
    return top + (f"\nNext monthly check: <t:{int(datetime.fromisoformat(at).timestamp())}:f>" if at else '')


def circle(a: str, x: dict) -> tuple[str, str]:
    """(circle, words) of one market: white is nothing to do, green is buy, red is sell."""
    if ASSETS[a]['rule'] != 'keep':
        return {'Buy': ('🟢', 'buy'), 'Sell': ('🔴', 'sell')}.get(call(x), ('⚪', 'no orders'))
    try:
        waiting = ((markets.load(a) or {}).get('orders') or {}).get('list', [])
    except Exception as e:                   # the summary goes out without them
        log.warning('%s orders not read (%s)', a, type(e).__name__)
        waiting = []
    n = {o: sum(w['o'] == o for w in waiting) for o in ('SELL', 'BUY')}
    dots = ('🔴' if n['SELL'] else '') + ('🟢' if n['BUY'] else '')
    return dots or '⚪', ', '.join([f"{n[o]} to {o.lower()}" for o in n if n[o]]) or 'no orders'


def level(a: str, x: dict) -> str:
    """The price that changes the call."""
    if ASSETS[a]['rule'] == 'keep':
        return ''
    price = x.get('month_end', x['year_ago']) if ASSETS[a]['rule'] == 'year' else x['average'] * (1 - BAND if x['on'] else 1 + BAND)
    return f"{'Sell' if x['on'] else 'Buy'} {'below' if x['on'] else 'above'} ${price:,.0f}{' at month end' if ASSETS[a]['rule'] == 'year' else ''}"


def build_embeds(state: dict, weekly: bool) -> list[dict]:
    """A green or red block for each call that changed, then the grey weekly summary."""
    from output.notifications import get_chart_url
    x, link = state['assets'], f'[Open the page]({get_chart_url()})'
    blocks = [{'title': f"{'🟢' if x[a]['on'] else '🔴'} {ASSETS[a]['name']}: {'buy' if x[a]['on'] else 'sell'} today",
               'description': f"{reason(a, x[a])}\n{'You choose the amount.' if x[a]['on'] else 'Sell all you own.'}", 'color': 0x23a55a if x[a]['on'] else 0xf23f43}
              for a in state['waiting'] if a in x]
    if weekly:
        rows = {a: circle(a, x[a]) for a in ASSETS if a in x and a not in state['late']}
        lines = [f"{dot} **{ASSETS[a]['name']}: {word}**{strongest(a) if ASSETS[a]['rule'] == 'keep' else f'{chr(10)}Now ${x[a]['price']:,.0f}. {level(a, x[a])}'}" for a, (dot, word) in rows.items()]
        late = [ASSETS[a]['name'] for a in ASSETS if a in state['late']]
        if late:
            lines.append(f"🟠 Prices are late for {', '.join(late)}.")
        blocks.append({'description': '\n\n'.join(lines), 'color': 0x80848e})
    blocks[-1]['description'] = f"{blocks[-1]['description']}\n\n{link}"[:4000]
    blocks[-1]['footer'] = {'text': f"{'⚪ nothing to do   🟢 buy   🔴 sell' + chr(10) if weekly else ''}Information only"}
    return blocks


# ── The daily job ─────────────────────────────────────────────────────────────
def update(a: str, old: dict | None, frame: pd.DataFrame, today: date) -> tuple[dict, list]:
    """Bring one market up to the last finished close. Returns it with the new daily checks."""
    c, now = ASSETS[a], pd.Timestamp(today)
    close = frame.Close[(frame.Close > 0) & (frame.index < now)]
    if len(close) < 260 or close.index[-1] < now - pd.Timedelta(days=STALE_DAYS):
        raise ValueError('prices are late')
    growth, day = markets.total_return(frame.loc[close.index]), close.index[-1]
    trend = switches('band', growth, now)
    says = trend if c['rule'] == 'band' else switches('year', growth, now) if c['rule'] == 'year' else pd.Series(True, growth.index)
    x, checks = old, []
    if not x:
        x = {'on': bool(says.iloc[-1]), 'start': day.date().isoformat(), 'last': day.date().isoformat(), 'changed': None, 'follow': 1.0, 'hold': 1.0}
        x['owned'] = x['on']
        checks.append([x['last'], round(float(close.iloc[-1]), 4), int(x['on'])])
    was, before = x['on'], growth.asof(pd.Timestamp(x['last']))
    for d, g in growth[growth.index > pd.Timestamp(x['last'])].items():
        x['hold'] *= g / before
        x['follow'] *= g / before if x['owned'] else 1
        if x['owned'] != x['on']:            # yesterday's call is followed at today's close
            x['owned'], x['follow'] = x['on'], x['follow'] * (1 - c['fee'])
        x['on'], before = bool(says[:d].iloc[-1]), g
        checks.append([d.date().isoformat(), round(float(close[d]), 4), int(x['on'])])
    x['on'] = bool(says.iloc[-1])            # the month-end check can come after the last close
    if x['on'] != was:
        x['changed'] = day.date().isoformat()
    end = close[close.index.year < day.year]
    x.update(last=day.date().isoformat(), price=float(close.iloc[-1]), average=float((growth / growth.iloc[-1]).tail(200).mean() * close.iloc[-1]),
             year_ago=float(growth.asof(day - pd.DateOffset(years=1)) / growth.iloc[-1] * close.iloc[-1]), rising=bool(trend.iloc[-1]) if len(trend) else None,
             month_end=float(growth.asof(now + pd.offsets.MonthEnd(0) - pd.DateOffset(years=1)) / growth.iloc[-1] * close.iloc[-1]),   # what the next monthly check compares with
             this_year=round((float(growth.iloc[-1] / growth[end.index[-1]]) - 1) * 100, 1))
    return x, checks


def run(now: datetime | None = None) -> dict:
    """Every morning in Bangkok, after the US close. Safe to call again: a day is never counted or sent twice."""
    now = now or datetime.now(timezone.utc)
    here, today = now.astimezone(pytz.timezone('Asia/Bangkok')), now.astimezone(timezone.utc).date()
    s = _load('market_news') or {'assets': {}, 'waiting': [], 'late': [], 'week': None}
    px = markets.prices([c['ticker'] for c in ASSETS.values()], today - timedelta(days=800))
    s['late'], checks, entries = [], {}, []
    for a, c in ASSETS.items():
        try:
            old = s['assets'].get(a)
            was = old['on'] if old else None
            x, checks[a] = update(a, old, px[c['ticker']], today)
        except (KeyError, ValueError):
            s['late'].append(a)
            continue
        s['assets'][a] = x
        if was is not None and x['on'] != was:
            s['waiting'] = [w for w in s['waiting'] if w != a] + [a]
            entries.append(_entry(a, c['ticker'], c['name'], 'BUY' if x['on'] else 'SELL', x['last'], x['price'],
                                  {'reason': c['rule'], 'average_200': round(x['average'], 2), 'year_ago': round(x['year_ago'], 2)}))

    def change(book: dict) -> None:
        _add(book, entries)
        for a, rows in checks.items():
            seen = {r[0] for r in book['checks'].get(a, [])}
            book['checks'][a] = book['checks'].get(a, []) + [r for r in rows if r[0] not in seen]
        try:
            _measure(book['calls'], today)
        except Exception as e:               # the results can wait a day, the calls can't
            log.warning('signal record: results not updated (%s)', type(e).__name__)
    _change_log(change)                      # first the record, then the state: a crash in between repeats, it never loses a call
    _save('market_news', s)
    for e in entries:
        from app.core import push
        push.changed(e['name'], e['call'] == 'BUY', reason(e['market'], s['assets'][e['market']]).split('. ')[0], e['market'])

    saturday = (here.date() - timedelta(days=(here.weekday() - 5) % 7)).isoformat()
    weekly = s['week'] != saturday and (s['week'] is None or here.weekday() >= 5) and (not s['late'] or here.hour >= 9)
    sent = False
    if s['assets'] and (weekly or s['waiting']):
        if markets.webhook('news'):
            markets._send('news', build_embeds(s, weekly))
            sent = True
        s['waiting'], s['week'] = [], saturday if weekly else s['week']
        _save('market_news', s)
    if s['late']:
        raise RuntimeError(f"News: prices are late for {', '.join(ASSETS[a]['name'] for a in s['late'])}")
    return {'signals_found': len(entries), 'sent': sent, 'calls': {a: call(x) for a, x in s['assets'].items()}}


# ── For the page and the API ──────────────────────────────────────────────────
def next_check(late: bool, now: datetime) -> str:
    here = now.astimezone(pytz.timezone('Asia/Bangkok'))
    slots = [markets._clock('Asia/Bangkok', here.date() + timedelta(days=n), *map(int, at.split(':'))) for n in (0, 1) for at in (CHECKS if late else CHECKS[:1])]
    return next(t for t in slots if t > here).astimezone(timezone.utc).isoformat()


def view(now: datetime | None = None) -> dict:
    s, now = _load('market_news'), now or datetime.now(timezone.utc)
    out = {}
    for a, c in ASSETS.items():
        x = s and s['assets'].get(a)
        out[a] = {'name': c['name'], 'what': c['what'], 'cur': c['cur'], 'rule': c['rule'], 'test': BACKTEST[a], 'started': bool(x), 'next': next_check(bool(s and a in s['late']), now)}
        if x:
            out[a].update(call=call(x), changed=x['changed'], reason=reason(a, x), level=level(a, x), late=a in s['late'], day=x['last'], price=x['price'], average=x['average'], year_ago=x['year_ago'], month_end=x.get('month_end', x['year_ago']),
                          rising=x['rising'], this_year=x['this_year'], start=x['start'], follow=round((x['follow'] - 1) * 100, 1), hold=round((x['hold'] - 1) * 100, 1))
    return {'markets': out, 'discord': bool(markets.webhook('news'))}


def record(market: str = '', limit: int = 100) -> dict:
    """The newest calls first, and how each market's calls did."""
    book = _load('signal_log') or {'calls': [], 'checks': {}}
    calls = [c for c in book['calls'] if not market or c['market'] == market]
    return {'total': len(calls), 'rules': VERSION, 'score': score(calls), 'calls': [{**c, 'ticker': markets.code(c['ticker'])} for c in calls[::-1][:max(1, min(limit, 500))]],
            'checks': {a: rows for a, rows in book['checks'].items() if a == market}}
