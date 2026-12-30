from __future__ import annotations

import json
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core import markets as k

DAYS = pd.bdate_range('2024-01-02', '2027-02-26')
FUND = {m: c['fund'] for m, c in k.MARKETS.items()}


def frame(close, days=DAYS, volume=1e7, **cols):
    c = pd.Series(close, index=days, dtype=float)
    return pd.DataFrame({'Open': c, 'Close': c, 'Volume': volume, 'Dividends': 0.0, 'Stock Splits': 0.0, **cols}, index=days)


def grow(yearly, days=DAYS, start=10.0, wiggle=.002):
    n = np.arange(len(days))
    return start * yearly ** (n / 250) * (1 + wiggle * (n % 2))


def account(m, at, **pos):
    s = k.settle(m, k.new_state(m), {FUND[m]: frame(100)}, pd.Timestamp(at))
    for t, (n, paid) in pos.items():
        s['pos'][t] = {'n': n, 'cost': paid, 'paid': paid, 'spent': n * paid, 'px': paid, 'hi': paid, 'd': '2026-01-05', 'seen': at, 'got': 0.0, 'xd': []}
        s['cash'] -= n * paid
    return s


def rows(names, close=10.0, new=True, size=1.0, busy=1e9):
    return pd.DataFrame({'close': close, 'score': range(len(names), 0, -1), 'size': size, 'new': new, 'high': close, 'busy': busy}, index=names)


NEXT = date(2027, 1, 19)
words = lambda blocks: '\n'.join(b['title'] + '\n' + b['description'] for b in blocks)


# ── Thailand ──────────────────────────────────────────────────────────────────
def test_thailand_picks_only_the_first_close_at_a_new_two_year_high():
    at = DAYS[-30]
    flat = np.full(len(DAYS), 10.0)
    today, yesterday, almost = flat.copy(), flat.copy(), flat.copy()
    today[-30:] = 11
    yesterday[-31:] = 11
    almost[-30:] = 10.0
    _, r = k.read('th', {'TDEX.BK': frame(100), 'A.BK': frame(today), 'B.BK': frame(yesterday), 'C.BK': frame(almost)}, at)
    assert r.new.to_dict() == {'A.BK': True, 'B.BK': False, 'C.BK': False}


def test_reading_a_day_never_uses_later_prices():
    at, px = DAYS[-30], {'TDEX.BK': frame(grow(1.1)), 'A.BK': frame(grow(1.3)), 'B.BK': frame(grow(1.1))}
    before = k.read('th', px, at)
    for f in px.values():
        f.loc[DAYS[-29]:, ['Open', 'Close']] = 9999.0
        f.loc[DAYS[-29], 'Dividends'] = 50.0
    after = k.read('th', px, at)
    assert before[0] == after[0] and before[1].equals(after[1])


def test_quiet_cheap_young_halted_and_broken_stocks_are_left_out():
    jump = grow(1.2)
    jump[-100:] *= 2
    px = {'TDEX.BK': frame(100), 'GOOD.BK': frame(grow(1.2)), 'QUIET.BK': frame(grow(1.2), volume=100), 'CHEAP.BK': frame(grow(1.2, start=.5), volume=1e9),
          'YOUNG.BK': frame(grow(1.2)).tail(200), 'HALTED.BK': frame(grow(1.2)).iloc[:-35], 'BROKEN.BK': frame(jump)}
    assert list(k.read('th', px, DAYS[-30])[1].index) == ['GOOD.BK']


def test_thailand_buys_whole_lots_within_a_tenth_and_within_the_cash():
    s = k.decide('th', account('th', '2027-01-18'), True, rows([f'S{i}.BK' for i in range(14)], close=7.35), NEXT, False)
    buys = s['orders']['list']
    assert len(buys) == 10 and all(o['n'] % 100 == 0 and o['n'] * o['px'] <= 100_000 for o in buys)
    assert sum(o['n'] * o['px'] + k.cost('th', o['px'], o['n'] * o['px']) for o in buys) <= s['cash']


def test_no_buys_while_paused_but_sells_still_go_through():
    s = account('th', '2027-01-18', **{'OLD.BK': (1000, 10.0)})
    s['pos']['OLD.BK'].update(px=8.4, hi=10.0)       # 16% below its highest close
    s = k.decide('th', s, False, rows(['NEW.BK']), NEXT, False)
    assert [(o['o'], o['t'], o['why']) for o in s['orders']['list']] == [('SELL', 'OLD.BK', 'trail')]
    s['pos']['OLD.BK']['px'] = 8.6                   # 14% below: keep
    s['orders'] = None
    assert k.decide('th', s, False, rows(['NEW.BK']), NEXT, False)['orders'] is None


# ── Australia and the US ──────────────────────────────────────────────────────
def test_list_ranks_by_distance_above_the_200_day_average_and_shrinks_wild_stocks():
    px = {'STW.AX': frame(100), 'FAST.AX': frame(grow(1.8)), 'SLOW.AX': frame(grow(1.2)), 'DOWN.AX': frame(grow(.8)), 'WILD.AX': frame(grow(1.5, wiggle=.12))}
    r = k.read('au', px, DAYS[-30])[1]
    assert list(r.index).index('FAST.AX') < list(r.index).index('SLOW.AX') < list(r.index).index('DOWN.AX')
    assert r['size']['WILD.AX'] < .5 and r['size']['SLOW.AX'] == 1


