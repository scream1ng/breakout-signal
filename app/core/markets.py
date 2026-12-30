"""
app/core/markets.py — one paper account each for Thailand, Australia and the US
================================================================================
Thailand   every trading day: buy a close at a new 2-year high, 10 places, sell when a stock closes
           15% below its highest close, no buys while the SET50 fund is below its 200-day average.
Only Thailand gives orders. Australia and the US are paper lists for the news channel (app/core/news.py).

Australia  10th trading day of the month: hold the 15 stocks furthest above their 200-day average, less
           money in stocks that swing a lot. Sell outside the top quarter of the list (never tighter
           than place 30), or when a stock closes 30% below its highest close (checked daily).
US         same list from the 500 most-traded stocks, no trailing sell, no buys while the S&P 500 fund
           is below its 200-day average.

Orders are decided on a finished close and filled on paper at the next open: whole shares, real lot
sizes and fees, never more than the cash. Thai orders are filled from the live bids and offers just after
the open (`fill`), and at the opening price only when those could not be read. Each account lives under one DailyState key, so there is no
schema change. A DB read error raises: treating it as "no account" would restart it.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

import pandas as pd
import pytz
import requests
from pandas.tseries import holiday as hol

from app.core.dividend import dividends, short_name
from app.core.us_strongest import _download

log = logging.getLogger(__name__)

CHECK_DAY, LAST_CHECK_DAY = 10, 15   # the monthly list; a missed one can still be made up to day 15
SLIP = 0.001                         # each side, on top of the fee and half a price step
FILLS = ('10:01', '10:10', '10:25')  # Bangkok: the SET has opened by 10:00, the later slots fill what is left
BUY_DAYS = 7                         # a buy that finds no price is dropped after a week
WAIT_DAYS = 20                       # a held stock without trades this long gets a warning

MARKETS = {
    'th': dict(name='Thailand', flag='🇹🇭', cur='฿', fund='TDEX.BK', fund_name='SET50 fund', start=1_000_000, hold=10, trail=.15,
               monthly=False, pause=True, lot=100, min_order=0, min_fee=50, fee=.0017, tax=.10, turnover=1e7, min_price=1.0,
               jump=.32, region='th', exchange=['SET'], tv='thailand', tv_exchange=['SET'], suffix='.BK', always=('PTT.BK', 'KBANK.BK', 'ADVANC.BK'), tz='Asia/Bangkok', open=(10, 0), ready=(17, 30), checks=('18:10', '19:40', '21:10')),
    'au': dict(name='Australia', flag='🇦🇺', cur='A$', fund='STW.AX', fund_name='ASX 200 fund', start=100_000, hold=15, trail=.30,
               monthly=True, pause=False, lot=1, min_order=500, min_fee=6, fee=.0008, tax=0.0, turnover=1e6, min_price=.2,
               jump=.6, region='au', exchange=['ASX'], tv='australia', tv_exchange=['ASX'], suffix='.AX', always=('BHP.AX', 'CBA.AX', 'CSL.AX'), tz='Australia/Sydney', open=(10, 0), ready=(17, 0), checks=('17:40', '19:10', '20:40')),
    'us': dict(name='USA', flag='🇺🇸', cur='$', fund='SPY', fund_name='S&P 500 fund', start=100_000, hold=15, trail=None,
               monthly=True, pause=True, lot=1, min_order=0, min_fee=1, fee=.001, tax=.15, turnover=0, min_price=5.0,
               jump=.6, region='us', exchange=['NMS', 'NYQ'], tv='america', tv_exchange=['NASDAQ', 'NYSE'], suffix='', always=('AAPL', 'MSFT', 'JPM'), tz='America/New_York', open=(9, 30), ready=(17, 0), checks=('18:20', '19:50', '21:20'), busiest=500),
}
_fixed = lambda dates, move=None: [hol.Holiday(f'{m}-{d}', month=m, day=d, observance=move) for m, d in dates]
# Closed days, only used to say when the next check and the next open are. Thai lunar holidays move every year and are not here.
CLOSED = {
    'th': _fixed([(1, 1), (4, 6), (4, 13), (4, 14), (4, 15), (5, 1), (5, 4), (6, 3), (7, 28), (8, 12), (10, 13), (10, 23), (12, 5), (12, 10), (12, 31)], hol.next_monday),
    'au': [*_fixed([(1, 1), (1, 26), (12, 25)], hol.next_monday), *_fixed([(4, 25)]), *_fixed([(12, 26)], hol.next_monday_or_tuesday), hol.GoodFriday, hol.EasterMonday,
           hol.Holiday('King', month=6, day=1, offset=pd.DateOffset(weekday=hol.MO(2)))],
    'us': [*_fixed([(1, 1)], hol.sunday_to_monday), *_fixed([(6, 19), (7, 4), (12, 25)], hol.nearest_workday), hol.USMartinLutherKingJr, hol.USPresidentsDay,
           hol.GoodFriday, hol.USMemorialDay, hol.USLaborDay, hol.USThanksgivingDay],
}
NOT_A_COMPANY = re.compile(r'\bETF\b|\bFUND\b|REIT\b|REAL ESTATE INVESTMENT TRUST|TRUST UNITS|LISTED INVESTMENT|INVESTMENT COMPANY'
                           r'|BETASHARES|ISHARES|VANGUARD|VANECK|SPDR|GLOBAL X', re.I)
# Thai certificates on foreign shares (AAPL80 is Apple), and foreign-board, warrant and voting-right lines. S11 is a real company.
NOT_A_THAI_SHARE = re.compile(r'[A-Z][A-Z0-9]*[A-Z]\d{2}\.BK$|-(R|F|P|Q|W\d*)\.BK$')
# Thai property and infrastructure funds are left out by name. Australian and US property companies were part of the tests.
FUND_ONLY = re.compile(NOT_A_COMPANY.pattern.replace(r'REIT\b|REAL ESTATE INVESTMENT TRUST|', ''), re.I)


# ── State ─────────────────────────────────────────────────────────────────────
def load(m: str) -> dict | None:
    from app.storage.db import SessionLocal
    from app.storage.models import DailyState
    db = SessionLocal()
    try:
        row = db.get(DailyState, f'market_{m}')
        return json.loads(row.state_json) if row else None
    finally:
        db.close()


def save(m: str, state: dict) -> None:
    from app.storage.state import save_state
    if not save_state(f'market_{m}', state):
        raise RuntimeError(f"{MARKETS[m]['name']}: could not save the account to the database")


def new_state(m: str) -> dict:
    return {'cash': float(MARKETS[m]['start']), 'pos': {}, 'orders': None, 'trades': [], 'curve': [], 'start': None, 'last': None,
            'month': None, 'names': {}, 'top': [], 'universe': {}, 'limit': None, 'places': {}, 'up': None, 'late': None}


# ── Market data ───────────────────────────────────────────────────────────────
def code(ticker: str) -> str:
    return re.sub(r'\.(BK|AX)$', '', ticker)


def _from_tradingview(m: str) -> list[tuple]:
    """[(Yahoo ticker, company name, money traded on a normal day), ...]. The backup list; the Thai scanner uses it too."""
    c, cols = MARKETS[m], ['name', 'description', 'close', 'average_volume_60d_calc']
    r = requests.post(f"https://scanner.tradingview.com/{c['tv']}/scan", timeout=30, json={
        'columns': cols, 'range': [0, 3000], 'sort': {'sortBy': 'market_cap_basic', 'sortOrder': 'desc'},
        'filter': [{'left': 'type', 'operation': 'in_range', 'right': ['stock'] if m == 'th' else ['stock', 'dr']},
                   {'left': 'exchange', 'operation': 'in_range', 'right': c['tv_exchange']}]})
    r.raise_for_status()
    rows = [dict(zip(cols, x['d'])) for x in r.json().get('data', [])]
    return [(x['name'].replace('.', '-') + c['suffix'], x['description'] or x['name'],
             (x['close'] or 0) * (x['average_volume_60d_calc'] or 0)) for x in rows]


def _from_yahoo(m: str) -> list[tuple]:
    import yfinance as yf
    c, Q, rows = MARKETS[m], yf.EquityQuery, []
    query = Q('and', [Q('eq', ['region', c['region']]), Q('is-in', ['exchange', *c['exchange']]),
                      Q('gt', ['avgdailyvol3m', 1000 if m == 'us' else 0])])
    while True:
        got = yf.screen(query, offset=len(rows), size=250, sortField='ticker', sortAsc=True)
        rows += got.get('quotes', [])
        if not got.get('quotes') or len(rows) >= got.get('total', 0):
            break
    return [(r['symbol'], r.get('longName') or r.get('shortName') or r['symbol'],
             (r.get('averageDailyVolume3Month') or 0) * (r.get('regularMarketPrice') or 0)) for r in rows if r.get('quoteType') == 'EQUITY']


def universe(m: str) -> dict[str, str]:
    """{Yahoo ticker: company name} of every stock busy enough to be worth downloading."""
    c, skip, problem = MARKETS[m], NOT_A_COMPANY if m == 'th' else FUND_ONLY, []
    for source in (_from_yahoo, _from_tradingview):
        try:
            rows = [r for r in source(m) if r[0].endswith(c['suffix']) and not skip.search(r[1])
                    and not (m == 'th' and NOT_A_THAI_SHARE.search(r[0]))]
        except Exception as e:
            problem.append(f'{source.__name__[6:]} {type(e).__name__}')
            continue
        rows.sort(key=lambda r: -r[2])
        keep = rows[:int(c['busiest'] * 1.6)] if c.get('busiest') else [r for r in rows if r[2] >= .4 * c['turnover']]
        if len(keep) >= 100:
            return {t: short_name(n) for t, n, _ in keep}
        problem.append(f'{source.__name__[6:]} listed only {len(keep)} busy stocks')
    raise RuntimeError(f"{c['name']}: no stock list ({'; '.join(problem)})")


def prices(tickers, start: date) -> dict[str, pd.DataFrame]:
    """Split-adjusted daily prices with Volume, Dividends and Stock Splits columns."""
    return _download(sorted(set(tickers)), start, adjust=False)


def calendar(m: str, px: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The index fund's prices, with a row for every trading day.

    Yahoo sometimes loses a day of the fund. Two of three big stocks that did trade prove the market was open;
    that day then keeps the fund's last close.
    """
    c, fund = MARKETS[m], px.get(MARKETS[m]['fund'])
    if fund is None:
        raise RuntimeError(f"{c['name']}: no prices for the {c['fund_name']}")
    fund = fund[fund.Close > 0]
    seen = pd.concat([(px[t].Close > 0) & (px[t].Volume > 0) for t in c['always'] if t in px] or [pd.Series(dtype=bool)], axis=1)
    lost = seen.index[seen.sum(axis=1) >= 2].difference(fund.index)
    lost = lost[lost > fund.index[0]]
    if not len(lost):
        return fund
    fund = fund.reindex(fund.index.union(lost))
    return fund.assign(Open=fund.Open.ffill(), Close=fund.Close.ffill(), Volume=fund.Volume.fillna(1)).fillna(0.0)


