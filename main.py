"""
Swing Trading Scanner — Thai SET  (Pivot Breakout strategy)
============================================================
USAGE:
  python main.py              # scan + print results
  python main.py --discord    # scan + print + send to Discord
  python main.py --view       # open interactive chart in browser
  python main.py --view TOP.BK

OPTIONS:
  --period    12mo|2y          data period (default 12mo)
  --capital   100000           starting capital
  --rsm       70               minimum RS Momentum threshold
  --clear-cache                delete all cached price data
"""

import os, sys, warnings, argparse, time, webbrowser, socket
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import numpy as np
import pandas as pd
warnings.filterwarnings('ignore')

# Hard ceiling on every blocking socket op in this scan process. The intraday
# backtest downloads 5m data per stock (SETTRADE/yfinance) with no per-call
# timeout; one stalled fetch used to freeze the whole scan, leaving the
# scheduler JobRun stuck 'running'. 60s is generous for any single request.
socket.setdefaulttimeout(60)

# Force UTF-8 output on Windows (Thai locale uses cp874 by default,
# which cannot encode ✓/✗/● used in the terminal reports)
if sys.platform == 'win32':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from app.core.data               import load_ticker, load_benchmark, cache_stats, clear_cache
from app.core.rsm                import calc_rsm_series, calc_smoothness
from app.core.scanner            import fetch_tv_stocks
from app.core.entry              import detect_pivots
from app.core.exit               import simulate
from app.core.watchlist          import build_pending_info, merge_pending_levels
from output.chart_interactive import get_chart_data
from output.chart_combined    import generate_view_html


# ── Persist EOD scan results so the web API can serve them ───────────────────
def save_scan_snapshot(results: list, today_signals: list,
                       pending_list: list, date_str: str, cfg: dict,
                       screener: dict | None = None) -> None:
    """Write data/scan_results.json and upsert a ScanSnapshot DB row."""
    from datetime import timezone

    # ── Build backtest rows (Prime trades only + by_type breakdown) ──────
    FILTER_TYPES = ['Prime', 'STR', 'RVOL', 'RSM', 'SMA50']
    bt_rows = []
    all_prime = []
    for r in results:
        all_r_trades = r.get('trades', [])
        prime = [t for t in all_r_trades if t.get('filter_type') == 'Prime']
        all_prime.extend(prime)
        wins = [t for t in prime if t.get('win')]
        # per-criteria breakdown (same as chart_combined.py)
        by_type = {}
        for ft in FILTER_TYPES:
            ts = [t for t in all_r_trades if t.get('filter_type') == ft]
            if ts:
                tw = [t for t in ts if t.get('win')]
                tl = [t for t in ts if not t.get('win')]
                by_type[ft] = dict(
                    n=len(ts),
                    wr=round(len(tw)/len(ts)*100, 1) if ts else 0,
                    avg_win=round(sum(t.get('ret_pct',0) for t in tw)/len(tw), 2) if tw else None,
                    avg_loss=round(sum(t.get('ret_pct',0) for t in tl)/len(tl), 2) if tl else None,
                    pnl_capital=round(sum(t.get('pnl_pct',0) for t in ts), 2),
                )
        bt_rows.append(dict(
            ticker     = r['ticker'].replace('.BK', '').replace('.AX', ''),
            sector     = r.get('sector', ''),
            trades     = len(prime),
            wr         = round(len(wins) / len(prime) * 100, 1) if prime else 0,
            pnl_pct    = round(r.get('total_pnl_pct', 0), 2),
            rsm        = round(r.get('rs_momentum', 0), 1),
            has_signal = bool(r.get('today_signal')),
            has_pending= bool(r.get('pending')),
            by_type    = by_type,
        ))
    bt_rows.sort(key=lambda x: x['pnl_pct'], reverse=True)

    all_wins  = [t for t in all_prime if t.get('win')]
    all_losses= [t for t in all_prime if not t.get('win')]
    overall_bt = dict(
        n_trades = len(all_prime),
        wr       = round(len(all_wins) / len(all_prime) * 100, 1) if all_prime else 0,
        pnl_pct  = round(sum(r.get('total_pnl_pct', 0) for r in results), 2),
        avg_win  = round(sum(t.get('ret_pct', 0) for t in all_wins)   / len(all_wins),   2) if all_wins  else 0,
        avg_loss = round(sum(t.get('ret_pct', 0) for t in all_losses) / len(all_losses), 2) if all_losses else 0,
        n_stocks = len(results),
    )

    intraday_bt = None
    try:
        from app.core.intraday_backtest import build_intraday_backtest
        intraday_bt = build_intraday_backtest(results, cfg)
    except Exception as e:
        print(f'  [warn] Intraday backtest skipped: {e}')

    # ── Build detailed watchlist rows ─────────────────────────────────────
    wl_rows = []
    for r in results:
        p = r.get('pending')
        if not p:
            continue
        close = p.get('close', 0)
        ma_group = (
            '> MA10' if r.get('above_ema10')
            else '> MA20' if r.get('above_ema20')
            else '> MA50'
        )
        wl_rows.append(dict(
            ticker     = p['ticker'].replace('.BK', '').replace('.AX', ''),
            ticker_full= p['ticker'],
            desc       = p.get('desc', ''),
            sector     = p.get('sector', ''),
            close      = close,
            rsm        = p.get('rsm', 0),
            rvol       = p.get('rvol', 0),
            atr        = p.get('atr', 0),
            stretch    = round(
                ((min(lv['level'] for lv in p['levels']) - p.get('sma50', close)) / p.get('sma50', close) * 100)
                / (p.get('atr', 0) / min(lv['level'] for lv in p['levels']) * 100)
                if p.get('atr', 0) and p.get('sma50', 0) and p.get('levels')
                else 0, 2),
            avg_volume = p.get('avg_volume', 0),
            sma50      = p.get('sma50', 0),
            levels     = p.get('levels', []),
            above_ema10= r.get('above_ema10', False),
            above_ema20= r.get('above_ema20', False),
            ma_group   = ma_group,
            date_added = date_str.replace('_', '-'),
        ))

    payload = dict(
        date        = date_str.replace('_', '-'),
        created_at  = datetime.now(timezone.utc).isoformat(),
        n_stocks    = len(results),
        n_signals   = len(today_signals),
        n_watching  = len(pending_list),
        overall_bt  = overall_bt,
        backtest_rows = bt_rows,
        intraday_bt = intraday_bt,
        watchlist   = wl_rows,
        signals     = today_signals,
        screener    = screener,
    )

    # ── Write JSON file (always available, no DB needed) ─────────────────
    data_dir  = os.path.join(SCRIPT_DIR, 'data')
    os.makedirs(data_dir, exist_ok=True)
    json_path = os.path.join(data_dir, 'scan_results.json')
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False)
    print(f'  Scan snapshot saved → {json_path}')

    # ── Upsert DB row (Railway Postgres or local SQLite) ──────────────────
    try:
        from app.storage.db     import SessionLocal, init_db
        from app.storage.models import ScanSnapshot
        init_db()   # creates tables if they don't exist yet
        db = SessionLocal()
        try:
            existing = db.query(ScanSnapshot).filter_by(scan_date=payload['date']).first()
            if existing:
                existing.created_at = datetime.now(timezone.utc)
                existing.n_stocks   = len(results)
                existing.n_signals  = len(today_signals)
                existing.n_watching = len(pending_list)
                existing.data_json  = json.dumps(payload, ensure_ascii=False)
            else:
                db.add(ScanSnapshot(
                    scan_date  = payload['date'],
                    n_stocks   = len(results),
                    n_signals  = len(today_signals),
                    n_watching = len(pending_list),
                    data_json  = json.dumps(payload, ensure_ascii=False),
                ))
            db.commit()
        finally:
            db.close()
    except Exception as _e:
        print(f'  [warn] DB snapshot skipped: {_e}')