def test_australia_sells_past_the_limit_and_skips_small_orders():
    names = [f'S{i:02d}.AX' for i in range(60)]
    s = account('au', '2027-01-15', **{'S29.AX': (100, 10.0), 'S30.AX': (100, 10.0), 'GONE.AX': (100, 10.0)})
    s = k.decide('au', s, False, rows(names, new=False).assign(size=[1.0, .3, .07] + [1.0] * 57), NEXT, True)     # .07 of a place is A$467
    o = s['orders']['list']
    assert s['limit'] == 30 and {x['t'] for x in o if x['o'] == 'SELL'} == {'S30.AX', 'GONE.AX'}
    buys = [x['t'] for x in o if x['o'] == 'BUY']
    assert buys[:2] == ['S00.AX', 'S01.AX'] and 'S02.AX' not in buys and len(buys) == 14
    assert s['month'] == '2027-01'


def test_between_lists_only_the_trailing_sell_is_checked():
    s = account('au', '2027-01-20', **{'A.AX': (100, 10.0), 'B.AX': (100, 10.0)})
    s['pos']['A.AX'].update(px=6.9)
    s = k.decide('au', s, True, None, NEXT, False)
    assert [o['t'] for o in s['orders']['list']] == ['A.AX'] and not s['message']['sent']


# ── Filling ───────────────────────────────────────────────────────────────────
def filled(m, s, px, until='2027-01-19'):
    return k.settle(m, s, {FUND[m]: frame(100), **px}, pd.Timestamp(until))


def test_sells_fill_first_at_the_open_and_pay_for_the_buys():
    s = account('th', '2027-01-18', **{'OLD.BK': (99_000, 10.0)})
    s['pos']['OLD.BK'].update(px=8.0)
    s = k.decide('th', s, True, rows(['NEW.BK']), NEXT, False)
    new = frame(10.0)
    new.loc['2027-01-19', ['Open', 'Close']] = [11.0, 12.0]          # opens higher than planned
    out = filled('th', s, {'OLD.BK': frame(8.0), 'NEW.BK': new})
    assert list(out['pos']) == ['NEW.BK'] and out['pos']['NEW.BK']['paid'] == 11.0 and out['pos']['NEW.BK']['hi'] == 12.0
    assert out['cash'] >= 0 and out['orders'] is None and out['trades'][0]['g'] < -20


def test_never_spends_more_than_the_cash_when_everything_opens_higher():
    s = k.decide('th', account('th', '2027-01-18'), True, rows([f'S{i}.BK' for i in range(10)]), NEXT, False)
    jump = frame(10.0)
    jump.loc['2027-01-19':, ['Open', 'Close']] = 12.0
    out = filled('th', s, {f'S{i}.BK': jump for i in range(10)})
    assert 0 <= out['cash'] < 200_000 and all(p['n'] % 100 == 0 for p in out['pos'].values())


def test_buys_wait_when_yahoo_lost_the_day_and_never_count_as_an_owned_stock():
    names = [f'S{i}.BK' for i in range(12)]
    s = k.decide('th', account('th', '2027-01-18'), True, rows(names[:3]), NEXT, False)
    lost = {t: frame(10.0).drop(pd.Timestamp('2027-01-19')) for t in names}
    s = filled('th', s, lost, '2027-01-19')
    assert [o['t'] for o in s['orders']['list']] == names[:3] and not s['pos']
    s = k.decide('th', s, True, rows(names), date(2027, 1, 20), False)
    o = s['orders']['list']
    assert len({x['t'] for x in o}) == len(o) == 10 and sum(x['n'] * x['px'] for x in o) <= s['cash']
    s = filled('th', s, lost, '2027-01-20')
    assert len(s['pos']) == 10 and s['cash'] >= 0 and s['orders'] is None


def test_an_order_told_before_is_marked_so_nobody_places_it_twice():
    s = k.decide('th', account('th', '2027-01-18'), True, rows(['A.BK']), NEXT, False)
    assert 'before' not in words(k.build_embeds('th', s))
    s = filled('th', s, {'A.BK': frame(10.0).drop(pd.Timestamp('2027-01-19'))}, '2027-01-19')
    text = words(k.build_embeds('th', k.decide('th', s, True, rows(['B.BK']), date(2027, 1, 20), False)))
    a, b = (next(x for x in text.replace('\n**', '\n\n**').split('\n\n') if f'**{t}**' in x) for t in 'AB')
    assert 'Told before, for Tuesday 19 January. Skip it if you did it.' in a and 'before' not in b


def test_a_buy_that_cannot_be_filled_for_a_week_is_dropped():
    s = k.decide('th', account('th', '2027-01-18'), True, rows(['A.BK']), NEXT, False)
    s = filled('th', s, {'A.BK': frame(10.0)[:'2027-01-18']}, '2027-01-28')
    assert s['orders'] is None and not s['pos']


def test_halted_stock_is_sold_at_its_first_real_open():
    s = account('au', '2027-01-18', **{'H.AX': (500, 10.0)})
    s['pos']['H.AX'].update(px=6.0)
    s = k.decide('au', s, True, None, NEXT, False)
    f = frame(6.0)
    f.loc['2027-01-19':'2027-01-20', 'Volume'] = 0
    f.loc['2027-01-21':, ['Open', 'Close']] = 3.0
    waiting = filled('au', s, {'H.AX': f}, '2027-01-20')
    assert 'H.AX' in waiting['pos'] and waiting['orders']['list'][0]['t'] == 'H.AX'
    again = k.decide('au', waiting, True, None, date(2027, 1, 21), False)
    assert len(again['orders']['list']) == 1 and again['message']['sent']      # no second message for the same sell
    done = filled('au', again, {'H.AX': f}, '2027-01-21')
    assert not done['pos'] and done['trades'][-1]['px'] == 3.0 and done['trades'][-1]['s'] == '2027-01-21'


