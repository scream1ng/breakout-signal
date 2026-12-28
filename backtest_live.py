"""
backtest_live.py — daily backtest of the paper-trading rules for the Backtest tab.
Runs after the EOD scan as its own job, so it can never delay or break the scan.

    python backtest_live.py
"""

import os
import socket
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

socket.setdefaulttimeout(60)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import live_backtest
from app.core.data import load_benchmark, load_ticker
from app.core.scanner import fetch_tv_stocks
from app.storage.state import save_state
from config import CFG


def main() -> None:
    bench = load_benchmark(CFG)
    if bench is None:
        sys.exit('  Failed to load benchmark data.')
    tickers = [s['ticker'] for s in fetch_tv_stocks(CFG, prescreen=False)]

    def load(t):
        try:
            return load_ticker(t)
        except Exception as e:
            print(f'  [skip] {t}: {type(e).__name__}')
            return None
    with ThreadPoolExecutor(max_workers=CFG.get('scan_workers', 8)) as ex:
        frames = {t: f for t, f in zip(tickers, ex.map(load, tickers)) if f is not None}
    if len(frames) < 0.8 * len(tickers) or not frames:
        sys.exit(f'  Prices for only {len(frames)} of {len(tickers)} stocks; keeping the previous result.')
    out = live_backtest.run(frames, bench, CFG)
    out['made_at'] = datetime.now(timezone.utc).isoformat()
    if not save_state(live_backtest.STATE_KEY, out):
        sys.exit('  Could not save the backtest to the database.')
    o = out['overall']
    print(f"  Backtest {out['from']} → {out['to']}: {o['n_stocks']} stocks, {o['n_trades']} trades, "
          f"{o['pnl_pct']:+.1f}% (SET {o['set_pct']:+.1f}%)")


if __name__ == '__main__':
    code = 0
    try:
        main()
    except SystemExit as e:
        code = 1
        print(e)
    except Exception:
        code = 1
        traceback.print_exc()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)   # the SETTRADE client can leave threads running (same as main.py)