def paid(frame: pd.DataFrame) -> pd.Series:
    """Dividends, without Yahoo's repeats and without large ones the price never fell for (bad data)."""
    d = dividends(frame)
    before = frame.Close.where(frame.Close > 0).ffill().shift(1)
    size, move = d / before.reindex(d.index), frame.Close.reindex(d.index) / before.reindex(d.index) - 1
    return d[~((size > .04) & (move > -.4 * size))]


def total_return(frame: pd.DataFrame) -> pd.Series:
    """Growth of 1 with dividends put back in."""
    c = frame.Close[frame.Close > 0]
    return ((c + paid(frame).reindex(c.index).fillna(0)) / c.shift(1)).fillna(1).cumprod()


# ── The rules ─────────────────────────────────────────────────────────────────
def read(m: str, px: dict[str, pd.DataFrame], at: pd.Timestamp) -> tuple[bool, pd.DataFrame]:
    """(market above its 200-day average, one row per stock that qualifies at the close of `at`).

    Columns: close, score (higher is better), size (share of a full place), new (new 2-year high today), high.
    """
    c, fund = MARKETS[m], px[MARKETS[m]['fund']]
    cal = fund.index[(fund.Close > 0) & (fund.index <= at)]
    trend = total_return(fund.loc[cal])
    up = bool(trend.iloc[-1] > trend.tail(200).mean())
    use = {t: f[(f.Close > 0) & f.index.isin(cal)] for t, f in px.items() if t != c['fund']}
    use = {t: f for t, f in use.items() if len(f) >= 252 and f.index[-1] == at}
    table = lambda get: pd.DataFrame({t: get(f) for t, f in use.items()}).reindex(cal)
    if not use:
        return up, pd.DataFrame(columns=['close', 'score', 'size', 'new', 'high'])
    close, growth, volume = table(lambda f: f.Close), table(total_return), table(lambda f: f.Volume)
    worth = (close * volume).where(volume > 0).tail(60)
    busy = worth.median().where(worth.count() >= 40)
    sound = close.pct_change(fill_method=None).abs().tail(252).max() <= c['jump']      # a bigger daily jump: bad price data
    ok = (busy >= c['turnover']) & (close.iloc[-1] >= c['min_price']) & sound
    if c.get('busiest'):
        ok &= busy.rank(ascending=False) <= c['busiest']
    ok = ok[ok].index
    growth, full = growth[ok].ffill(), close[ok].ffill()
    move = growth.pct_change(fill_method=None)
    if m == 'th':
        top = full.rolling(500, min_periods=450).max()
        new = lambda i: full.iloc[i] > top.iloc[i - 1] * (1 + 1e-9)
        rank = lambda s: s.rank(pct=True)
        if top.iloc[-2].isna().all():
            raise RuntimeError(f"{c['name']}: less than 2 years of prices, so no new highs can be found")
        out = {'score': rank(growth.iloc[-22] / growth.iloc[-253] - 1) + rank(-move.tail(252).std()) if len(cal) > 253 else 0.0,
               'size': 1.0, 'new': new(-1) & ~new(-2), 'high': top.iloc[-2]}
    else:
        swing = move.ewm(halflife=40, min_periods=60).std().iloc[-1] * 244 ** .5
        out = {'score': growth.iloc[-1] / growth.tail(200).mean(), 'size': (.35 / swing).clip(upper=1).fillna(0), 'new': False,
               'high': full.tail(500).max()}
    return up, pd.DataFrame({'close': close[ok].iloc[-1], **out, 'busy': busy[ok]}).dropna(subset=['score']).sort_values(
        'score', ascending=False, kind='stable')