def test_split_and_dividend_leave_the_value_right():
    s = account('us', '2027-01-18', X=(10, 100.0))
    f = frame(100.0)
    f[['Open', 'Close']] = 50.0                                       # Yahoo restates everything after a 2-for-1 split
    f.loc['2027-01-19', 'Stock Splits'] = 2.0
    f.loc['2027-01-20', 'Dividends'] = 1.0
    out = filled('us', s, {'X': f}, '2027-01-21')
    p = out['pos']['X']
    assert p['n'] == 20 and p['hi'] == 50.0 and p['paid'] == 50.0
    assert p['got'] == pytest.approx(20 * .85) and out['curve'][-1][1] == pytest.approx(100_000 + 17)


def test_large_dividend_the_price_never_fell_for_is_ignored():
    f = frame(10.0)
    f.loc['2027-01-19', 'Dividends'] = 5.0
    assert k.paid(f).empty
    f.loc['2027-01-19':, 'Close'] = 5.2
    assert list(k.paid(f)) == [5.0]


# ── The daily job ─────────────────────────────────────────────────────────────
@pytest.fixture
def job(monkeypatch):
    box = {'state': {}, 'sent': [], 'until': None, 'late': False, 'names': {f'S{i:03d}.BK': f'Company {i}' for i in range(120)}, 'hook': 'https://discord.test/secret'}
    prices = {t: frame(grow(1 + i / 3000)) for i, t in enumerate(box['names'])}
    for f in prices.values():       # a peak in June, so nobody is at a new high until S005 breaks out on 18 January
        f.loc['2026-06-01':'2026-06-05', ['Open', 'Close']] *= 1.2
    prices['S005.BK'].loc[pd.Timestamp('2027-01-18'):, ['Open', 'Close']] = 12.5
    prices['TDEX.BK'] = box['fund'] = frame(grow(1.1))
    prices.update({t: frame(100) for t in k.MARKETS['th']['always']})
    box['always'] = [prices[t] for t in k.MARKETS['th']['always']]

    def fetch(tickers, start):
        out = {t: prices[t][lambda f: (f.index <= box['until']) & (f.index >= pd.Timestamp(start))] for t in tickers if t in prices}
        return {t: f.iloc[:-1] if box['late'] and t in box['names'] else f for t, f in out.items()}
    monkeypatch.setattr(k, 'prices', fetch)
    monkeypatch.setattr(k, 'universe', lambda m: box['names'])
    monkeypatch.setattr(k, 'load', lambda m: json.loads(json.dumps(box['state'].get(m))))
    monkeypatch.setattr(k, 'save', lambda m, s: box['state'].update({m: json.loads(json.dumps(s))}))
    monkeypatch.setattr(k, 'webhook', lambda m: box['hook'])
    monkeypatch.setattr(k, '_send', lambda m, e: box['sent'].extend(e))

    def go(day, hour=11):       # 11:10 UTC is 18:10 in Bangkok
        box['until'] = pd.Timestamp(day)
        return k.run('th', now=datetime.fromisoformat(f'{day}T{hour:02d}:10').replace(tzinfo=timezone.utc))
    box['go'] = go
    return box


def test_a_finished_day_is_done_once_and_sent_once(job):
    job['go']('2027-01-15')
    first = job['go']('2027-01-18')
    assert first['sent'] and [o['t'] for o in job['state']['th']['orders']['list'] if o['o'] == 'BUY'].count('S005.BK') == 1
    before = json.dumps(job['state'])
    assert 'skipped' in job['go']('2027-01-18', 12) and json.dumps(job['state']) == before
    n = len(job['sent'])
    job['go']('2027-01-19')
    s = job['state']['th']
    assert s['pos']['S005.BK']['d'] == '2027-01-19' and s['cash'] >= 0 and len(job['sent']) >= n


def test_before_the_close_only_yesterday_counts(job):
    job['go']('2027-01-18', 8)      # 15:10 in Bangkok, market still open
    assert job['state']['th']['last'] == '2027-01-15'


def test_late_prices_make_no_orders_and_the_next_try_catches_up(job):
    job['go']('2027-01-15')
    job['late'] = True
    with pytest.raises(RuntimeError, match='late'):
        job['go']('2027-01-18')
    assert job['state']['th']['last'] == '2027-01-15' and k.view('th')['late'] == '2027-01-18'
    with pytest.raises(RuntimeError, match='late'):
        job['go']('2027-01-18', 12)
    assert [e['title'] for e in job['sent']] == ["🟠 Thailand: prices are late, don't trade yet"]      # told once
    job['late'] = False
    job['go']('2027-01-18', 13)
    assert job['state']['th']['last'] == '2027-01-18' and k.view('th')['late'] is None


def test_a_stock_yahoo_dropped_stops_the_job_for_some_days_then_is_kept_at_its_last_price(job):
    job['go']('2027-01-15')
    gone = {'n': 100, 'cost': 10.0, 'paid': 10.0, 'spent': 1000.0, 'px': 10.0, 'hi': 10.0, 'd': '2026-01-05', 'seen': '2027-01-15', 'got': 0.0, 'xd': []}
    job['state']['th']['pos']['GONE.BK'] = gone
    with pytest.raises(RuntimeError, match='GONE'):
        job['go']('2027-01-18')
    gone['seen'] = '2026-12-15'
    job['go']('2027-01-18', 12)
    assert job['state']['th']['pos']['GONE.BK']['px'] == 10.0 and next(h for h in k.view('th')['hold'] if h['t'] == 'GONE')['quiet']


