"""
app/core/live_backtest.py — backtest of the paper-trading rules, day by day
===========================================================================
Uses paper_trader's own buy and exit functions, one shared cash account, and only what was
known at the time:
  • levels, ATR, stretch and the SET filter come from the previous close (= the EOD watchlist)
  • every breakout that is touched counts, also the ones that fall back the same day
  • every stock is tested, and it must pass the scanner's price and trading-volume limits on
    the day before the buy, not today

The old per-stock simulation (exit.py) buys at the level, but only on days that closed above
it on 2x volume. That is not known until the close, so its profit cannot be earned.

Daily prices cannot show which 15-minute scan bought, so the buy price is taken halfway
between the first price that met the rules and the close.
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from app.core import paper_trader
from app.core.entry import detect_pivots
from app.core.exit import set_tick
from app.core.rsm import calc_live_rsm, calc_rsm_series

STATE_KEY = 'live_backtest'
WARMUP = 75                 # bars before the first trade: SET SMA50 plus its 20-day slope


def prepare(df: pd.DataFrame, bench: pd.Series) -> pd.DataFrame:
    df = df[['Open', 'High', 'Low', 'Close', 'Volume']].copy()
    df.index = pd.to_datetime(df.index).normalize()
    c, prev = df.Close, df.Close.shift()
    df['BENCH'] = bench.reindex(df.index, method='ffill')
    df['RSM'] = calc_rsm_series(c.values, df.BENCH.values)
    df['SMA50'] = c.rolling(50).mean()
    df['ATR'] = pd.concat([df.High - df.Low, (df.High - prev).abs(), (df.Low - prev).abs()], axis=1).max(axis=1).rolling(14).mean()
    df['TURNOVER'] = c * df.Volume.rolling(10).mean()
    return df


def find_touches(df: pd.DataFrame, cfg: dict) -> dict[int, float]:
    """{bar: level} for every day the price reached a level that was waiting at the previous close."""
    out: dict[int, float] = {}
    pivot_cfg = {'rsm_min': cfg.get('rs_momentum_min', 80), 'rvol_min': cfg.get('rvol_min', 2.0)}
    close, high = df.Close.values, df.High.values
    for strength in (cfg.get('psth_fast', 3), cfg.get('psth_slow', 9)):
        _, hz, tl, _ = detect_pivots(df, strength, np.ones(len(df)), pivot_cfg)
        # The first points of a line are its pivots and the bar that confirmed them: not tradable yet.
        for lines, known_from in ((hz, 2), (tl, 3)):
            for xs, ys in lines:
                for k in range(known_from, len(xs)):
                    x, y = xs[k], ys[k - 1]      # the watchlist holds the line's value at the previous close
                    if close[x - 1] <= y and high[x] >= y + set_tick(y):
                        out[x] = min(y, out.get(x, y))
    return out


def signals(ticker: str, df: pd.DataFrame, cfg: dict) -> list[tuple[pd.Timestamp, dict]]:
    """[(day, signal for paper_trader.buy_decision)]. Whether to buy never depends on that day's close."""
    rows, rsm_min = [], cfg.get('rs_momentum_min', 80)
    for x, level in find_touches(df, cfg).items():
        p = x - 1
        close, sma50, atr = (float(df[c].iloc[p]) for c in ('Close', 'SMA50', 'ATR'))
        if (x < WARMUP or not atr > 0 or not close > sma50 or close < cfg.get('min_price', 0.5)
                or not df.TURNOVER.iloc[p] >= cfg.get('min_turnover', 0)
                or not np.nanmax(df.RSM.values[max(0, p - 59):x]) >= rsm_min - 5):
            continue   # would not have been on the watchlist
        if ((level - sma50) / sma50) / (atr / level) > 4:
            continue   # overextended
        rsm_at = lambda price: calc_live_rsm(df.Close.values[:x], df.BENCH.values[:x], price)
        low, top = max(level + set_tick(level), float(df.Open.iloc[x])), float(df.High.iloc[x])
        if rsm_at(top) < rsm_min:
            continue   # never strong enough that day
        if rsm_at(low) < rsm_min:   # the scan keeps looking: it buys once the price is high enough for the RSM rule
            for _ in range(20):
                mid = (low + top) / 2
                low, top = (low, mid) if rsm_at(mid) >= rsm_min else (mid, top)
            low = top
        price = (low + max(float(df.Close.iloc[x]), low)) / 2
        rows.append((df.index[x], dict(ticker=ticker, ticker_full=ticker, close=price, atr=atr, rsm=rsm_at(price),
                                       level=level, criteria='RSM')))
    return rows


