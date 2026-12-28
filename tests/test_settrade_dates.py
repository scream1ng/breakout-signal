"""SETTRADE stamps bars in real epoch time; the app must read them as Bangkok dates."""
import importlib
import sys
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from app.core import data as core_data
from app.core.intraday_backtest import _is_scan_bar, _normalize_intraday
from app.core.macro import _fetch_set_close
from app.core.rsm import calc_rsm_series

DAYS = pd.bdate_range(end='2026-12-28', periods=120)          # ends Monday; that bar is "today"
STOCK = 10 * np.exp(np.cumsum(np.random.default_rng(1).normal(0.002, 0.03, 120)))
INDEX = 1400 * np.exp(np.cumsum(np.random.default_rng(2).normal(0, 0.01, 120)))


def _epoch(bkk_times):
    return [int(t.timestamp()) for t in pd.DatetimeIndex(bkk_times).tz_localize('Asia/Bangkok')]


class Market:
    today_included = True

    def get_candlestick(self, symbol, interval, limit):
        if interval == '5m':
            t = pd.date_range('2026-12-28 10:00', '2026-12-28 12:25', freq='5min')
            c = np.full(len(t), 10.0)
        else:
            t, c = DAYS, (INDEX if symbol == '.SET' else STOCK)
            if not self.today_included:
                t, c = t[:-1], c[:-1]
        return dict(time=_epoch(t), open=c, high=c, low=c, close=c, volume=np.full(len(c), 1e6))


@pytest.fixture
def market(monkeypatch, tmp_path):
    m = Market()
    monkeypatch.setattr('app.core.settrade_client.get_market_data', lambda: m)
    monkeypatch.setattr(core_data, 'CACHE_DIR', str(tmp_path))
    return m


def test_daily_bars_get_the_real_trading_date(market):
    df = core_data.load_ticker('AAA.BK', force=True)
    assert list(df.index) == list(DAYS)
    assert set(df.index.dayofweek) == {0, 1, 2, 3, 4}         # no Sunday candles
    assert list(core_data.load_benchmark({}, force=True).index) == list(DAYS)


def test_macro_map_dates_stay_right(market):
    assert list(_fetch_set_close().index) == list(DAYS)       # it also shifts by 7h; must not move twice


def test_five_minute_bars_are_bangkok_clock_time(market):
    df = core_data.load_intraday_ticker('AAA.BK', force=True)
    assert df.index[0] == pd.Timestamp('2026-12-28 10:00')
    assert any(_is_scan_bar(t) for t in _normalize_intraday(df).index)


@pytest.mark.parametrize('today_included', [True, False])
def test_intraday_rsm_matches_the_end_of_day_formula(market, monkeypatch, today_included):
    market.today_included = today_included
    monkeypatch.setattr(sys, 'argv', ['intraday.py'])
    intraday = importlib.import_module('intraday')
    got = intraday.build_live_rsm_map(['AAA.BK'], {'AAA.BK': dict(close=STOCK[-1])}, datetime(2026, 12, 28, 11, 0))
    # when today's index bar is not published yet, the live code uses the last index close
    idx = INDEX if today_included else np.append(INDEX[:-1], INDEX[-2])
    assert got['AAA.BK'] == pytest.approx(calc_rsm_series(STOCK, idx)[-1])