def test_works_without_a_discord_channel_and_does_not_send_old_orders_later(job):
    job['hook'] = ''
    job['go']('2027-01-15')
    assert job['go']('2027-01-18')['sent'] is False and k.view('th')['discord'] is False
    job['hook'] = 'https://discord.test/secret'
    job['go']('2027-01-18', 12)
    assert job['sent'] == []


def test_a_day_yahoo_lost_from_the_fund_is_still_a_trading_day(job):
    job['fund'].drop(pd.Timestamp('2027-01-18'), inplace=True)
    job['go']('2027-01-15')
    assert job['go']('2027-01-18')['sent']
    job['fund'].drop(pd.Timestamp('2027-01-19'), inplace=True)
    job['go']('2027-01-20')
    assert job['state']['th']['pos']['S005.BK']['d'] == '2027-01-19'


def test_a_failed_message_is_tried_again(job, monkeypatch):
    job['go']('2027-01-15')
    monkeypatch.setattr(k, '_send', lambda m, e: (_ for _ in ()).throw(RuntimeError('not sent')))
    with pytest.raises(RuntimeError):
        job['go']('2027-01-18')
    monkeypatch.setattr(k, '_send', lambda m, e: job['sent'].extend(e))
    job['go']('2027-01-18', 12)
    assert len(job['sent']) == 1


def test_orders_discord_missed_all_evening_are_sent_the_next_day_marked_late(job, monkeypatch):
    job['go']('2027-01-15')
    monkeypatch.setattr(k, '_send', lambda m, e: (_ for _ in ()).throw(RuntimeError('not sent')))
    with pytest.raises(RuntimeError):
        job['go']('2027-01-18')
    monkeypatch.setattr(k, '_send', lambda m, e: job['sent'].extend(e))
    job['go']('2027-01-19')
    assert 'S005' in job['sent'][0]['description'] and 'late' in job['sent'][0]['description'] and 'Tuesday 19 January' in job['sent'][0]['description']


def test_an_account_survives_yahoo_losing_its_first_day(job):
    job['go']('2027-01-15')
    first = pd.Timestamp('2027-01-15')
    for f in (job['fund'], *job['always']):
        f.drop(first, inplace=True)
    job['go']('2027-01-18')
    assert job['state']['th']['last'] == '2027-01-18' and k.view('th')['curve'][-1][2] == pytest.approx(0, abs=1)


def test_saved_stock_list_is_used_when_the_download_fails(job, monkeypatch):
    job['go']('2027-01-15')
    monkeypatch.setattr(k, 'universe', lambda m: (_ for _ in ()).throw(RuntimeError('no list')))
    assert job['go']('2027-01-18')['stocks_scanned'] == 120


def test_monthly_markets_fetch_the_stock_list_before_the_day_they_need_it(monkeypatch):
    box, calls = {}, []
    monkeypatch.setattr(k, 'prices', lambda tickers, start: {t: frame(100)[:'2027-01-06'] for t in tickers})
    monkeypatch.setattr(k, 'universe', lambda m: calls.append(m) or {'A.AX': 'A'})
    monkeypatch.setattr(k, 'load', lambda m: box.get(m))
    monkeypatch.setattr(k, 'save', lambda m, s: box.update({m: s}))
    k.run('au', now=datetime(2027, 1, 6, 8, tzinfo=timezone.utc))
    k.run('au', now=datetime(2027, 1, 6, 9, tzinfo=timezone.utc))
    assert calls == ['au'] and box['au']['universe'] == {'A.AX': 'A'} and box['au']['orders'] is None


def test_the_list_is_shown_from_the_first_day_without_orders(monkeypatch):
    box, names = {}, {f'S{i:03d}.AX': f'Company {i}' for i in range(60)}
    px = {t: frame(grow(1 + i / 100)) for i, t in enumerate(names)}
    monkeypatch.setattr(k, 'prices', lambda tickers, start: {t: px.get(t, frame(100))[:box['until']] for t in tickers})
    monkeypatch.setattr(k, 'universe', lambda m: names)
    monkeypatch.setattr(k, 'load', lambda m: box.get(m))
    monkeypatch.setattr(k, 'save', lambda m, s: box.update({m: s}))
    monkeypatch.setattr(k, 'webhook', lambda m: '')
    for day in (4, 5, 11):
        box['until'] = f'2027-01-{day:02d}'
        k.run('au', now=datetime(2027, 1, day, 8, tzinfo=timezone.utc))
        v = k.view('au')
        assert len(v['top']) == 15 and v['orders'] is None and box['au']['month'] is None
        assert v['top_at'] == ('2027-01-11' if day == 11 else '2027-01-04')


def test_a_failed_stock_list_does_not_stop_the_daily_check(monkeypatch):
    box = {}
    monkeypatch.setattr(k, 'prices', lambda tickers, start: {t: frame(100)[:'2027-01-05'] for t in tickers})
    monkeypatch.setattr(k, 'universe', lambda m: (_ for _ in ()).throw(RuntimeError('no list')))
    monkeypatch.setattr(k, 'load', lambda m: box.get(m))
    monkeypatch.setattr(k, 'save', lambda m, s: box.update({m: s}))
    k.run('us', now=datetime(2027, 1, 6, 2, tzinfo=timezone.utc))
    assert box['us']['last'] == '2027-01-05' and k.view('us')['top'] == []