def run(frames: dict[str, pd.DataFrame], bench: pd.Series, cfg: dict, start=None) -> dict:
    """Replay every day through paper_trader. `frames` = {ticker: OHLCV}, `bench` = SET closes."""
    bench = bench.copy()
    bench.index = pd.to_datetime(bench.index).normalize()
    bench = bench[~bench.index.duplicated()].sort_index()
    sma = bench.rolling(50).mean()
    market_up = ((bench > sma) & (sma > sma.shift(20))).shift(1, fill_value=False)   # yesterday's EOD decision
    days = bench.index[WARMUP:]
    if start is not None:
        days = days[days >= pd.Timestamp(start)]
    if not len(days):
        raise RuntimeError('Not enough SET index history for the backtest')

    data = {t: prepare(f, bench) for t, f in frames.items() if f is not None and len(f) > WARMUP}
    todo: dict[pd.Timestamp, list[dict]] = {}
    for t in sorted(data):
        for day, s in signals(t, data[t], cfg):
            todo.setdefault(day, []).append(s)
    where = {t: {d: i for i, d in enumerate(f.index)} for t, f in data.items()}

    store, curve = {'open': [], 'closed': []}, []
    for day in days:
        now = datetime.combine(day.date(), datetime.min.time())
        for s in todo.get(day, []):
            paper_trader.buy_decision(s, bool(market_up[day]), store, cfg, now)
        prices = {}
        for p in store['open']:
            i = where[p['ticker']].get(day)
            if i is not None:
                f = data[p['ticker']]
                prices[p['ticker']] = {'close': float(f.Close.iloc[i]), 'trail': float(f.SMA50.iloc[i]),
                                       'bars_since_entry': i - where[p['ticker']][pd.Timestamp(p['entry_date'])]}
        store['open'], closed = paper_trader.check_exits(store['open'], prices, now, cfg)
        store['closed'] += closed
        curve.append((day, paper_trader.portfolio_summary(store['open'], store['closed'], cfg)['equity']))
    return _report(store, pd.Series(dict(curve)), bench, len(data), cfg)


def _report(store: dict, equity: pd.Series, bench: pd.Series, n_stocks: int, cfg: dict) -> dict:
    capital = cfg.get('capital', 100_000)
    rows: dict[str, dict] = {}
    done = store['closed']
    for t in [*done, *store['open']]:
        r = rows.setdefault(t['ticker'].replace('.BK', ''), {'trades': 0, 'wins': 0, 'open': 0, 'pnl': 0.0, 'win': [], 'loss': []})
        if t['status'] == 'open':
            r['open'] += 1
            r['pnl'] += t['realized_pnl'] + (t['current_close'] - t['entry_price']) * t['shares_remaining']
            continue
        r['trades'] += 1
        r['pnl'] += t['total_pnl']
        (r['win'] if t['total_pnl'] > 0 else r['loss']).append(t['pnl_pct'])
    mean = lambda v: round(float(np.mean(v)), 2) if len(v) else None
    wins = [t['pnl_pct'] for t in done if t['total_pnl'] > 0]
    losses = [t['pnl_pct'] for t in done if t['total_pnl'] <= 0]
    span = bench[equity.index[0]:equity.index[-1]]
    peak = equity.cummax().clip(lower=capital)
    return {
        'from': equity.index[0].date().isoformat(), 'to': equity.index[-1].date().isoformat(),
        'overall': {
            'n_stocks': n_stocks, 'n_trades': len(done), 'n_open': len(store['open']),
            'wr': round(len(wins) / len(done) * 100, 1) if done else 0,
            'pnl_pct': round((float(equity.iloc[-1]) / capital - 1) * 100, 2),
            'set_pct': round((float(span.iloc[-1]) / float(span.iloc[0]) - 1) * 100, 2),
            'worst_drop': round(float((equity / peak - 1).min()) * 100, 1),
            'avg_win': mean(wins), 'avg_loss': mean(losses),
        },
        'rows': sorted(({'ticker': t, 'trades': r['trades'], 'open': r['open'],
                         'wr': round(len(r['win']) / r['trades'] * 100, 1) if r['trades'] else None,
                         'avg_win': mean(r['win']), 'avg_loss': mean(r['loss']),
                         'pnl_pct': round(r['pnl'] / capital * 100, 2)} for t, r in rows.items()),
                       key=lambda r: -r['pnl_pct']),
    }