from output.notifications     import send_eod_alert

# ── Config ────────────────────────────────────────────────────────────────────
try:
    from config import CFG as CFG_FILE
except ImportError:
    CFG_FILE = {}

def _cfg(key, fallback):
    return CFG_FILE.get(key, fallback)

# ── CLI ───────────────────────────────────────────────────────────────────────
ap = argparse.ArgumentParser(prog='main.py')
ap.add_argument('ticker',        type=str,   nargs='?', default=None)
ap.add_argument('--discord',     action='store_true')
ap.add_argument('--view',        action='store_true')
ap.add_argument('--clear-cache', action='store_true', dest='clear_cache')
ap.add_argument('--period',      type=str,   default=_cfg('period',          '12mo'))
ap.add_argument('--capital',     type=float, default=_cfg('capital',         100_000))
ap.add_argument('--rsm',         type=float, default=_cfg('rs_momentum_min', 70))
ap.add_argument('--min-turnover',type=float, default=_cfg('min_turnover',    5_000_000))
ap.add_argument('--benchmark',   type=str,   default=_cfg('benchmark',       '^SET.BK'))
ap.add_argument('--workers',     type=int,   default=_cfg('scan_workers',    8))
args = ap.parse_args()

CFG = dict(
    capital      = args.capital,
    risk_pct     = _cfg('risk_pct',      0.005),
    rsm_min      = args.rsm,
    min_turnover = args.min_turnover,
    benchmark    = args.benchmark,
    commission   = _cfg('commission',    0.0015),
    rvol_period  = _cfg('rvol_period',   20),
    rvol_min     = _cfg('rvol_min',      1.5),
    psth_fast    = _cfg('psth_fast',     3),
    psth_slow    = _cfg('psth_slow',     7),
    sl_mult      = _cfg('sl_atr_mult',   1),
    tp1_mult     = _cfg('tp1_atr_mult',  2),
    tp2_mult     = _cfg('tp2_atr_mult',  4),
    be_days      = _cfg('be_after_days', 3),
)

