from __future__ import annotations

import pandas as pd
from fastapi.testclient import TestClient

import main_app
import mcp_server
from app.api import financials


def _frame(rows, periods):
    return pd.DataFrame(rows, index=pd.to_datetime(periods)).T


class FakeTicker:
    def __init__(self, *_):
        q = ['2026-09-30', '2026-06-30', '2025-09-30']
        self.quarterly_income_stmt = _frame(
            {'Operating Revenue': [300e6, 250e6, 200e6], 'Net Income': [15e6, float('nan'), 10e6]}, q)
        self.quarterly_balance_sheet = _frame({'Total Debt': [50e6, 40e6, 30e6]}, q)
        self.quarterly_cashflow = pd.DataFrame()
        self.income_stmt = self.balance_sheet = self.cashflow = pd.DataFrame()
        self.calendar = {}


def test_financials_merges_statements_and_leaves_gaps_out(monkeypatch):
    monkeypatch.setattr(financials.yf, 'Ticker', FakeTicker)
    with TestClient(main_app.app) as client:
        d = client.get('/api/financials/TU').json()
    assert d['ticker'] == 'TU.BK' and d['found']
    assert d['quarters'][0] == {'period_end': '2026-09-30', 'revenue': 300.0,
                                'net_income': 15.0, 'total_debt': 50.0}
    assert 'net_income' not in d['quarters'][1]
    assert d['net_income_yoy_pct'] == 50.0 and d['revenue_yoy_pct'] == 50.0


def test_yoy_is_unknown_when_last_year_missing_or_a_loss():
    q = [{'period_end': '2026-09-30', 'net_income': 5.0}]
    assert financials._yoy(q, 'net_income') is None
    assert financials._yoy(q + [{'period_end': '2025-09-30', 'net_income': -5.0}], 'net_income') is None


def test_financials_reports_yahoo_failure(monkeypatch):
    def boom(*_):
        raise RuntimeError('blocked')
    monkeypatch.setattr(financials.yf, 'Ticker', boom)
    assert financials.get_financials('TU') == {'ticker': 'TU.BK', 'found': False, 'error': 'RuntimeError'}


def test_chart_tool_trims_and_keeps_only_current_lines(monkeypatch):
    n = 5
    payload = {
        'ticker': 'TU.BK', 'desc': 'Thai Union', 'sector': 'Food',
        'candles': [{'i': i, 'd': f'2026-12-0{i + 1}', 'o': 1, 'h': 2, 'l': 1, 'c': i, 'rv': 1.0} for i in range(n)],
        'ema20': list(range(n)), 'sma50': [None] * n, 'sma200': [None] * n, 'rsm': [80] * n,
        'hz_fast': [{'xs': [0, 4], 'ys': [14.4, 14.4]}, {'xs': [0, 2], 'ys': [9, 9]}],
        'live': {'date': '2026-12-06', 'c': 6},
    }
    monkeypatch.setattr(mcp_server, '_get', lambda path: payload)
    d = mcp_server.get_chart('tu', bars=2)
    assert [r[0] for r in d['rows']] == ['2026-12-04', '2026-12-05']
    assert d['rows'][-1] == ['2026-12-05', 1, 2, 1, 4, 1.0, 4, None, None, 80]
    assert d['breakout_lines'] == [14.4]
    assert d['live']['c'] == 6