def test_thai_message_names_the_day_to_place_orders():
    s = account('th', '2027-01-15', **{'AAA.BK': (100, 10.0)})
    s['pos']['AAA.BK'].update(px=8.0)
    s = k.decide('th', s, True, None, datetime(2027, 1, 16).date(), False)      # decided on a Friday
    e, = k.build_embeds('th', s)
    assert e['title'] == '🔴 Thailand: sell on Monday 18 January' and 'From 10:00 Bangkok time' in e['description'] and '<t:1800241200:f>' in e['description']


def test_error_text_never_holds_the_webhook_link(monkeypatch):
    monkeypatch.setattr(k, 'webhook', lambda m: 'https://discord.test/secret')
    monkeypatch.setattr('output.notifications._persist_notification_event', lambda *a: None)
    def fail(url, **kw):
        raise k.requests.ConnectionError(f'cannot reach {url}')
    monkeypatch.setattr(k.requests, 'post', fail)
    with pytest.raises(RuntimeError) as e:
        k.send_test('au')
    assert 'secret' not in str(e.value) and 'ConnectionError' in str(e.value)


# ── Stock list and message ────────────────────────────────────────────────────
def test_stock_list_leaves_out_funds_and_foreign_certificates_and_has_a_backup(monkeypatch):
    real = [(f'C{i}X.BK', f'Company {i} Public Company Limited', 1e8) for i in range(110)]
    odd = [('AAPL80.BK', 'Apple Inc.', 1e9), ('AOT-R.BK', 'Airports of Thailand', 1e9), ('CPNREIT.BK', 'CPN Retail Growth Leasehold REIT', 1e9), ('S11.BK', 'S 11 Group Public Company Limited', 1e8)]
    monkeypatch.setattr(k, '_from_yahoo', lambda m: (_ for _ in ()).throw(ValueError('blocked')))
    monkeypatch.setattr(k, '_from_tradingview', lambda m: real + odd)
    got = k.universe('th')
    assert len(got) == 111 and 'S11.BK' in got and got['C1X.BK'] == 'Company 1'


def test_message_reads_well(monkeypatch):
    s = account('au', '2027-01-15', **{'AMP.AX': (2328, 2.5)})
    s['pos']['AMP.AX'].update(px=2.05)
    s['names'] = {'S00.AX': 'Global Lithium'}
    s = k.decide('au', s, False, rows([f'S{i:02d}.AX' for i in range(40)], new=False), NEXT, True)
    sell, buy = k.build_embeds('au', s)
    assert sell['title'] == '🔴 Australia: sell on Tuesday 19 January' and buy['title'] == '🟢 Australia: buy on Tuesday 19 January'
    assert '**AMP** · all you own · left the list · result −18%' in sell['description']
    assert buy['description'].count('% of account') in (14, 15) and '**S00** Global Lithium · 6.6% of account · rank 1 of 40' in buy['description']
    assert not any(w in words([sell, buy]) for w in ('nan', 'None', 'shares', 'A$'))      # amounts only fit one account size


def test_an_order_is_a_share_of_the_account():
    s = account('th', '2027-01-15')
    s['orders'] = s['message'] = {'date': '2027-01-15', 'fill_from': '2027-01-18', 'list': [{'o': 'BUY', 't': 'A.BK', 'n': 8500, 'px': 11.7}]}
    assert k.share(s, s['orders']['list'][0]) == 9.9


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def test_next_check_gives_the_exact_time():
    at = lambda m, state, now: k.next_check(m, state, utc(now))[:16]
    assert at('th', {'last': '2027-01-14'}, '2027-01-15T03:00') == '2027-01-15T11:10'       # 18:10 in Bangkok
    assert at('th', {'last': '2027-01-14'}, '2027-01-15T11:30') == '2027-01-15T12:40'       # still nothing: the second try
    assert at('th', {'last': '2027-01-15'}, '2027-01-15T11:30') == '2027-01-18T11:10'       # done, so Monday
    assert at('th', {'last': '2027-04-12'}, '2027-04-12T12:00') == '2027-04-16T11:10'       # after Songkran
    assert at('us', None, '2027-01-04T03:00') == '2027-01-15T23:20'                         # New Year's Day is not counted
    assert at('au', None, '2027-01-04T03:00') == '2027-01-15T06:40'
    assert at('us', {'last': '2027-01-15', 'month': '2027-01'}, '2027-01-20T03:00') == '2027-02-12T23:20'
    assert at('us', {'last': '2027-01-14', 'late': '2027-01-15'}, '2027-01-16T00:00') == '2027-01-16T00:50'


def test_orders_open_on_the_next_day_the_market_is_open():
    assert k.opens_at('us', '2027-01-16').isoformat() == '2027-01-19T09:30:00-05:00'        # Monday is Martin Luther King Day
    assert k.opens_at('th', '2026-12-31').isoformat() == '2027-01-04T10:00:00+07:00'
    assert k.opens_at('au', '2027-01-16').isoformat() == '2027-01-18T10:00:00+11:00'