PERIOD      = args.period
WEB_DIR     = os.path.join(SCRIPT_DIR, 'frontend')
ALERT_STATE_PATH = os.path.join(SCRIPT_DIR, 'data', 'alert_state.json')
EOD_ALERT_STATE_PATH = os.path.join(SCRIPT_DIR, 'data', 'eod_alert_state.json')
DATE_STR    = datetime.today().strftime('%Y_%m_%d')
os.makedirs(WEB_DIR, exist_ok=True)

PERIOD_BARS = {'6mo': 126, '12mo': 252, '18mo': 378, '2y': 504}


def build_intraday_recap(today_signals, date_str):
    if not os.path.exists(ALERT_STATE_PATH):
        return []

    try:
        with open(ALERT_STATE_PATH) as f:
            state = json.load(f)
    except Exception:
        return []

    if state.get('date') != date_str.replace('_', '-'):
        return []

    signal_keys = set()
    for sig in today_signals:
        kind_part = str(sig.get('kind', '')).lower()
        level = float(sig.get('bp', 0) or 0)
        signal_keys.add(f"{sig.get('ticker')}|{kind_part}|{level:.4f}")

    failed_map = {item.get('key'): item for item in state.get('failed', []) if item.get('key')}
    alerted_keys = {item.get('key') for item in state.get('alerted', []) if item.get('key')}
    recap = []
    for item in state.get('alerted', []):
        key = item.get('key')
        status = 'INTRADAY ONLY'
        note = 'Did not qualify in close scan.'
        if key in failed_map and key in signal_keys:
            status = 'RECOVERED INTO CLOSE'
            close_px = failed_map[key].get('close')
            note = f'Failed review at {close_px:.2f}, then qualified by EOD close.' if close_px is not None else 'Failed review, then qualified by EOD close.'
        elif key in failed_map:
            status = 'FAILED'
            close_px = failed_map[key].get('close')
            note = f'Closed back below level. Last review close {close_px:.2f}.' if close_px is not None else 'Closed back below level.'
        elif key in signal_keys:
            status = 'HELD INTO CLOSE'
            note = 'Still qualified in the EOD close scan.'

        recap.append(dict(
            ticker=str(item.get('ticker', '')).replace('.BK', ''),
            level=item.get('level'),
            alerted_at=(item.get('alerted_at') or '').replace('T', ' '),
            status=status,
            note=note,
        ))

    for sig in today_signals:
        criteria = sig.get('criteria') or sig.get('filter_type')
        if criteria != 'Prime':
            continue
        kind_part = str(sig.get('kind', '')).lower()
        level = float(sig.get('bp', 0) or 0)
        key = f"{sig.get('ticker')}|{kind_part}|{level:.4f}"
        if key in alerted_keys or key in failed_map:
            continue
        recap.append(dict(
            ticker=str(sig.get('ticker', '')).replace('.BK', ''),
            level=level,
            alerted_at='',
            status='MISSED INTRADAY',
            note='No intraday alert record. Likely not in previous watchlist, became Prime after last scan, or intraday data was unavailable.',
        ))
    return recap


def _eod_alert_sent(date_str: str) -> bool:
    date_key = date_str.replace('_', '-')
    try:
        from app.storage.state import load_state
        if load_state(f'eod_alert:{date_key}'):
            return True
    except Exception:
        pass

    if not os.path.exists(EOD_ALERT_STATE_PATH):
        return False
    try:
        with open(EOD_ALERT_STATE_PATH, encoding='utf-8') as f:
            state = json.load(f)
        row = state.get(date_key, {})
        return bool(row.get('sent_at') or row.get('claimed_at'))
    except Exception:
        return False


def _write_eod_alert_state(date_str: str, payload: dict) -> None:
    date_key = date_str.replace('_', '-')
    try:
        from app.storage.state import save_state
        save_state(f'eod_alert:{date_key}', payload)
    except Exception:
        pass

    state = {}
    if os.path.exists(EOD_ALERT_STATE_PATH):
        try:
            with open(EOD_ALERT_STATE_PATH, encoding='utf-8') as f:
                state = json.load(f)
        except Exception:
            state = {}
    state[date_key] = payload
    os.makedirs(os.path.dirname(EOD_ALERT_STATE_PATH), exist_ok=True)
    with open(EOD_ALERT_STATE_PATH, 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=2)


