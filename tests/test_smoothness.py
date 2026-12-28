import importlib
import sys
from datetime import datetime

import numpy as np

from app.core import paper_trader as pt
from app.core.rsm import calc_smoothness
from output.notifications import _build_intraday_embed
from tests.test_paper_trader import CFG, _sig

NOW = datetime(2026, 12, 28, 10, 30)


def test_score_separates_smooth_from_choppy():
    x = np.arange(200)
    assert calc_smoothness(10 * np.exp(0.002 * x)) == 1.0
    assert calc_smoothness(10 + np.sin(x / 5)) < 0.3
    assert calc_smoothness(np.arange(1, 100)) is None        # not enough history
    assert calc_smoothness(np.full(200, 5.0)) is None        # flat price


def test_score_never_changes_the_buy_decision():
    trades = []
    for smooth in (None, 0.0, 1.0):
        t, reason = pt.buy_decision(dict(_sig(), smooth=smooth), True, {'open': [], 'closed': []}, CFG, NOW)
        assert reason is None and t.pop('smooth') == smooth
        trades.append(t)
    assert trades[0] == trades[1] == trades[2]


def test_full_scan_saves_score_on_alert_and_trade(monkeypatch, tmp_path):
    """Breakout → paper buy → saved record, then a second scan that reloads and re-saves it. No network, no Discord."""
    monkeypatch.setattr(sys, 'argv', ['intraday.py'])         # intraday parses the command line on import
    monkeypatch.delenv('ALERT_SOURCE', raising=False)
    intraday = importlib.import_module('intraday')
    wl = dict(level=9.9, kind='hz', rsm=85, atr=0.25, avg_volume=1e6, stretch=2)
    db = {'watchlist': [dict(wl, ticker='AAA.BK', smooth=0.82)], 'market_regime': {'up': True}}

    class Market:
        def get_quote_symbol(self, symbol):
            return dict(last=10.0, totalVolume=2e6)

    monkeypatch.setattr('app.storage.state.load_state', db.get)
    monkeypatch.setattr('app.storage.state.save_state', db.__setitem__)
    monkeypatch.setattr('app.core.settrade_client.get_market_data', lambda: Market())
    monkeypatch.setattr(intraday, 'build_live_rsm_map', lambda *a: {})
    monkeypatch.setattr(intraday, 'ROOT', str(tmp_path))
    monkeypatch.setattr(intraday, 'STATE_PATH', str(tmp_path / 'data' / 'alert_state.json'))
    monkeypatch.setattr(pt, '_JSON_PATH', str(tmp_path / 'data' / 'paper_trades.json'))
    (tmp_path / 'data').mkdir()

    intraday.run()
    assert [t['smooth'] for t in db['paper_trades']['open']] == [0.82]

    db['watchlist'].append(dict(wl, ticker='BBB.BK', smooth=None))
    intraday.run()
    alerts = next(v for k, v in db.items() if k.startswith('alert_state:'))['alerted']
    assert {x['ticker']: x['smooth'] for x in alerts} == {'AAA.BK': 0.82, 'BBB.BK': None}


def test_discord_alert_lists_each_stock_once_grouped_by_action():
    sigs = [dict(ticker='AAA', close=10, level=9.9, criteria='Prime', smooth=0.82, action='BUY', shares=500, sl=9.5, tp1=10.5),
            dict(ticker='BBB', close=10, level=9.9, kind='TL', action='WATCH', reason='market down'),
            dict(ticker='CCC', close=10, level=9.9, action='WATCH', reason='market down')]
    desc = _build_intraday_embed(sigs, '10:30', {})['description']
    assert [desc.count(t) for t in ('AAA', 'BBB', 'CCC', 'market down')] == [1, 1, 1, 1]
    assert desc.index('BUY') < desc.index('AAA') < desc.index('Watch') < desc.index('BBB')
    assert '500 sh · stop `9.50` · TP1 `10.50`' in desc
    assert 'Smooth 0.82' in desc and 'Smooth —' in desc and '> TL 9.90' in desc


def test_discord_alert_stays_under_discord_limit_on_a_busy_scan():
    sigs = [dict(ticker=f'TICK{i:02d}', close=123.45, level=120.5, criteria='Prime', rsm=88, smooth=0.5,
                 action='BUY', shares=1000, sl=110, tp1=130) for i in range(25)]
    assert len(_build_intraday_embed(sigs, '10:30', {})['description']) < 4096


def test_three_green_dots_exactly_when_prime(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['intraday.py'])
    intraday = importlib.import_module('intraday')
    for rsm in (79.6, 80, 95):
        for rvol in (1.9, 2.0, 3.5):
            for stretch in (2, 4, 4.1):
                crit = intraday.criteria_label(rsm, rvol, stretch)
                sig = dict(ticker='AAA', close=10, level=9.9, rsm=rsm, proj_rvol=rvol, stretch=stretch, criteria=crit)
                desc = _build_intraday_embed([sig], '10:30', intraday.CFG)['description']
                assert (desc.count('🟢') == 3) == (crit == 'Prime'), (rsm, rvol, stretch)