def test_charts_only_open_for_stocks_on_the_page(monkeypatch):
    import main_app
    s = account('us', '2027-01-15', **{'S': (10, 20.0)})
    asked = []
    monkeypatch.setattr(k, 'load', lambda m: s if m == 'us' else None)
    monkeypatch.setattr(k, '_drawn', {})
    monkeypatch.setattr(k, 'prices', lambda t, start: asked.append(t) or {t[0]: frame(10).assign(High=11.0, Low=9.0)})
    with TestClient(main_app.app) as client:
        got = client.get('/api/market-chart/us/S').json()['candles']
        client.get('/api/market-chart/us/S')
        assert asked == [['S']] and got[-1][1:] == [10.0, 11.0, 9.0, 10.0]
        assert [client.get(f'/api/market-chart/{x}').status_code for x in ('us/AAPL', 'th/S', 'xx/S')] == [404, 404, 404]
        assert client.get('/api/market-chart/btc/BTC').status_code == 200 and asked[-1] == ['BTC-USD']
        monkeypatch.setattr(k, '_drawn', {})
        monkeypatch.setattr(k, 'prices', lambda t, start: (_ for _ in ()).throw(ValueError('Yahoo is down')))
        assert client.get('/api/market-chart/us/S').status_code == 503


def test_moves_show_the_change_and_the_strength_against_the_market(monkeypatch):
    import main_app
    s = account('us', '2027-01-15', **{'S': (10, 20.0), 'FLAT': (10, 20.0), 'HALT': (10, 20.0), 'NEW': (10, 20.0)})
    asked, fund = [], frame(100.0)
    up = frame(grow(6.0, wiggle=0))
    px = {k.MARKETS['us']['fund']: fund, 'S': up, 'FLAT': frame(10.0), 'HALT': frame(10.0).iloc[:-30], 'NEW': frame(10.0).iloc[-5:]}
    monkeypatch.setattr(k, 'load', lambda m: s if m == 'us' else None)
    monkeypatch.setattr(k, '_moves', {})
    monkeypatch.setattr(k, 'prices', lambda t, start: asked.append(sorted(t)) or px)
    with TestClient(main_app.app) as client:
        got = client.get('/api/market-moves/us').json()
        client.get('/api/market-moves/us')
        assert len(asked) == 1 and got['day'] == fund.index[-1].date().isoformat()
        c, one = up.Close, got['stocks']['S']
        month = c[:c.index[-1] - pd.DateOffset(months=1)].iloc[-1]
        assert one['m1'] == round((c.iloc[-1] / month - 1) * 100, 1) and one['m3'] > one['m1'] > 0 and one['rs'] >= 80
        flat = got['stocks']['FLAT']
        assert (flat['d'], flat['m1'], flat['m3']) == (0, 0, 0) and 60 <= flat['rs'] <= 75
        assert got['stocks']['HALT']['d'] is None and got['stocks']['HALT']['rs'] is None
        assert got['stocks']['NEW']['m1'] is None and got['stocks']['NEW']['rs'] is None and got['market']['rs'] is None
        assert client.get('/api/market-moves/th').json()['stocks'] == {} and client.get('/api/market-moves/xx').status_code == 404
        # Yahoo's daily list lacks the last day for some hours: the 5-minute price fills it
        monkeypatch.setattr(k, '_moves', {})
        s['last'], day = '2027-03-01', pd.Timestamp('2027-03-01')
        monkeypatch.setattr(k, '_last_day', lambda t: {x: pd.DataFrame(dict(Open=v, High=v, Low=v, Close=v), index=[day]) for x, v in (('SPY', 101.0), ('FLAT', 10.5))})
        got = client.get('/api/market-moves/us').json()
        assert got['day'] == '2027-03-01' and got['market']['d'] == 1.0 and got['stocks']['FLAT']['d'] == 5.0 and got['stocks']['S']['d'] is None
        monkeypatch.setattr(k, '_moves', {})
        monkeypatch.setattr(k, 'prices', lambda t, start: {})
        assert client.get('/api/market-moves/us').status_code == 503


def test_the_chart_has_the_last_day_when_yahoos_daily_list_lacks_it(monkeypatch):
    days = pd.to_datetime(['2027-01-14 09:30', '2027-01-15 09:30', '2027-01-15 09:35'])
    raw = pd.DataFrame({('S', 'Open'): [1.0, 10.0, 11.0], ('S', 'High'): [1.0, 12.0, 11.5], ('S', 'Low'): [1.0, 9.0, 10.0], ('S', 'Close'): [1.0, 11.0, 10.5]}, index=days)
    monkeypatch.setattr('yfinance.download', lambda *a, **kw: raw)
    monkeypatch.setattr(k, '_drawn', {})
    monkeypatch.setattr(k, 'prices', lambda t, start: {'S': frame(10.0).assign(High=10.0, Low=10.0)[:'2027-01-14']})
    assert k.candles('S', '2027-01-15')[-1] == ['2027-01-15', 10.0, 12.0, 9.0, 10.5]
    monkeypatch.setattr(k, '_drawn', {})
    monkeypatch.setattr(k, '_last_day', lambda t: 1 / 0)      # the chart still opens without that day
    assert k.candles('S', '2027-01-15')[-1][0] == '2027-01-14'


def test_visitors_do_not_queue_when_yahoo_is_down(monkeypatch):
    tries = []
    monkeypatch.setattr(k, 'load', lambda m: account('us', '2027-01-15', S=(10, 20.0)))
    monkeypatch.setattr(k, '_moves', {})
    monkeypatch.setattr(k, 'prices', lambda t, start: tries.append(1) or 1 / 0)
    for _ in range(3):
        with pytest.raises(Exception):
            k.moves('us')
    assert len(tries) == 1