def _claim_eod_alert(date_str: str) -> bool:
    """Atomically reserve today's EOD notification slot.

    Uses DB INSERT ON CONFLICT DO NOTHING for cross-instance safety on Railway
    (each instance has its own ephemeral filesystem so file-only de-dup is not
    safe when Railway scales out).  Falls back to file check for local dev.
    """
    date_key  = date_str.replace('_', '-')
    state_key = f'eod_alert:{date_key}'
    now_str   = datetime.utcnow().isoformat(timespec='seconds')
    payload   = {'date': date_key, 'status': 'sending', 'claimed_at': now_str}

    # ── Atomic DB claim ────────────────────────────────────────────────────
    try:
        from app.storage.db import SessionLocal, init_db
        from sqlalchemy import text
        init_db()
        db = SessionLocal()
        try:
            result = db.execute(
                text(
                    "INSERT INTO daily_state (state_key, state_json, updated_at)"
                    " VALUES (:k, :v, :ts)"
                    " ON CONFLICT DO NOTHING RETURNING state_key"
                ),
                {'k': state_key,
                 'v': json.dumps(payload, ensure_ascii=False),
                 'ts': datetime.utcnow()},
            )
            claimed = result.fetchone() is not None
            db.commit()
            if claimed:
                # This instance owns the slot — also write local file for observability
                _write_eod_alert_state(date_str, payload)
                return True
            return False   # Row already exists — another instance claimed it
        finally:
            db.close()
    except Exception as exc:
        print(f'  [warn] DB EOD claim unavailable ({exc}) — using file fallback')

    # ── File fallback (local dev, single-process only) ─────────────────────
    if _eod_alert_sent(date_str):
        return False
    _write_eod_alert_state(date_str, payload)
    return True


def _mark_eod_alert_sent(date_str: str, discord_sent: bool | None = None) -> None:
    date_key = date_str.replace('_', '-')
    payload = {
        'date': date_key,
        'status': 'sent' if discord_sent is not False else 'sent_with_discord_error',
        'claimed_at': datetime.utcnow().isoformat(timespec='seconds'),
        'sent_at': datetime.utcnow().isoformat(timespec='seconds'),
        'discord_sent': discord_sent,
    }
    _write_eod_alert_state(date_str, payload)


