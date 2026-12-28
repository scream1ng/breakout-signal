"""
GET /api/financials/{ticker} — key income statement, balance sheet and cash
flow lines from Yahoo Finance, in million THB. Read-only, information only:
nothing in the scan or paper trader uses it.
"""

from __future__ import annotations

import yfinance as yf
from fastapi import APIRouter

router = APIRouter()

# output name -> Yahoo row names, first one present wins
_INCOME = {'revenue': ('Total Revenue', 'Operating Revenue'),
           'gross_profit': ('Gross Profit',),
           'operating_income': ('Operating Income',),
           'net_income': ('Net Income',)}
_BALANCE = {'cash': ('Cash And Cash Equivalents',),
            'total_assets': ('Total Assets',),
            'total_debt': ('Total Debt',),
            'equity': ('Stockholders Equity',)}
_CASHFLOW = {'operating_cash_flow': ('Operating Cash Flow',),
             'free_cash_flow': ('Free Cash Flow',)}


def _periods(*sources) -> list[dict]:
    """Merge (frame, wanted rows) pairs into one row per period, newest first."""
    out: dict[str, dict] = {}
    for df, wanted in sources:
        if df is None or df.empty:
            continue
        for name, rows in wanted.items():
            row = next((r for r in rows if r in df.index), None)
            if row is None:
                continue
            for period, value in df.loc[row].items():
                if value == value and value is not None:   # skip NaN
                    out.setdefault(str(period)[:10], {})[name] = round(float(value) / 1e6, 1)
    return [{'period_end': p, **out[p]} for p in sorted(out, reverse=True)]


def _yoy(quarters: list[dict], key: str) -> float | None:
    """% change of the latest quarter vs the same quarter last year.
    None if that quarter is missing or was not positive."""
    if not quarters:
        return None
    last = quarters[0]
    year, rest = last['period_end'].split('-', 1)
    prev = next((q for q in quarters if q['period_end'] == f'{int(year) - 1}-{rest}'), {})
    if last.get(key) is None or not prev.get(key) or prev[key] <= 0:
        return None
    return round((last[key] / prev[key] - 1) * 100, 1)


@router.get('/financials/{ticker}')
def get_financials(ticker: str):
    from app.storage.state import _norm_ticker
    tk = _norm_ticker(ticker)
    try:
        t = yf.Ticker(tk)
        quarters = _periods((t.quarterly_income_stmt, _INCOME),
                            (t.quarterly_balance_sheet, _BALANCE),
                            (t.quarterly_cashflow, _CASHFLOW))
        years = _periods((t.income_stmt, _INCOME), (t.balance_sheet, _BALANCE),
                         (t.cashflow, _CASHFLOW))
        earnings = (t.calendar or {}).get('Earnings Date') or []
    except Exception as e:
        return {'ticker': tk, 'found': False, 'error': type(e).__name__}
    return {
        'ticker': tk, 'found': bool(quarters or years),
        'source': 'Yahoo Finance', 'unit': 'million THB',
        'net_income_yoy_pct': _yoy(quarters, 'net_income'),
        'revenue_yoy_pct': _yoy(quarters, 'revenue'),
        'next_earnings': [str(d) for d in earnings],
        'quarters': quarters, 'years': years,
    }