def test_fills_of_a_day_with_late_closing_prices_are_not_traded_again(monkeypatch):
    s = k.decide('th', account('th', '2027-01-18'), True, rows(['A.BK']), NEXT, False)
    want = s['orders']['list'][0]['n']
    _, s = at_the_open(monkeypatch, s, {'A': {'bid': [], 'offer': [(10.1, 90_000)]}})
    did, s = at_the_open(monkeypatch, s, {'A': {'bid': [], 'offer': [(12.0, 90_000)]}}, day=20)      # Tuesday's closes never came
    assert 'skipped' in did
    p = filled('th', s, {'A.BK': frame(10.0)}, '2027-01-20')['pos']['A.BK']
    assert p['n'] == want and p['paid'] == pytest.approx(10.1) and p['d'] == '2027-01-19'


def test_an_order_told_before_a_holiday_keeps_its_real_day():
    s = account('th', '2027-01-04', **{'A.BK': (100, 5.0)})
    o = {'o': 'SELL', 't': 'A.BK', 'n': 100, 'px': 5.0, 'why': 'trail', 'rank': None, 'g': -3.0, 'from': '2026-12-31'}
    s['message'] = {'date': '2027-01-04', 'fill_from': '2027-01-05', 'list': [o], 'up': True, 'keep': 0, 'sent': False}
    assert 'Told before, for Monday 4 January' in k.build_embeds('th', s)[0]['description']


def test_no_live_prices_on_a_public_holiday_is_not_a_failure(monkeypatch):
    s = account('th', '2026-12-30')
    s['orders'] = {'date': '2026-12-30', 'fill_from': '2026-12-31', 'list': [{'o': 'BUY', 't': 'A.BK', 'n': 100, 'px': 5.0, 'why': 'high', 'rank': None, 'from': '2026-12-31'}]}
    monkeypatch.setattr(k, 'load', lambda m: s)
    monkeypatch.setattr('app.core.order_book.read', lambda symbols: {})
    assert k.fill(datetime(2026, 12, 31, 3, 1, tzinfo=timezone.utc)) == {'skipped': 'the market is closed today'}
    with pytest.raises(RuntimeError, match='no live bids'):      # an open day without prices is still a failure
        k.fill(datetime(2027, 1, 4, 3, 1, tzinfo=timezone.utc))


# ── Pages ─────────────────────────────────────────────────────────────────────
def test_home_is_the_markets_page_and_old_links_still_open_the_old_pages(monkeypatch):
    import main_app
    monkeypatch.setattr(k, 'load', lambda m: None)
    with TestClient(main_app.app) as client:
        assert all('markets.js?v=' in client.get(p).text for p in ('/', '/?tab=us', '/backtest'))   # old links open the new page
        assert all('theme.js?v=' in client.get(p).text for p in ('/', '/?tab=chart')) and all(client.get(f'/static/{f}').status_code == 200 for f in ('theme.js', 'world.json'))
        body = client.get('/api/markets').json()
        assert set(body) == {'th', 'au', 'us'} and not body['th']['started'] and body['us']['info']


def test_an_order_unsent_over_a_weekend_is_not_called_late_before_monday(monkeypatch):
    got, s = [], k.new_state('th')
    s['message'] = {'date': '2027-01-15', 'fill_from': '2027-01-16', 'up': True, 'keep': 0, 'sent': False,
                    'list': [{'o': 'BUY', 't': 'A.BK', 'n': 100, 'px': 10.0, 'why': 'high', 'rank': None, 'g': None, 'from': '2027-01-16'}]}
    monkeypatch.setattr(k, 'webhook', lambda m: 'x')
    monkeypatch.setattr(k, 'save', lambda m, s: None)
    monkeypatch.setattr(k, '_send', lambda m, e: got.append(words(e)))
    for day, hour in ((17, 12), (18, 11)):
        s['message']['sent'] = False
        k._post('th', s, k._clock('Asia/Bangkok', date(2027, 1, day), hour, 0))
    assert 'late' not in got[0] and 'Monday 18 January' in got[0] and 'This message is late' in got[1]


# ── Live bids and offers ──────────────────────────────────────────────────────
def at_the_open(monkeypatch, s, books, clock='10:01', day=19):
    from app.core import order_book
    box = {'s': s}
    monkeypatch.setattr(k, 'load', lambda m: json.loads(json.dumps(box['s'])))
    monkeypatch.setattr(k, 'save', lambda m, x: box.update(s=x))
    monkeypatch.setattr(order_book, 'read', lambda symbols: {t: b for t, b in books.items() if t in symbols})
    hour, minute = map(int, clock.split(':'))
    return k.fill(datetime(2027, 1, day, hour - 7, minute, tzinfo=timezone.utc)), box['s']


def test_a_buy_pays_the_offers_and_only_the_fee_on_top(monkeypatch):
    s = k.decide('th', account('th', '2027-01-18'), True, rows(['A.BK']), NEXT, False)
    want = s['orders']['list'][0]['n']
    did, s = at_the_open(monkeypatch, s, {'A': {'bid': [(10.0, 9999)], 'offer': [(10.1, 5000), (10.2, 90_000)]}})
    assert did['fills'][0]['filled'] == want
    out = filled('th', s, {'A.BK': frame(10.0)})
    p, money = out['pos']['A.BK'], 5000 * 10.1 + (want - 5000) * 10.2
    assert p['n'] == want and p['paid'] == pytest.approx(money / want) and p['spent'] == pytest.approx(money * 1.0017)
    assert out['cash'] == pytest.approx(1_000_000 - p['spent']) and out['orders'] is None