# ══════════════════════════════════════════════════════════════════════════════
def process_ticker(stock: dict, bench: pd.Series):
    ticker = stock['ticker']

    df_full = load_ticker(ticker)
    if df_full is None or len(df_full) < 60:
        return None

    b_aligned = bench.reindex(df_full.index, method='ffill').values
    rsm_full  = calc_rsm_series(df_full['Close'].values, b_aligned)
    if np.nanmax(rsm_full[-60:]) < CFG['rsm_min'] - 5:
        return None

    keep     = PERIOD_BARS.get(PERIOD, 252)
    df       = df_full.iloc[-keep:].copy()
    rsm_trim = rsm_full[-keep:]
    if len(df) < 60:
        return None
    df['RSM'] = rsm_trim

    cl = df['Close']
    df['EMA10']  = cl.ewm(span=10,  adjust=False).mean()
    df['EMA20']  = cl.ewm(span=20,  adjust=False).mean()
    df['SMA50']  = cl.rolling(50).mean()
    df['SMA200'] = cl.rolling(200).mean()
    hl  = df['High'] - df['Low']
    hpc = (df['High'] - df['Close'].shift()).abs()
    lpc = (df['Low']  - df['Close'].shift()).abs()
    df['ATR'] = pd.concat([hl, hpc, lpc], axis=1).max(axis=1).rolling(14).mean()

    avg_vol  = df['Volume'].rolling(CFG['rvol_period'], min_periods=1).mean().values
    rvol_arr = np.where(avg_vol > 0, df['Volume'].values / avg_vol, 0.0)
    prev_cl  = np.concatenate([[np.nan], df['Close'].values[:-1]])
    gap_pct  = np.where(prev_cl > 0, (df['Open'].values - prev_cl) / prev_cl, 0.0)
    is_gap   = gap_pct >= 0.003

    brk3, hz3, tl3, pend3 = detect_pivots(df, CFG['psth_fast'], rvol_arr, CFG, ticker)
    brk7, hz7, tl7, pend7 = detect_pivots(df, CFG['psth_slow'], rvol_arr, CFG, ticker)

    brk_map = {}
    for b in brk3: brk_map[b['bar']] = b
    for b in brk7: brk_map[b['bar']] = b
    all_breaks = sorted(brk_map.values(), key=lambda x: x['bar'])

    hz_lines = ('dual', hz3, hz7)
    tl_lines = ('dual', tl3, tl7)

    pending_levels = merge_pending_levels(pend3, pend7)

    last_bar    = len(df) - 1
    last_close  = round(float(df['Close'].iloc[-1]), 4)
    last_atr    = float(df['ATR'].iloc[-1]) if not pd.isna(df['ATR'].iloc[-1]) else 0
    rsm_last    = float(df['RSM'].iloc[-1]) if not pd.isna(df['RSM'].iloc[-1]) else 0.0
    rvol_last   = round(float(rvol_arr[-1]), 2)
    last_ema10  = float(df['EMA10'].iloc[-1]) if not pd.isna(df['EMA10'].iloc[-1]) else 0
    last_ema20  = float(df['EMA20'].iloc[-1]) if not pd.isna(df['EMA20'].iloc[-1]) else 0
    last_sma50  = float(df['SMA50'].iloc[-1]) if not pd.isna(df['SMA50'].iloc[-1]) else 0
    last_regime = last_close > last_sma50

    # MA position: which MAs is price above?
    above_ema10 = last_close > last_ema10
    above_ema20 = last_close > last_ema20
    above_sma50 = last_close > last_sma50

    # Watchlist: keep any line that is still active into the close.
    # `detect_pivots()` already removes lines that actually broke today,
    # so a same-day signal on one line must not hide other surviving levels.
    last_avg_vol = float(avg_vol[-1]) if len(avg_vol) > 0 else 0
    pending_info = build_pending_info(
        ticker=ticker,
        desc=stock['desc'],
        sector=stock['sector'],
        pending_levels=pending_levels,
        last_regime=last_regime,
        last_close=last_close,
        last_atr=last_atr,
        rsm_last=rsm_last,
        rvol_last=rvol_last,
        last_avg_vol=last_avg_vol,
        last_sma50=last_sma50,
    )
    if pending_info:
        pending_info['smooth'] = calc_smoothness(df_full['Close'].values)   # label only

    # Today's signal: Full first, then any regime signal
    today_info = None
    today_sig  = next((b for b in all_breaks if b['bar'] == last_bar
                       and b['rsm_ok'] and b['rvol_ok'] and b['regime_ok']), None)
    if not today_sig:
        today_sig = next((b for b in all_breaks if b['bar'] == last_bar
                          and b['regime_ok']), None)
    if today_sig:
        bp  = today_sig['bp']
        atr = today_sig['atr']
        # Stretch at break price for criteria classification
        sma50_now  = float(df['SMA50'].iloc[last_bar]) if not pd.isna(df['SMA50'].iloc[last_bar]) else bp
        _atr_pct   = (atr / bp * 100) if bp > 0 else 0
        _price_dist= ((bp - sma50_now) / sma50_now * 100) if sma50_now > 0 else 0
        _stretch   = round(_price_dist / _atr_pct, 2) if _atr_pct > 0 else 0
        if _stretch > 4:
            _criteria = 'STR'
        elif today_sig['rvol_ok'] and today_sig['rsm_ok']:
            _criteria = 'Prime'
        elif today_sig['rvol_ok']:
            _criteria = 'RVOL'
        elif today_sig['rsm_ok']:
            _criteria = 'RSM'
        else:
            _criteria = 'SMA50'
        today_info = dict(
            ticker=ticker, desc=stock['desc'], sector=stock['sector'],
            date=today_sig['date'], kind=today_sig['kind'],
            bp=bp, close=last_close,
            sl=round(bp - atr * CFG['sl_mult'],  2),
            tp1=round(bp + atr * CFG['tp1_mult'], 2),
            tp2=round(bp + atr * CFG['tp2_mult'], 2),
            atr=atr, rsm=today_sig['rsm'], rvol=today_sig['rvol'],
            rsm_ok=today_sig['rsm_ok'], rvol_ok=today_sig['rvol_ok'],
            criteria=_criteria, filter_type=_criteria,
            stretch=_stretch, tl_angle=today_sig.get('tl_angle'),
        )

    # Backtest simulations (3 filter tiers)
    def _sig(regime=True, rvol=True, rsm=True):
        return [(b['bar'], b['bp']) for b in all_breaks
                if (not regime or b['regime_ok'])
                and (not rvol   or b['rvol_ok'])
                and (not rsm    or b['rsm_ok'])]

    def _run(sig_list, label):
        ts, _, _ = simulate(df, sig_list, CFG)
        for t in ts:
            eb = t['entry_bar']; xb = t['exit_bar']
            t['entry_date']  = str(df.index[eb].date()) if hasattr(df.index[eb], 'date') else str(eb)
            t['exit_date']   = str(df.index[xb].date()) if xb is not None and hasattr(df.index[xb], 'date') else '—'
            t['filter_type'] = label
            # TP dates for portfolio partial-exit splitting
            tp1b = t.get('tp1_bar')
            tp2b = t.get('tp2_bar')
            t['tp1_date'] = str(df.index[tp1b].date()) if tp1b is not None and hasattr(df.index[tp1b], 'date') else None
            t['tp2_date'] = str(df.index[tp2b].date()) if tp2b is not None and hasattr(df.index[tp2b], 'date') else None
            # Per-tranche return % from entry price (for portfolio partial P&L)
            ep = t['entry_price']
            t['tp1_ret_pct']   = round((t['tp1']        - ep) / ep * 100, 2) if ep else 0
            t['tp2_ret_pct']   = round((t['tp2']        - ep) / ep * 100, 2) if ep else 0
            t['final_ret_pct'] = round((t.get('exit_price', ep) - ep) / ep * 100, 2) if ep else 0
            # Stretch Factor = (close - SMA50) / SMA50 / ATR%
            # Measures how many ATR multiples price is extended above SMA50
            # > 4 = overextended, skip in portfolio
            atr_val    = float(t.get('atr_val', 0))
            sma50      = float(df['SMA50'].iloc[eb]) if not pd.isna(df['SMA50'].iloc[eb]) else 0
            # Stretch at break price — matches real decision point (bp, not close)
            bp_price   = float(t.get('entry_level', t.get('entry_price', 0)))  # entry_level = bp
            atr_pct    = (atr_val / bp_price * 100) if bp_price > 0 else 0
            price_dist = ((bp_price - sma50) / sma50 * 100) if sma50 > 0 else 0
            t['stretch'] = round(price_dist / atr_pct, 2) if atr_pct > 0 else 0
            t['atr_pct'] = round(atr_pct, 2)   # keep for reference
        return ts

    # Prime = RVOL + RSM + SMA50 (highest quality — used for portfolio/backtest)
    # STR   = Prime criteria but stretch > 4 at break price
    # RVOL  = RVOL + SMA50, no RSM
    # RSM   = RSM + SMA50, no RVOL
    # SMA50 = SMA50 only
    prime_sigs = _sig(regime=True, rvol=True, rsm=True)
    # Separate STR (overextended) from Prime by stretch value
    prime_clean = [(bar, bp) for bar, bp in prime_sigs
                   if next((b for b in all_breaks if b['bar'] == bar), {}).get('stretch', 0) <= 4]
    str_sigs    = [(bar, bp) for bar, bp in prime_sigs
                   if next((b for b in all_breaks if b['bar'] == bar), {}).get('stretch', 0) > 4]

    pb_trades   = _run(prime_clean, 'Prime')
    str_trades  = _run(str_sigs,    'STR')
    rvol_trades = _run(_sig(regime=True, rvol=True, rsm=False), 'RVOL')
    rsm_trades  = _run(_sig(regime=True, rvol=False, rsm=True), 'RSM')
    sma50_trades= _run(_sig(regime=True, rvol=False, rsm=False), 'SMA50')

    # Dedup by entry_bar: Prime > STR > RVOL > RSM > SMA50
    seen_bars = {t['entry_bar'] for t in pb_trades}
    def _dedup(trades):
        out = []
        for t in trades:
            if t['entry_bar'] not in seen_bars:
                seen_bars.add(t['entry_bar'])
                out.append(t)
        return out

    all_trades_chart = (pb_trades
                        + _dedup(str_trades)
                        + _dedup(rvol_trades)
                        + _dedup(rsm_trades)
                        + _dedup(sma50_trades))

    chart_data = get_chart_data(df, ticker, stock, all_breaks,
                                hz_lines, tl_lines, rvol_arr, is_gap, CFG,
                                trades=all_trades_chart)

    rsm_now       = float(df['RSM'].iloc[-1]) if not pd.isna(df['RSM'].iloc[-1]) else 0.0
    total_pnl     = sum(t['total_pnl'] for t in pb_trades)
    total_pnl_pct = total_pnl / CFG['capital'] * 100
    win_rate      = (len([t for t in pb_trades if t['win']]) / len(pb_trades) * 100
                     if pb_trades else 0)

    return dict(
        ticker=ticker, desc=stock['desc'], sector=stock['sector'],
        rs_momentum=rsm_now,
        total_trades=len(pb_trades), total_pnl=total_pnl,
        total_pnl_pct=total_pnl_pct, win_rate=win_rate,
        today_signal=today_info, pending=pending_info,
        trades=all_trades_chart, chart_data=chart_data,
        in_regime=last_regime,
        above_ema10=above_ema10, above_ema20=above_ema20, above_sma50=above_sma50,
        last_close=last_close, last_ema10=last_ema10, last_ema20=last_ema20, last_sma50=last_sma50,
    )