def step(m: str, price: float) -> float:
    """Smallest price move, which sets the cheapest possible gap between buyers and sellers."""
    if m == 'us':
        return .01
    ladder = ((.1, .001), (2, .005)) if m == 'au' else ((2, .01), (5, .02), (10, .05), (25, .1), (100, .25), (200, .5), (400, 1))
    return next((s for below, s in ladder if price < below), .01 if m == 'au' else 2)


def cost(m: str, price: float, amount: float, live: bool = False) -> float:
    """Broker fee, half a price step and slippage for one order. A live fill already paid the real gap, so only the fee is left."""
    c = MARKETS[m]
    return max(c['min_fee'], c['fee'] * amount) + (0 if live else amount * (.5 * step(m, price) / price + SLIP))


def affordable(m: str, price: float, money: float, live: bool = False) -> int:
    """Most shares (in whole lots) that `money` covers, costs included."""
    c = MARKETS[m]
    n = int(money / price // c['lot']) * c['lot']
    while n > 0 and n * price + cost(m, price, n * price, live) > money:
        n -= max(c['lot'], int(n * .001) // c['lot'] * c['lot'])
    return max(n, 0)


def _worth(state: dict) -> float:
    return state['cash'] + sum(p['n'] * p['px'] for p in state['pos'].values())


def settle(m: str, state: dict, px: dict[str, pd.DataFrame], until: pd.Timestamp) -> dict:
    """Fill waiting orders at the open, credit dividends and value the account at every close to `until`."""
    c, s, fund = MARKETS[m], copy.deepcopy(state), px[MARKETS[m]['fund']]
    if not s['last']:
        s['start'] = s['last'] = until.date().isoformat()
        s['curve'] = [[s['last'], round(_worth(s), 2), 1.0]]
        return s
    after = pd.Timestamp(s['last'])
    days = fund.index[(fund.Close > 0) & (fund.index > after) & (fund.index <= until)]
    if not len(days):
        return s

    def cell(t, d, col):
        f = px.get(t)
        v = f[col].get(d) if f is not None and col in f else None
        return float(v) if v is not None and v == v else 0.0
    # Yahoo sometimes loses the volume of a whole market for a day, so then a price alone counts as traded.
    traded = lambda t, d: cell(t, d, 'Open') > 0 and (cell(t, d, 'Volume') > 0 or cell(c['fund'], d, 'Volume') == 0)

    def split(t):   # Yahoo restates old prices for later splits, so move shares to today's basis first
        f, r = px.get(t), 1.0
        if f is not None and 'Stock Splits' in f:
            for v in f['Stock Splits'][(f.index > after) & (f.index <= days[-1])]:
                r *= v if v and v == v else 1.0
        return r
    for t, p in s['pos'].items():
        k = split(t)
        if k != 1:
            p['n'] *= k
            for x in ('cost', 'px', 'hi', 'paid'):
                p[x] /= k
    for o in (s['orders'] or {}).get('list', []):
        if (k := split(o['t'])) != 1:
            o['n'], o['px'] = round(o['n'] * k), o['px'] / k

    div = {t: paid(px[t]) for t in {*s['pos'], *(o['t'] for o in (s['orders'] or {}).get('list', []))} if t in px}
    for d in days:
        day = d.date().isoformat()
        for t, p in s['pos'].items():
            for x, v in div.get(t, pd.Series(dtype=float)).items():   # Yahoo can be some days late, so look back
                x_day = x.date().isoformat()
                if d - pd.Timedelta(days=20) < x <= d and x_day > p['d'] and x_day not in p['xd']:
                    got = p['n'] * float(v) * (1 - c['tax'])
                    s['cash'] += got
                    p['got'] += got
                    p['xd'] = [*p['xd'], x_day][-8:]
        if s['orders'] and day >= s['orders']['fill_from']:
            waiting = []
            for o in sorted(s['orders']['list'], key=lambda o: o['o'] != 'SELL'):
                t, price = o['t'], cell(o['t'], d, 'Open')
                live = o.pop('live', None)
                live = live if live and live['day'] == day else None
                if live:
                    price = live['money'] / live['n'] if live['n'] else 0.0
                if o['o'] == 'SELL':
                    p = s['pos'][t]
                    if not (live['n'] if live else traded(t, d)):
                        waiting.append(o)   # halted, or nobody buying: sell at the first chance there is
                        continue
                    n = live['n'] if live and live['n'] < round(p['n']) else p['n']
                    part = n / p['n']
                    money = n * price - cost(m, price, n * price, bool(live))
                    s['cash'] += money
                    s['trades'].append({'t': t, 'b': p['d'], 's': day, 'n': round(n), 'px': round(price, 4), 'why': o['why'],
                                        'g': round(((money + p['got'] * part) / (p['spent'] * part) - 1) * 100, 1)})
                    if part == 1:
                        del s['pos'][t]
                    else:                   # too few buyers: the rest is sold on the next day
                        p.update(n=p['n'] - n, spent=p['spent'] * (1 - part), got=p['got'] * (1 - part))
                        waiting.append({**o, 'n': round(p['n'])})
                elif (live['n'] if live else traded(t, d)) and len(s['pos']) < c['hold']:
                    n = min(live['n'] if live else o['n'], affordable(m, price, s['cash'], bool(live)))
                    if n > 0 and n * price >= c['min_order']:
                        spent = n * price + cost(m, price, n * price, bool(live))
                        s['cash'] -= spent
                        s['pos'][t] = {'n': n, 'cost': spent / n, 'paid': price, 'spent': spent, 'px': price, 'hi': price, 'd': day,
                                       'seen': day, 'got': 0.0, 'xd': []}
                elif not live and not price and (d - pd.Timestamp(o['from'])).days < BUY_DAYS:
                    waiting.append(o)       # Yahoo has no prices at all for that day: buy on the next day it does
            s['orders'] = {**s['orders'], 'list': waiting, 'sent': True} if waiting else None
        for t, p in s['pos'].items():
            if v := cell(t, d, 'Close'):
                p['px'], p['hi'] = v, max(p['hi'], v)
                if traded(t, d):
                    p['seen'] = day
        s['curve'].append([day, round(_worth(s), 2), None])
        s['last'] = day
    growth = total_return(fund)
    base = growth[:s['start']].iloc[-1]      # not by exact date: Yahoo can lose that day
    for row in s['curve']:   # rewritten every time, so late dividends and splits of the fund are always right
        row[2] = round(float(growth[:row[0]].iloc[-1] / base), 5)
    s['trades'] = s['trades'][-200:]
    return s


def decide(m: str, state: dict, up: bool, rows: pd.DataFrame | None, fill_from: date, make_list: bool) -> dict:
    """Add the orders for the next open. `rows` is None on days when only the trailing sell is checked."""
    c, s = MARKETS[m], copy.deepcopy(state)
    held, old = s['pos'], (s['orders'] or {}).get('list', [])
    leaving, coming = ({o['t'] for o in old if o['o'] == x} for x in ('SELL', 'BUY'))
    out, buy_day = list(old), rows is not None and (make_list or not c['monthly'])
    s['up'] = up
    if rows is not None and c['monthly']:      # the list is renewed every week, but only bought and sold from once a month
        s['places'] = {t: i + 1 for i, t in enumerate(rows.index)}
        s['limit'], s['listed'] = max(30, int(.25 * len(rows))), len(rows)
        s['top'] = list(rows.index[:20])
        s['places'] = {t: s['places'][t] for t in {*held, *s['top']} if t in s['places']}
        s['top_at'], s['month'] = s['last'], s['last'][:7] if make_list else s['month']
    elif buy_day:
        near = (rows.close / rows.high).sort_values(ascending=False)
        s['top'] = [[t, round(float(rows.high[t]), 4), round(float(rows.close[t]), 4)] for t in near.index if t not in held][:10]
    for t, p in held.items():
        if t in leaving:
            continue
        why = 'trail' if c['trail'] and p['px'] < (1 - c['trail']) * p['hi'] else \
              'rank' if buy_day and c['monthly'] and s['places'].get(t, 9999) > s['limit'] else None
        if why:
            leaving.add(t)
            out.append({'o': 'SELL', 't': t, 'n': round(p['n']), 'px': p['px'], 'why': why, 'rank': s['places'].get(t), 'from': fill_from.isoformat(),
                        'g': round(((p['n'] * p['px'] - cost(m, p['px'], p['n'] * p['px']) + p['got']) / p['spent'] - 1) * 100, 1)})
    if buy_day and (up or not c['pause']):
        cash = s['cash'] + sum((1 if o['o'] == 'SELL' else -1) * o['n'] * o['px'] - cost(m, o['px'], o['n'] * o['px']) for o in out)
        places, room = c['hold'] - len(held) + len(leaving) - len(coming), _worth(s) / c['hold']
        picks = rows[rows.new] if not c['monthly'] else rows.head(c['hold'])
        for t, r in picks.iterrows():
            goal = room * r['size']
            if places < 1 or cash < .3 * goal:
                break
            money = min(goal, cash, .01 * r.busy)      # never more than 1% of what changes hands on a normal day
            if t in held or t in coming or goal <= 0 or money < .3 * goal:
                continue
            n = affordable(m, r.close, money)
            if n < 1 or n * r.close < c['min_order']:
                continue
            cash -= n * r.close + cost(m, r.close, n * r.close)
            places -= 1
            out.append({'o': 'BUY', 't': t, 'n': n, 'px': float(r.close), 'why': 'list' if c['monthly'] else 'high',
                        'rank': s['places'].get(t), 'g': None, 'from': fill_from.isoformat()})
    s['orders'] = {'date': s['last'], 'fill_from': fill_from.isoformat(), 'list': out, 'sent': False} if out else None
    s['message'] = {'date': s['last'], 'fill_from': fill_from.isoformat(), 'list': out, 'up': up, 'keep': len(held) - len(leaving),
                    'sent': not (len(out) > len(old) or (buy_day and c['monthly']))}
    return s


def fill(now: datetime | None = None) -> dict:
    """Trade the waiting Thai practice orders against the live bids and offers, and keep the result for tonight's `settle`.

    A buy pays the sellers' prices and a sell takes the buyers' prices, best first, like a real order sent now.
    Nothing is sent to a broker. With no orders it reads one big stock, to show that the connection works.
    """
    from app.core import order_book
    here = (now or datetime.now(timezone.utc)).astimezone(pytz.timezone(MARKETS['th']['tz']))
    if open_days('th', here.date())[0] != here.date():
        return {'skipped': 'the market is closed today'}
    day, s = here.date().isoformat(), load('th')
    orders = (s or {}).get('orders')
    due = orders['list'] if orders and orders['fill_from'] <= day else []
    if any(o.get('live') and o['live']['day'] != day for o in due):      # that day's closing prices never came
        return {'skipped': 'the last fills are not booked yet'}
    left = {o['t']: o['n'] - (o.get('live') or {'n': 0})['n'] for o in due}
    if due and not any(left.values()):
        return {'skipped': 'every order is filled'}
    books = order_book.read({code(t) for t, n in left.items() if n > 0} or {'PTT'})
    if not due:
        return {'orders': 0, 'live_prices': bool(books)}
    if not books:
        raise RuntimeError('Thailand: no live bids and offers from SETTRADE. If the market is open, practice orders use the opening price')
    for o in due:
        book = books.get(code(o['t']))
        if not book or left[o['t']] <= 0:
            continue
        n, money = order_book.take(book['offer' if o['o'] == 'BUY' else 'bid'], left[o['t']], MARKETS['th']['lot'])
        had = o.get('live') or {'n': 0, 'money': 0.0}
        o['live'] = {'day': day, 'n': had['n'] + n, 'money': had['money'] + money, 'at': here.strftime('%H:%M')}
    save('th', s)
    return {'orders': len(due), 'live_prices': True, 'fills': [
        {'order': o['o'], 'stock': code(o['t']), 'wanted': o['n'], 'filled': o['live']['n'],
         'price': round(o['live']['money'] / o['live']['n'], 4) if o['live']['n'] else None} for o in due if o.get('live')]}


# ── Discord ───────────────────────────────────────────────────────────────────
def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B')}"


def _price(x: float) -> str:
    return f'{x:,.3f}' if x < 1 else f'{x:,.2f}'


@lru_cache
def _closed(m: str) -> list:
    return sorted({d for rule in CLOSED[m] for d in rule.dates(pd.Timestamp('2026-01-01'), pd.Timestamp('2045-12-31'))})


def open_days(m: str, start: date, n: int = 1) -> list[date]:
    """The next n trading days, start included."""
    return [d.date() for d in pd.bdate_range(start, periods=n, freq='C', holidays=_closed(m))]


def _clock(tz: str, d: date, hour: int, minute: int) -> datetime:
    return pytz.timezone(tz).localize(datetime(d.year, d.month, d.day, hour, minute))


def opens_at(m: str, fill_from: str) -> datetime:
    """When orders can be placed."""
    return _clock(MARKETS[m]['tz'], open_days(m, date.fromisoformat(fill_from))[0], *MARKETS[m]['open'])


def share(state: dict, o: dict) -> float:
    """An order as a percentage of the account, so it fits an account of any size."""
    return max(.1, round(100 * o['n'] * o['px'] / _worth(state), 1))


def _share(state: dict, o: dict) -> str:
    return f'{share(state, o):g}%'      # 6.6%, not 7%: fifteen orders of 7% would be more than the account


def build_embeds(m: str, state: dict, late: bool = False) -> list[dict]:
    """One red block with the sells and one green block with the buys, or a grey one when there are no orders."""
    from output.notifications import get_chart_url
    c, msg = MARKETS[m], state['message']
    opens = opens_at(m, msg['fill_from'])
    place = opens.date().isoformat()
    again = lambda o: f"\nTold before, for {_day(opens_at(m, o['from']).date().isoformat())}. Skip it if you did it." if o['from'] < msg['fill_from'] else ''
    rank = lambda o: f"rank {o['rank']}" + (f" of {state['listed']}" if state.get('listed') else '') if o['rank'] else 'left the list'
    sells, buys = [], []
    for o in msg['list']:
        if o['o'] == 'SELL':
            why = f"{round(c['trail'] * 100)}% below its high" if o['why'] == 'trail' else rank(o)
            sells.append(f"**{code(o['t'])}** · all you own · {why} · result {'−' if o['g'] < 0 else '+'}{abs(o['g']):.0f}%{again(o)}")
        else:
            name = state['names'].get(o['t'], '')
            label = f"**{code(o['t'])}**" + (f' {name}' if name.upper() != code(o['t']) else '')
            buys.append(f"{label.strip()} · {_share(state, o)} of account · {'new 2-year high' if o['why'] == 'high' else rank(o)}{again(o)}")
    blocks = [{'title': f"{dot} {c['name']}: {word} on {_day(place)}", 'description': '\n'.join(lines), 'color': color}
              for dot, word, lines, color in (('🔴', 'sell', sells, 0xf23f43), ('🟢', 'buy', buys, 0x23a55a)) if lines]
    if not blocks:
        blocks = [{'title': f"⚪ {c['name']}: no orders", 'description': '', 'color': 0x80848e}]
    if late:
        blocks[0]['description'] = f"**This message is late.** These orders were for the open on {_day(place)}.\n\n{blocks[0]['description']}"
    end = []
    if c['pause'] and not msg['up']:
        end.append(f"No buys while the {c['fund_name']} is below its 200-day average.")
    if msg['keep']:
        end.append(f"Keep {'the other' if msg['list'] else 'all'} {msg['keep']} stock{'' if msg['keep'] == 1 else 's'}.")
    if msg['list'] and not late:      # Discord turns <t:...> into the reader's own time
        end.append(f"From {c['open'][0]}:{c['open'][1]:02d} {c['tz'].split('/')[1].replace('_', ' ')} time. For you: <t:{int(opens.timestamp())}:f>. If the market is closed, use the next open day.")
    end.append(f'[Open the page]({get_chart_url()})')
    blocks[-1]['description'] = (blocks[-1]['description'] + '\n\n' + '\n'.join(end)).strip()
    blocks[-1]['footer'] = {'text': 'Practice money' if m == 'th' else 'Information only'}
    return [{**b, 'title': b['title'][:256], 'description': b['description'][:4000]} for b in blocks]


def webhook(m: str) -> str:
    """Two channels: Thai orders, and news for everything else."""
    from app.config import MARKET_WEBHOOKS
    return MARKET_WEBHOOKS['th' if m == 'th' else 'news']


def _send(m: str, embeds: list[dict]) -> None:
    from output.notifications import _persist_notification_event
    try:
        r = requests.post(webhook(m), json={'username': 'Thai signal' if m == 'th' else 'Market news', 'embeds': embeds}, timeout=10)
        error = None if r.status_code in (200, 204) else f'Discord answered {r.status_code}'
    except requests.RequestException as e:
        error = type(e).__name__   # never str(e): it contains the webhook link
    _persist_notification_event('discord', f'market_{m}', ' + '.join(e.get('title', 'Weekly summary') for e in embeds), {'embeds': embeds}, error is None, error)
    if error:
        raise RuntimeError(f"{MARKETS[m]['name'] if m in MARKETS else 'News'} message not sent: {error}")


def send_test(m: str) -> None:
    if not webhook(m):
        raise RuntimeError(f'DISCORD_WEBHOOK_{m.upper()} is not set, so nothing was sent')
    _send(m, [{'title': f"TEST: {'Thai orders' if m == 'th' else 'market news'} will arrive here", 'color': 0x80848e,
               'description': 'This channel is connected. No orders in this message.'}])


# ── Entry points ──────────────────────────────────────────────────────────────
def _post(m: str, state: dict, here: datetime) -> bool:
    """Send the waiting message, if there is one and the channel is connected."""
    msg = state.get('message')
    if not msg or msg['sent']:
        return False
    if msg['list'] and not msg.get('popped') and here < opens_at(m, msg['fill_from']):
        from app.core import push
        push.orders(m, state)
        msg['popped'] = True
        save(m, state)          # before Discord: if that fails, the next try must not send this one again
    if webhook(m):
        _send(m, build_embeds(m, state, late=here >= opens_at(m, msg['fill_from'])))
    msg['sent'] = True
    save(m, state)
    return bool(webhook(m))


def run(m: str, now: datetime | None = None) -> dict:
    """Check one market after its close. Safe to call again: a finished day is never done twice."""
    c = MARKETS[m]
    here = (now or datetime.now(timezone.utc)).astimezone(pytz.timezone(c['tz']))
    today = here.date()
    until = pd.Timestamp(today if (here.hour, here.minute) >= c['ready'] else today - timedelta(days=1))
    s = load(m) or new_state(m)
    was_late = s.get('late')
    back = today - timedelta(days=1150 if m == 'th' else 460)      # a 2-year high needs more history than a 200-day average
    fund = calendar(m, prices([c['fund'], *c['always']], min(date.fromisoformat(s['start'] or today.isoformat()) - timedelta(days=15), back)))
    cal = fund.index[(fund.Close > 0) & (fund.index <= until)]
    at = cal[-1]
    if s['last'] and at <= pd.Timestamp(s['last']):
        return {'skipped': f"no new prices since {s['last']}", 'sent': _post(m, s, here)}

    try:
        _post(m, s, here)       # orders Discord missed all of last evening: send them before new ones replace them
    except RuntimeError as e:
        log.warning('%s', e)

    in_month = int((cal >= at.replace(day=1)).sum())
    make_list = c['monthly'] and CHECK_DAY <= in_month <= LAST_CHECK_DAY and s['month'] != at.date().isoformat()[:7]
    look = c['monthly'] and not make_list and (s.get('top_at') or '') < (at.date() - timedelta(days=6)).isoformat()
    full = make_list or look or not c['monthly']
    mine = {*s['pos'], *(o['t'] for o in (s['orders'] or {}).get('list', []))}
    # The stock list is renewed once a week, so a failed download on the day it is needed does no harm.
    stale = (s.get('universe_at') or '') < (today - timedelta(days=6)).isoformat()
    if stale or full:
        try:
            s['universe'], s['universe_at'] = universe(m), today.isoformat()
        except Exception as e:
            if full and not s.get('universe'):
                if not look:
                    raise
                look = full = False    # only the weekly look at the list: try again tomorrow
            log.warning('%s: keeping the saved stock list (%s)', c['name'], e)
    names = s['universe'] if full else {}
    px = prices({*names, *mine}, back) if names or mine else {}
    # Missing for a few days is a download problem. Missing for weeks means delisted: keep the last price, the page says so.
    lost = sorted(code(t) for t, p in s['pos'].items() if t not in px and (today - date.fromisoformat(p['seen'])).days <= WAIT_DAYS)
    if lost:
        raise RuntimeError(f"{c['name']}: no prices for {', '.join(lost)}; not guessing a sell")
    busy = list(names) or list(mine)
    ready = sum(t in px and at in px[t].index and px[t].Close[at] > 0 for t in busy)
    if busy and ready < (.85 if names else .5) * len(busy):
        first_time, s['late'] = s['late'] != at.date().isoformat(), at.date().isoformat()
        save(m, s)
        if first_time and m == 'th':
            from app.core import push
            push.late(next_check(m, s, here))
        if first_time and webhook(m):      # silence would look like "nothing to do"
            _send(m, [{'title': f"🟠 {c['name']}: prices are late, don't trade yet", 'color': 0xf0b232,
                       'description': f"Prices of {_day(s['late'])} have not all arrived. It checks again by itself.\n\n"
                                      'New orders come here as usual. No new message means nothing to do.'}])
        raise RuntimeError(f"{c['name']}: prices of {at.date()} are late ({ready} of {len(busy)} stocks). No orders were made")
    px[c['fund']] = fund
    s = settle(m, s, px, at)
    s['names'] = {**s['names'], **{t: names[t] for t in names}}
    if full:
        up, rows = read(m, px, at)
        if len(rows) < 30 and look:
            rows = None             # only the weekly look at the list: keep the old one and try again tomorrow
        elif len(rows) < 30:
            raise RuntimeError(f"{c['name']}: only {len(rows)} stocks qualified; not making orders")
    else:
        growth = total_return(fund)[:at]
        up, rows = bool(growth.iloc[-1] > growth.tail(200).mean()), None
    s = decide(m, s, up, rows, today if (here.hour, here.minute) < c['open'] else today + timedelta(days=1), make_list)
    shown = {*s['pos'], *(o['t'] for o in s['message']['list']), *(t['t'] for t in s['trades']), *(t if isinstance(t, str) else t[0] for t in s['top'])}
    s['names'], s['late'], s['checked'] = {t: n for t, n in s['names'].items() if t in shown}, None, here.isoformat(timespec='minutes')
    save(m, s)
    try:
        from app.core.news import record_orders
        record_orders(m, s)
    except Exception as e:      # the record must never stop an order from being sent
        log.warning('%s: orders not written to the record (%s)', c['name'], type(e).__name__)
    if m == 'th' and was_late and s['message']['sent']:      # the warning is over and nothing new follows it
        from app.core import push
        push.solved()
    sent = _post(m, s, here)
    return {'stocks_scanned': len(px) - 1, 'signals_found': len(s['message']['list']), 'day': s['last'], 'list': make_list, 'sent': sent}


def next_check(m: str, state: dict | None, now: datetime) -> str:
    """When the next orders can come, in UTC: tonight for Thailand, the monthly list for the others."""
    c, last = MARKETS[m], (state or {}).get('last') or ''
    here = now.astimezone(pytz.timezone(c['tz']))
    if c['monthly'] and not (state or {}).get('late'):
        first = here.date().replace(day=1)
        months = [first, (first + timedelta(days=32)).replace(day=1)]
        days = [d for f in months if (state or {}).get('month') != f.isoformat()[:7] for d in open_days(m, f, LAST_CHECK_DAY)[CHECK_DAY - 1:]]
    else:
        days = open_days(m, here.date(), 3)
    for d in days:
        for at in c['checks']:
            t = _clock(c['tz'], d, *map(int, at.split(':')))
            if t > here and d.isoformat() > last:
                return t.astimezone(timezone.utc).isoformat()
    return ''


def view(m: str, now: datetime | None = None) -> dict:
    """What the page shows for one market. Reads the database only, so it is always quick."""
    c, s, now = MARKETS[m], load(m), now or datetime.now(timezone.utc)
    out = {'name': c['name'], 'cur': c['cur'], 'fund': c['fund_name'], 'info': m != 'th', 'monthly': c['monthly'], 'trail': c['trail'], 'places': c['hold'],
           'discord': bool(webhook(m)), 'next': next_check(m, s, now), 'started': bool(s and s['start']), 'late': s['late'] if s else None}
    if not out['started']:
        return out
    name, gone = lambda t: s['names'].get(t, ''), {o['t'] for o in (s['orders'] or {}).get('list', []) if o['o'] == 'SELL'}
    place, worth = lambda t: s['places'].get(t), _worth(s)
    out.update({
        'as_of': s['last'], 'start': s['start'], 'up': s['up'], 'buying': bool(s['up'] or not c['pause']), 'cash': round(100 * s['cash'] / worth, 1),
        'limit': s['limit'], 'listed': s.get('listed'), 'top_at': s.get('top_at'),
        'curve': [[d, round((v / c['start'] - 1) * 100, 2), round((f - 1) * 100, 2)] for d, v, f in s['curve']],
        'orders': None if not s['orders'] else {'date': s['orders']['date'], 'opens': opens_at(m, s['orders']['fill_from']).astimezone(timezone.utc).isoformat(), 'list': [
            {**{k: o[k] for k in ('o', 'px', 'why', 'rank', 'from')}, 't': code(o['t']), 'nm': name(o['t']), 'pct': share(s, o)} for o in s['orders']['list']]},
        'hold': [{'t': code(t), 'nm': name(t), 'd': p['d'], 'px': p['paid'], 'now': p['px'], 'pct': round(100 * p['n'] * p['px'] / worth, 1),
                  'g': round(((p['n'] * p['px'] + p['got']) / p['spent'] - 1) * 100, 1), 'hi': p['hi'],
                  'line': (1 - c['trail']) * p['hi'] if c['trail'] else None, 'rank': place(t), 'selling': t in gone,
                  'quiet': (date.fromisoformat(s['last']) - date.fromisoformat(p['seen'])).days > WAIT_DAYS} for t, p in s['pos'].items()],
        'top': [{'t': code(t), 'nm': name(t), 'rank': i + 1, 'held': t in s['pos']} for i, t in enumerate(s['top'][:c['hold']])] if c['monthly'] else
               [{'t': code(t), 'nm': name(t), 'high': h, 'now': p} for t, h, p in s['top']],
        'trades': [{**t, 't': code(t['t']), 'nm': name(t['t'])} for t in s['trades'][-30:][::-1]],
    })
    return out


_drawn: dict[str, tuple[float, list]] = {}


def candles(ticker: str, last: str = '') -> list:
    """About three years of daily prices for a chart, kept for an hour. `last` is the newest day it should have."""
    kept = _drawn.get(ticker)
    if not kept or time.time() - kept[0] > 3600:
        frame = prices([ticker], date.today() - timedelta(days=1100)).get(ticker)
        if frame is None:
            return []
        frame = frame[(frame.Close > 0) & (frame.Open > 0)]
        if len(frame) and frame.index[-1].date().isoformat() < last:
            try:
                new = _last_day([ticker]).get(ticker)
                if new is not None and new.index[0] > frame.index[-1]:
                    frame = pd.concat([frame[new.columns], new])
            except Exception as e:           # the chart opens without that day
                log.warning('%s: last day not read (%s)', ticker, type(e).__name__)
        kept = (time.time(), [[d.date().isoformat(), *(round(float(x), 4) for x in r)] for d, *r in frame[['Open', 'High', 'Low', 'Close']].itertuples()])
        if len(_drawn) > 200:
            _drawn.clear()
        _drawn[ticker] = kept
    return kept[1]


_moves: dict[str, tuple[float, set, dict | None]] = {}
_asking = threading.Lock()


def _last_day(tickers: list[str]) -> dict[str, pd.DataFrame]:
    """The last trading day from 5-minute prices: for some hours after the close, Yahoo's daily list lacks that day."""
    import yfinance as yf
    raw = yf.download(sorted(set(tickers)), period='1d', interval='5m', auto_adjust=False, group_by='ticker', progress=False, threads=8, ignore_tz=True)
    have = set(raw.columns.get_level_values(0)) if len(raw) else set()
    out = {}
    for t in have & set(tickers):
        f = raw[t].dropna(subset=['Close'])
        if len(f):
            day = f.index[-1].normalize()
            f = f[f.index >= day]
            out[t] = pd.DataFrame({'Open': f.Open.iloc[0], 'High': f.High.max(), 'Low': f.Low.min(), 'Close': f.Close.iloc[-1]}, index=[day])
    return out


def moves(m: str) -> dict:
    """How the stocks on the page are doing, for information only: no order ever looks at this. Kept for 10 minutes.

    Per stock: d (change on `day`), m1 and m3 (1 and 3 months), rs (1 to 99 against the market fund, the Macro page's formula).
    """
    from app.core.macro import _asset_stats
    c, want = MARKETS[m], shown(m)
    if not want:
        return {'day': None, 'today': False, 'market': None, 'stocks': {}}
    with _asking:       # many visitors at once ask Yahoo only once
        kept = _moves.get(m)
        if kept and kept[1] == set(want) and time.time() - kept[0] < (600 if kept[2] else 60):
            if not kept[2]:
                raise RuntimeError(f"{c['name']}: prices did not load a moment ago")
            return kept[2]
        _moves[m] = (time.time(), set(want), None)      # until it works: the others in the queue don't wait for Yahoo too
        px = prices([c['fund'], *want.values()], date.today() - timedelta(days=130))
        close = {t: f.Close[f.Close > 0] for t, f in px.items()}
        bench = close.get(c['fund'])
        if bench is None or len(bench) < 2:
            raise RuntimeError(f"{c['name']}: no prices for the {c['fund_name']}")
        if bench.index[-1] < pd.Timestamp(load(m)['last']):
            for t, s in _last_day([c['fund'], *want.values()]).items():
                if t in close and len(close[t]) and s.index[0] > close[t].index[-1]:
                    close[t] = pd.concat([close[t], s.Close])
            bench = close[c['fund']]
        last = max(s.index[-1] for s in close.values() if len(s))

        def one(s) -> dict | None:
            if s is None or len(s) < 2:
                return None
            def since(months):
                old = s[:last - pd.DateOffset(months=months)]
                return round((s.iloc[-1] / old.iloc[-1] - 1) * 100, 1) if len(old) else None
            got = _asset_stats(s, bench)
            fresh = (last - s.index[-1]).days <= WAIT_DAYS      # halted for weeks: no strength
            return {'px': got['last'], 'd': got['chg'] if s.index[-1] == last else None, 'm1': since(1), 'm3': since(3),
                    'rs': round(got['rsm_hist'][-1]) if got['rsm_hist'] and fresh else None}

        rows = {t: one(close.get(ticker)) for t, ticker in want.items()}
        out = {'day': last.date().isoformat(), 'today': last.date() == datetime.now(pytz.timezone(c['tz'])).date(),
               'market': {**one(bench), 'rs': None}, 'stocks': {t: r for t, r in rows.items() if r}}
        _moves[m] = (time.time(), set(want), out)
        return out


def shown(m: str) -> dict[str, str]:
    """{code: ticker} of the stocks on the page. Only these get a chart, so the site can't be used to download anything else."""
    s = load(m)
    if not s:
        return {}
    listed = [*s['pos'], *(o['t'] for o in (s['orders'] or {}).get('list', [])), *(t if isinstance(t, str) else t[0] for t in s['top'])]
    return {code(t): t for t in listed}