def test_a_thin_book_fills_part_and_later_slots_add_to_it(monkeypatch):
    s = k.decide('th', account('th', '2027-01-18'), True, rows(['A.BK']), NEXT, False)
    want = s['orders']['list'][0]['n']
    _, s = at_the_open(monkeypatch, s, {'A': {'bid': [], 'offer': [(10.0, 1050)]}})
    assert s['orders']['list'][0]['live']['n'] == 1000                    # whole lots only
    did, s = at_the_open(monkeypatch, s, {'A': {'bid': [], 'offer': [(10.5, 2000)]}}, '10:10')
    assert did['fills'][0]['filled'] == 3000 < want
    out = filled('th', s, {'A.BK': frame(10.0)})
    assert out['pos']['A.BK']['n'] == 3000 and out['orders'] is None      # the rest of a buy is dropped that day


def test_a_sell_takes_the_bids_and_keeps_what_nobody_bought(monkeypatch):
    s = account('th', '2027-01-18', **{'A.BK': (3000, 10.0)})
    s['pos']['A.BK'].update(px=8.0, got=300.0)
    s = k.decide('th', s, True, None, NEXT, False)
    _, s = at_the_open(monkeypatch, s, {'A': {'bid': [(7.9, 1000)], 'offer': [(8.0, 9999)]}})
    out = filled('th', s, {'A.BK': frame(8.0)}, '2027-01-19')
    p = out['pos']['A.BK']
    assert p['n'] == 2000 and p['spent'] == pytest.approx(20_000) and p['got'] == pytest.approx(200)
    assert out['trades'][0]['n'] == 1000 and out['trades'][0]['px'] == 7.9 and out['cash'] == pytest.approx(970_000 + 7900 - 50)
    assert out['orders']['list'][0]['n'] == 2000 and 'live' not in out['orders']['list'][0]
    out = filled('th', out, {'A.BK': frame(8.0)}, '2027-01-20')           # no live prices the next day: the opening price
    assert not out['pos'] and out['orders'] is None


def test_nobody_selling_means_no_buy_and_nobody_buying_means_wait(monkeypatch):
    s = account('th', '2027-01-18', **{'OLD.BK': (3000, 10.0)})
    s['pos']['OLD.BK'].update(px=8.0)
    s = k.decide('th', s, True, rows(['NEW.BK']), NEXT, False)
    _, s = at_the_open(monkeypatch, s, {'NEW': {'bid': [(13.0, 9)], 'offer': []}, 'OLD': {'bid': [], 'offer': [(7.0, 9)]}})
    out = filled('th', s, {'OLD.BK': frame(8.0), 'NEW.BK': frame(13.0)}, '2027-01-19')
    assert list(out['pos']) == ['OLD.BK'] and [o['t'] for o in out['orders']['list']] == ['OLD.BK']


def test_live_buys_never_cost_more_than_the_cash(monkeypatch):
    names = [f'S{i}' for i in range(10)]
    s = k.decide('th', account('th', '2027-01-18'), True, rows([f'{t}.BK' for t in names]), NEXT, False)
    _, s = at_the_open(monkeypatch, s, {t: {'bid': [], 'offer': [(12.0, 10**7)]} for t in names})
    out = filled('th', s, {f'{t}.BK': frame(10.0) for t in names})
    assert 0 <= out['cash'] < 200_000 and all(p['n'] % 100 == 0 for p in out['pos'].values())


def test_live_prices_from_a_closed_day_are_not_used(monkeypatch):
    s = k.decide('th', account('th', '2027-01-18'), True, rows(['A.BK']), NEXT, False)
    _, s = at_the_open(monkeypatch, s, {'A': {'bid': [], 'offer': [(99.0, 10**7)]}})
    holiday = {'A.BK': frame(10.0).drop(pd.Timestamp('2027-01-19')), FUND['th']: frame(100).drop(pd.Timestamp('2027-01-19'))}
    out = k.settle('th', s, holiday, pd.Timestamp('2027-01-20'))
    assert out['pos']['A.BK']['paid'] == 10.0


def test_no_answer_from_settrade_is_reported_and_leaves_the_orders_alone(monkeypatch):
    s = k.decide('th', account('th', '2027-01-18'), True, rows(['A.BK']), NEXT, False)
    with pytest.raises(RuntimeError, match='opening price'):
        at_the_open(monkeypatch, s, {})
    assert at_the_open(monkeypatch, account('th', '2027-01-18'), {})[0] == {'orders': 0, 'live_prices': False}
    assert at_the_open(monkeypatch, s, {'PTT': {}}, day=18)[0] == {'orders': 0, 'live_prices': True}      # not due yet


def test_reading_the_order_book_uses_real_prices_only(monkeypatch):
    from app.core import order_book, settrade_client

    class Live:
        call_backer = type('C', (), {'stopped': False, 'stop': lambda self: setattr(self, 'stopped', True)})()

        def subscribe_bid_offer(self, symbol, on_message, args):
            flag, price = ('ATO', 0.0) if symbol == 'EARLY' else ('NORMAL', 5.0)
            data = {'bid_flag': flag, 'ask_flag': flag, 'bid_price1': price, 'bid_volume1': 300, 'ask_price1': 0.0, 'ask_volume1': 0}
            return type('S', (), {'start': lambda _: on_message({'is_success': symbol != 'BAD', 'data': data}, *args)})()
    monkeypatch.setattr(settrade_client, 'get_realtime', Live)
    assert order_book.read(['A', 'EARLY', 'BAD'], wait=.01) == {'A': {'bid': [(5.0, 300)], 'offer': []}}
    assert Live.call_backer.stopped