def run_full_scan(bench):
    tv_stocks = fetch_tv_stocks(CFG)
    if not tv_stocks:
        sys.exit('  No stocks passed pre-screen.')
    results = []; skipped = 0; total = len(tv_stocks)
    workers = max(1, args.workers)
    print(f'\n  Scanning {total} stocks ({workers} workers)...\n')

    def _work(stock):
        # Run in worker thread; never raise — return (result, error).
        try:
            return process_ticker(stock, bench), None
        except Exception as e:
            return None, e

    # ThreadPoolExecutor.map yields in submission order, so the live feed
    # stays ordered while fetches run in parallel.
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for i, (stock, (r, err)) in enumerate(zip(tv_stocks, ex.map(_work, tv_stocks))):
            ticker = stock['ticker']
            print(f'  [{i+1:>3}/{total}] {ticker:<14}', end='', flush=True)
            if err is not None:
                skipped += 1; print(f'  ERROR: {err}'); continue
            if r is None:
                skipped += 1; print('  skipped'); continue
            sig    = 'B' if r.get('today_signal') else ('W' if r.get('pending') else ' ')
            wr_str = f'{r["win_rate"]:.0f}%' if r['total_trades'] > 0 else '--'
            print(f'  {sig}  RSM {r["rs_momentum"]:>4.0f}  '
                  f'{r["total_trades"]:>2}T  WR {wr_str:>4}  '
                  f'PnL {r["total_pnl"]:>+10,.0f}')
            results.append(r)
    return results, skipped, tv_stocks


