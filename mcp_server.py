"""
mcp_server.py — MCP server over the deployed breakout-signal REST API.

Two entry points, same tools:
  stdio  — `.venv/bin/python mcp_server.py`, wired up by .mcp.json for Claude Code.
  HTTP   — `http_app` below, dispatched at /mcp by asgi.py for claude.ai.

Every tool only reads, except send_test_notification.
Every tool filters and trims server-side so a single call never dumps the full
multi-hundred-KB scan payload into the context.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

BASE = os.getenv('APP_BASE_URL', 'https://breakout-signal.up.railway.app').rstrip('/')
MAX_LIMIT = 50
_TTL = 120          # seconds — one scan/day, so a short cache is plenty
_cache: dict[str, tuple[float, dict]] = {}

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)

mcp = MCPServer(
    name='breakout-signal',
    instructions='Access to the Thai SET breakout scanner, the market news calls and the record of every call. '
                 'Signals are EOD close-qualified; intraday fires are separate. '
                 'To judge or improve a rule: get_ai_log first (what was already tested), then get_signal_log. '
                 'Everything only reads, except send_test_notification: use it only when the user asks for a test.',
)


def _get(path: str) -> dict:
    """GET /api/{path} with a short TTL cache. Raises on transport failure."""
    hit = _cache.get(path)
    if hit and time.time() - hit[0] < _TTL:
        return hit[1]
    url = f'{BASE}/api/{path}'
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = json.load(resp)
    _cache[path] = (time.time(), data)
    return data


def _cap(limit: int) -> int:
    return max(1, min(int(limit), MAX_LIMIT))


def _pick(row: dict, keys: tuple[str, ...]) -> dict:
    return {k: row[k] for k in keys if k in row}


def _trim(rows: list[dict], keys: tuple[str, ...], limit: int) -> dict:
    capped = _cap(limit)
    return {'total': len(rows), 'returned': min(len(rows), capped),
            'rows': [_pick(r, keys) for r in rows[:capped]]}


# ── tools ─────────────────────────────────────────────────────────────────────

@mcp.tool(annotations=READ_ONLY)
def get_scan_summary() -> dict:
    """Latest EOD scan: date, universe size and signal/watchlist counts.
    Start here to see how fresh data is. For past results use get_backtest."""
    d = _get('scan/latest')
    return {
        'date': d.get('date'),
        'created_at': d.get('created_at'),
        'n_stocks': d.get('n_stocks'),
        'n_signals': d.get('n_signals'),
        'n_watching': d.get('n_watching'),
        'base_url': BASE,
    }


@mcp.tool(annotations=READ_ONLY)
def list_signals(source: str = 'eod', label: str = '', min_rsm: float = 0.0,
                 limit: int = 25) -> dict:
    """Triggered breakouts.

    source: 'eod' for close-qualified signals from the last EOD scan,
            'intraday' for today's live intraday fires.
    label:  filter by criteria — Prime, RVOL, RSM, STR, SMA50. Empty = all.
    min_rsm: keep only rows with RS Momentum at or above this.
    """
    if source == 'intraday':
        rows = _get('signals').get('alerted_today', [])
        keys = ('ticker', 'sector', 'criteria', 'kind', 'level', 'close',
                'rsm', 'proj_rvol', 'stretch', 'smooth', 'alerted_at')
    elif source == 'eod':
        rows = _get('scan/latest').get('signals', [])
        keys = ('ticker', 'sector', 'criteria', 'kind', 'date', 'bp', 'close',
                'sl', 'tp1', 'tp2', 'rsm', 'rvol', 'stretch', 'atr')
    else:
        return {'error': "source must be 'eod' or 'intraday'"}

    if label:
        want = label.strip().upper()
        rows = [r for r in rows if str(r.get('criteria', '')).upper() == want]
    if min_rsm:
        rows = [r for r in rows if (r.get('rsm') or 0) >= min_rsm]
    rows.sort(key=lambda r: r.get('rsm') or 0, reverse=True)
    return {'source': source, **_trim(rows, keys, limit)}


@mcp.tool(annotations=READ_ONLY)
def get_watchlist(ma_group: str = '', min_rsm: float = 0.0,
                  limit: int = 25) -> dict:
    """Stocks sitting near a breakout level, sorted by RS Momentum.

    ma_group: filter by moving-average position — '> MA10', '> MA20', '> MA50'.
    """
    d = _get('watchlist/detail')
    rows = d.get('items', [])
    if ma_group:
        rows = [r for r in rows if r.get('ma_group') == ma_group]
    if min_rsm:
        rows = [r for r in rows if (r.get('rsm') or 0) >= min_rsm]
    rows.sort(key=lambda r: r.get('rsm') or 0, reverse=True)
    keys = ('ticker', 'sector', 'close', 'rsm', 'rvol', 'stretch', 'atr',
            'sma50', 'ma_group', 'above_ema10', 'above_ema20', 'levels',
            'date_added', 'broke')
    groups = {k: len(v) for k, v in (d.get('groups') or {}).items()}
    return {'date': d.get('date'), 'group_counts': groups,
            **_trim(rows, keys, limit)}


@mcp.tool(annotations=READ_ONLY)
def get_backtest(ticker: str = '', sort_by: str = 'pnl_pct',
                 limit: int = 25) -> dict:
    """Backtest of the paper-trading rules, day by day with one cash account (last ~2 years).

    ticker: one symbol (e.g. TOP) returns its row. Empty returns a ranked slice.
    sort_by: pnl_pct, wr, or trades. pnl_pct is % of the whole account.
    """
    d = _get('backtest').get('live')
    if not d:
        return {'error': 'no backtest yet; it runs on weekdays at 17:40 Bangkok time'}
    rows = d['rows']
    if ticker:
        want = ticker.strip().upper().removesuffix('.BK')
        match = next((r for r in rows if str(r.get('ticker', '')).upper() == want), None)
        return match or {'error': f'{want} had no trades in this backtest'}
    if sort_by not in ('pnl_pct', 'wr', 'trades'):
        return {'error': 'sort_by must be pnl_pct, wr, or trades'}
    rows = sorted(rows, key=lambda r: r.get(sort_by) or 0, reverse=True)
    keys = ('ticker', 'trades', 'open', 'wr', 'avg_win', 'avg_loss', 'pnl_pct')
    return {'from': d['from'], 'to': d['to'], 'overall': d['overall'],
            'sort_by': sort_by, **_trim(rows, keys, limit)}


@mcp.tool(annotations=READ_ONLY)
def get_screener(sector: str = '', limit: int = 25) -> dict:
    """RS Momentum universe. With no sector, returns sector-level rotation.
    With a sector id (e.g. 'energyminerals'), returns its member stocks."""
    d = _get('screener')
    meta = {'date': d.get('date'), 'total': d.get('total'),
            'median_rsm100': d.get('median_rsm100'),
            'median_rsm21': d.get('median_rsm21')}
    stock_keys = ('tk', 'sectorName', 'rsm100', 'rsm21', 'm1', 'off', 'lead')
    if sector:
        want = sector.strip().lower().replace(' ', '')
        rows = [s for s in d.get('stocks', [])
                if str(s.get('sector', '')).lower() == want]
        if not rows:
            ids = sorted({s.get('sector') for s in d.get('stocks', [])})
            return {'error': f'no sector {want}', 'valid_sectors': ids}
        rows.sort(key=lambda r: r.get('rsm100') or 0, reverse=True)
        return {**meta, 'sector': want, **_trim(rows, stock_keys, limit)}
    sectors = [{k: s[k] for k in ('id', 'name', 'abbr') if k in s}
               | {'n_members': len(s.get('members') or [])}
               for s in d.get('sectors', [])]
    return {**meta, 'sectors': sectors}


@mcp.tool(annotations=READ_ONLY)
def get_job_health(limit: int = 10) -> dict:
    """Scheduler state and recent job runs. Use to check whether the data
    behind the other tools is actually being refreshed on schedule."""
    d = _get('system')
    keys = ('id', 'job_name', 'status', 'started_at', 'duration_s',
            'stocks_scanned', 'signals_found', 'error')
    history = d.get('recent_history', [])
    failures = [_pick(r, keys) for r in history if r.get('status') == 'failed']
    return {
        'scheduler_running': d.get('scheduler_running'),
        'next_runs': d.get('next_runs'),
        'last_runs': {k: _pick(v, keys) for k, v in (d.get('last_runs') or {}).items()},
        'n_failed_in_history': len(failures),
        'failures': failures[:_cap(limit)],
        **_trim(history, keys, limit),
    }


@mcp.tool(annotations=READ_ONLY)
def get_chart(ticker: str, bars: int = 126) -> dict:
    """Daily chart of one stock as numbers, oldest first, up to 250 bars.

    Stored bars come from the last EOD scan. `live` is today's still-forming
    bar during market hours, or null. `breakout_lines` are the price levels
    that currently end at the last stored bar.
    """
    d = _get('chart/' + urllib.parse.quote(ticker.strip().upper(), safe=''))
    candles = d.get('candles') or []
    if not candles:
        return {'error': f'no chart for {ticker}'}
    cols = ('ema20', 'sma50', 'sma200', 'rsm')
    series = {c: d.get(c) or [] for c in cols}
    rows = [[c['d'], c['o'], c['h'], c['l'], c['c'], c['rv']]
            + [series[k][c['i']] if c['i'] < len(series[k]) else None for k in cols]
            for c in candles[-max(1, min(int(bars), 250)):]]
    last = candles[-1]['i']
    lines = {round(ln['ys'][-1], 4) for key in ('hz_fast', 'hz_slow', 'tl_fast', 'tl_slow')
             for ln in d.get(key) or [] if ln.get('xs') and ln['xs'][-1] == last}
    return {'ticker': d.get('ticker'), 'name': d.get('desc'), 'sector': d.get('sector'),
            'columns': ['date', 'open', 'high', 'low', 'close', 'rvol', *cols],
            'rows': rows, 'live': d.get('live'), 'breakout_lines': sorted(lines)}


@mcp.tool(annotations=READ_ONLY)
def get_financials(ticker: str) -> dict:
    """Income statement, balance sheet and cash flow for one stock, by quarter
    and year, in million THB. From Yahoo Finance, which has gaps for Thai
    stocks: a missing line means unknown, not zero."""
    return _get('financials/' + urllib.parse.quote(ticker.strip().upper(), safe=''))


@mcp.tool(annotations=READ_ONLY)
def get_market_news() -> dict:
    """Today's call (Buy, Hold, Sell, Wait) for the USA, Australia, gold and Bitcoin, with the reason,
    the 10-year-plus backtest, and what following the calls has made since the first live day."""
    return _get('news')


@mcp.tool(annotations=READ_ONLY)
def get_signal_log(market: str = '', limit: int = 25) -> dict:
    """The record of every live call, newest first, for testing the rules.

    market: th, au, us (stock orders), gold, btc. Empty = all.
    after:  % move 1 week, 1 month and 3 months later, from the first close after the call, dividends included.
    fund:   the same for that market's index fund. score: summary per market. rules: rule version.
    Few finished calls prove nothing; check 'finished' before drawing conclusions.
    """
    d = _get('signal-log?' + urllib.parse.urlencode({'market': market.strip().lower(), 'limit': _cap(limit)}))
    return {**d, 'checks': {a: rows[-_cap(limit):] for a, rows in d['checks'].items()}}


@mcp.tool(annotations=READ_ONLY)
def get_ai_log() -> dict:
    """What was already tested, what was rejected and why, and ideas still open. Read it before proposing a rule change."""
    return _get('ai-log')


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False))
def send_test_notification(channel: str) -> dict:
    """Post one message marked TEST to a real Discord channel that other people read. Only when the user asks for it.

    channel: 'th' (Thai orders), 'news' (market news) or 'discord' (failed job warnings).
    """
    want = channel.strip().lower()
    if want not in ('th', 'news', 'discord'):
        return {'sent': False, 'error': "channel must be 'th', 'news' or 'discord'"}
    try:
        with urllib.request.urlopen(urllib.request.Request(f'{BASE}/api/notify/test/{want}', method='POST'), timeout=30):
            return {'sent': True, 'channel': want}
    except urllib.error.HTTPError as e:
        try:
            why = json.load(e).get('detail')
        except ValueError:
            why = None
        return {'sent': False, 'channel': want, 'error': why or f'HTTP {e.code}'}


# ── HTTP transport ────────────────────────────────────────────────────────────
# Built at import time so asgi.py can dispatch to it. stateless_http means each
# request stands alone rather than being pinned to a session id the server has
# to keep alive between calls — the session manager still has to be running,
# see session_manager_lifespan below.
#
# transport_security: the default host 127.0.0.1 auto-enables DNS-rebinding
# protection allow-listing only localhost, so every request carrying the Railway
# domain as Host is rejected with 421. Nothing here is private, and the one
# tool that sends (a fixed test message) adds nothing: all of it is already open over /api — so the localhost-only
# check buys nothing.
http_app = mcp.streamable_http_app(
    streamable_http_path='/mcp',
    stateless_http=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)

_session_started = False


@asynccontextmanager
async def session_manager_lifespan():
    """Start the session manager, which /mcp needs even when stateless.

    The manager refuses a second .run() on the same instance. A deployed
    process enters the app lifespan exactly once, but the test suite opens
    more than one TestClient against the same app object, so re-entry is a
    no-op rather than a crash. Tests do not exercise /mcp.
    """
    global _session_started
    if _session_started:
        yield
        return
    _session_started = True
    async with mcp.session_manager.run():
        yield


if __name__ == '__main__':
    mcp.run('stdio')
