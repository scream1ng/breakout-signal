from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.core import live_backtest as lb
from config import CFG

DAYS = pd.bdate_range('2026-01-05', periods=140)
CFG_T = {**CFG, 'capital': 100_000}


def rising_set(step=0.2):
    return pd.Series(1000 + step * np.arange(len(DAYS)), index=DAYS)


def stock(break_close=None, after=None):
    """Climbs to a high of 12.2 at bar 100, drifts down just below it, then day 115 trades up to 12.5."""
    c = np.concatenate([np.linspace(8, 10.6, 95), np.linspace(10.9, 11.9, 6), np.linspace(11.75, 11.5, 14), np.full(25, after or 12.4)])
    c[115] = break_close or 12.4
    df = pd.DataFrame({'Open': c - .02, 'High': c + .3, 'Low': c - .3, 'Close': c, 'Volume': 1e7}, index=DAYS)
    df.loc[DAYS[115], ['Open', 'High', 'Low']] = [11.6, 12.5, 11.4]
    return df


def test_buys_on_the_breakout_day_between_level_and_close():
    out = lb.run({'AAA.BK': stock()}, rising_set(), CFG_T)
    assert out['overall']['n_open'] + out['overall']['n_trades'] == 1 and out['rows'][0]['ticker'] == 'AAA'
    (day, s), = [r for r in lb.signals('AAA.BK', lb.prepare(stock(), rising_set()), CFG_T) if r[0] == DAYS[115]]
    assert s['level'] == pytest.approx(12.2) and 12.2 < s['close'] < 12.4


def test_a_breakout_that_fails_the_same_day_is_still_bought():
    failed = stock(break_close=11.7, after=9.0)
    out = lb.run({'AAA.BK': failed}, rising_set(), CFG_T)
    assert out['overall']['n_trades'] == 1 and out['overall']['pnl_pct'] < 0      # the old backtest never saw this loss


def test_signals_do_not_change_when_later_prices_change():
    df, later = stock(), stock()
    later.loc[DAYS[116]:, ['Open', 'High', 'Low', 'Close']] = 50.0
    pick = lambda f: [r for r in lb.signals('AAA.BK', lb.prepare(f, rising_set()), CFG_T) if r[0] <= DAYS[115]]
    assert pick(df) and pick(df) == pick(later)


def test_level_is_tried_again_on_a_later_day():
    df = stock()
    df.loc[DAYS[108], 'High'] = 12.4                           # touched, closed back below: the level stays
    assert {108, 115} <= set(lb.find_touches(lb.prepare(df, rising_set()), CFG_T))


def test_the_close_never_decides_whether_to_buy():
    strong, weak = stock(break_close=12.45), stock(break_close=11.5)
    for f in (strong, weak):
        f.loc[DAYS[115], ['Open', 'High', 'Low']] = [11.6, 12.5, 11.4]
    pick = lambda f: [d for d, _ in lb.signals('AAA.BK', lb.prepare(f, rising_set()), CFG_T) if d <= DAYS[115]]
    assert pick(strong) == pick(weak) and DAYS[115] in pick(strong)


def test_falling_line_uses_the_value_known_the_evening_before(monkeypatch):
    df = lb.prepare(stock(), rising_set())
    monkeypatch.setattr(lb, 'detect_pivots', lambda *a: ([], [], [([90, 100, 113, 114, 115], [13.0, 12.6, 12.3, 12.2, 12.0])], []))
    assert lb.find_touches(df, CFG_T)[115] == 12.2


def test_no_buys_while_set_is_falling():
    out = lb.run({'AAA.BK': stock()}, rising_set(-1.0), CFG_T)
    assert out['overall']['n_trades'] == out['overall']['n_open'] == 0 and out['overall']['pnl_pct'] == 0


def test_market_filter_uses_the_day_before():
    bench = rising_set()
    bench.iloc[115:] = 500.0                                   # crashes on the breakout day itself
    out = lb.run({'AAA.BK': stock()}, bench, CFG_T)
    assert out['overall']['n_trades'] + out['overall']['n_open'] == 1


def test_one_account_never_spends_more_than_it_has():
    frames = {f'S{i:02d}.BK': stock() for i in range(60)}
    out = lb.run(frames, rising_set(), CFG_T)
    assert 0 < len(out['rows']) < 60


def test_a_stock_that_was_too_quiet_on_the_day_is_not_bought():
    quiet = stock()
    quiet.loc[:DAYS[114], 'Volume'] = 1000                     # became busy only after the breakout
    out = lb.run({'AAA.BK': quiet}, rising_set(), CFG_T)
    assert out['overall']['n_trades'] == out['overall']['n_open'] == 0


def test_scanner_can_return_every_share(monkeypatch):
    from app.core import scanner
    rows = [['STRONG', '', '', 10, 1e7, 9, 1], ['WEAK', '', '', 10, 1e7, 11, 1], ['THIN', '', '', 10, 10, 9, 1]]
    class R:
        raise_for_status = lambda self: None
        json = lambda self: {'data': [{'d': r} for r in rows]}
    monkeypatch.setattr(scanner.requests, 'post', lambda *a, **k: R())
    names = lambda **k: [s['ticker'] for s in scanner.fetch_tv_stocks(CFG, **k)]
    assert names() == ['STRONG.BK'] and names(prescreen=False) == ['STRONG.BK', 'WEAK.BK', 'THIN.BK']