def print_scan_results(today_signals, pending_list, results, date_str):
    """Delegate to report.py — only breakout signals in terminal."""
    from output.report import print_screener
    print_screener(today_signals, pending_list, date_str)


# ══════════════════════════════════════════════════════════════════════════════
def main():
    if args.clear_cache:
        clear_cache()
        print('  Cache cleared.')
        return

    cs = cache_stats()
    
    try:
        from app.core.settrade_client import get_market_data
        get_market_data()  # test auth
        data_source = "SETTRADE OpenAPI"
    except Exception:
        data_source = "Yahoo Finance (Fallback)"

    print(f'\n{"="*64}')
    print(f'  BREAKOUT SCANNER  {DATE_STR.replace("_","-")}  RSM>{CFG["rsm_min"]}  Capital {CFG["capital"]:,.0f}')
    print(f'  Data Source: {data_source}')
    print(f'  Cache: {cs["valid"]}/{cs["total"]} cached  BKK {cs["bkk_time"]}')
    print(f'{"="*64}')

    bench = load_benchmark(CFG)
    if bench is None:
        sys.exit('  Failed to load benchmark data.')

    # ── --view ────────────────────────────────────────────────────────────
    if args.view:
        if args.ticker:
            ticker = args.ticker
            if not ticker.endswith('.BK') and not ticker.startswith('^'):
                ticker += '.BK'
            stock = {'ticker': ticker, 'desc': ticker, 'sector': ''}
            print(f'  Processing {ticker}...')
            r = process_ticker(stock, bench)
            if r is None:
                sys.exit(f'  Could not load {ticker}')
            path = generate_view_html(r['chart_data'], WEB_DIR,
                                      fname=f'{ticker.replace(".","_")}.html')
            webbrowser.open(f'file://{os.path.abspath(path)}')
        else:
            print('  Generating chart...')
            results, _, _ = run_full_scan(bench)
            regime_results = [r for r in results if r.get('in_regime')]
            pick = (next((r for r in regime_results if r.get('today_signal') and r.get('chart_data')), None)
                    or next((r for r in regime_results if r.get('chart_data')), None))
            if not pick:
                sys.exit('  No chart data to view')
            path = generate_view_html(pick['chart_data'], WEB_DIR, fname='chart.html')
            webbrowser.open(f'file://{os.path.abspath(path)}')
        return

    # ── Default scan (+ optional --discord) ──────────────────────────────
    results, _, tv_stocks = run_full_scan(bench)
    today_signals = [r['today_signal'] for r in results if r.get('today_signal')]
    pending_list  = [r['pending']       for r in results if r.get('pending')]

    print_scan_results(today_signals, pending_list, results, DATE_STR)

    # ── Build RRG screener universe (cache-only, no extra downloads) ──────
    screener = None
    try:
        from app.core.rrg import build_screener
        screener = build_screener(tv_stocks, bench, period=PERIOD)
        print(f'  Screener universe built → {screener["total"]} stocks, {len(screener["sectors"])} sectors')
    except Exception as _e:
        print(f'  [warn] Screener build skipped: {_e}')

    # ── Persist scan snapshot (API + DB) ──────────────────────────────────
    save_scan_snapshot(results, today_signals, pending_list, DATE_STR, CFG,
                       screener=screener)

    # ── Save watchlist.json for intraday scanner ──────────────────────────
    watchlist = []
    for r in results:
        p = r.get('pending')
        if not p:
            continue
        for lv in p['levels']:
            atr        = p.get('atr', 0)
            close      = p.get('close', 0)
            sma50      = p.get('sma50', 0)
            _atr_pct   = (atr / lv['level'] * 100) if lv['level'] > 0 else 0
            _dist      = ((lv['level'] - sma50) / sma50 * 100) if sma50 > 0 else 0
            _stretch   = round(_dist / _atr_pct, 2) if _atr_pct > 0 else 0
            watchlist.append(dict(
                ticker     = p['ticker'],
                desc       = p.get('desc', ''),
                level      = lv['level'],
                kind       = lv['kind'],
                rsm        = p.get('rsm', 0),
                atr        = atr,
                close      = close,
                rvol       = p.get('rvol', 0),
                avg_volume = p.get('avg_volume', 0),
                stretch    = _stretch,
                smooth     = p.get('smooth'),
                tl_angle   = lv.get('tl_angle'),
                source     = lv.get('source'),
                date_added = DATE_STR.replace('_', '-'),
            ))
    wl_dir = os.path.join(SCRIPT_DIR, 'data')
    os.makedirs(wl_dir, exist_ok=True)
    wl_path = os.path.join(wl_dir, 'watchlist.json')
    with open(wl_path, 'w') as f:
        json.dump(watchlist, f, indent=2)
    print(f'  Watchlist saved → {len(watchlist)} levels')
    try:
        from app.storage.state import save_state
        save_state('watchlist', watchlist)
        print(f'  Watchlist saved → DB')
    except Exception as _e:
        print(f'  [warn] Watchlist DB save skipped: {_e}')

    # ── Market filter for tomorrow's 15-min paper buys (SET vs SMA50) ─────
    market_note = ''
    try:
        from app.core import paper_trader
        set_sma50 = bench.rolling(50).mean()
        stale = (datetime.today() - pd.Timestamp(bench.index[-1]).to_pydatetime().replace(tzinfo=None)).days > 4
        sma50_rising = bool(set_sma50.iloc[-1] > set_sma50.iloc[-21])   # flat/falling = sideways market
        market = dict(date=str(bench.index[-1])[:10], set_close=round(float(bench.iloc[-1]), 2),
                      set_sma50=round(float(set_sma50.iloc[-1]), 2), sma50_rising=sma50_rising, stale=stale,
                      up=bool(bench.iloc[-1] > set_sma50.iloc[-1]) and sma50_rising and not stale)   # stale SET → no buys
        paper_trader.save_market(market)
        market_note = (f"**Market {'UP 🟢 — BUY alerts active tomorrow' if market['up'] else 'DOWN 🔴 — no buys tomorrow (watch only)'}**"
                       f" · SET {market['set_close']:,.0f} vs SMA50 {market['set_sma50']:,.0f}"
                       f" ({'rising' if sma50_rising else 'flat/falling'})")
        print(f"  Market: SET {market['set_close']:.0f} ({market['date']}) vs SMA50 {market['set_sma50']:.0f} → "
              f"{'UP — buys allowed' if market['up'] else 'DOWN — no buys'}")
    except Exception as _e:
        print(f'  [warn] Market state skipped: {_e}')

    # ── Persist per-ticker chart payloads (signal + watchlist only) ───────
    # Each is a small ChartData row keyed by ticker — served on demand by
    # /api/chart/{ticker}. Replaces the old multi-MB 'chart_html' DB blob.
    # Tickers outside this set are rebuilt (candles + MAs) on the fly.
    regime_results = [r for r in results if r.get('in_regime')]
    chart_targets  = [r for r in regime_results
                      if r.get('chart_data') and (r.get('today_signal') or r.get('pending'))]
    if chart_targets:
        try:
            from app.storage.state import save_chart, prune_charts
            written = []
            for r in chart_targets:
                tk = r['chart_data'].get('ticker') or r['ticker']
                if save_chart(tk, DATE_STR.replace('_', '-'), r['chart_data']):
                    written.append(tk)
            prune_charts(written)
            print(f'  Chart data persisted → DB ({len(written)} tickers)\n')
        except Exception as _e:
            print(f'  [warn] Chart DB persist skipped: {_e}')

    if args.discord:
        if not _claim_eod_alert(DATE_STR):
            print(f'  EOD alert already sent for {DATE_STR.replace("_", "-")} — skipping notifications')
        else:
            sent = send_eod_alert(
                today_signals, pending_list, results, DATE_STR, CFG,
                intraday_recap=build_intraday_recap(today_signals, DATE_STR),
                market_note=market_note,
            )
            _mark_eod_alert_sent(DATE_STR, discord_sent=sent)

    # Force clean termination. SETTRADE / other SDK clients can leave non-daemon
    # threads alive, so the interpreter hangs after the scan completes — the
    # scheduler's proc.wait() never returns and the JobRun stays 'running',
    # leaving the dashboard/chart stale. Flush streams, then hard-exit 0.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == '__main__':
    main()
