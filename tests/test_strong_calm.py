from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from app.core import strong_calm as sc

RANKED = [f'S{i:02d}' for i in range(40)]
JAN = pd.bdate_range('2027-01-04', '2027-02-26')          # pretend SET days: 4 Jan is trading day 1
at = lambda d, h=1: datetime.fromisoformat(f'{d}T{h:02d}:20').replace(tzinfo=timezone.utc)   # 01:20 UTC = 08:20 Bangkok


def frame(days, price=10.0, divs=None):
    ix = pd.DatetimeIndex(days)
    return pd.DataFrame({'Open': price, 'Close': price, 'Volume': 1e7, 'Stock Splits': 0.0,
                         'Dividends': [(divs or {}).get(str(d.date()), 0.0) for d in ix]}, index=ix)


def first(ranked=RANKED, close=None):
    return sc.plan(sc.new_state(), ranked, close or {t: 10.0 for t in RANKED}, date(2027, 1, 18), '2027-01')


def filled(state=None, until='2027-01-18'):
    days = [d for d in JAN if d <= pd.Timestamp(until)]
    return sc.settle(state or first(), {t: frame(days) for t in [*RANKED, *sc.BENCH]}, date.fromisoformat(until))


def test_first_list_buys_ten_equal_places_in_lots_of_100():
    s = filled()
    assert list(s['pos']) == RANKED[:10] and s['cash'] >= 0
    assert {p['sh'] for p in s['pos'].values()} == {9900}      # 100,000 baht / 10.04
    assert s['events'][0]['filled'] == '2027-01-18'


def test_sells_only_past_place_30_and_buys_the_best_not_held():
    ranked = ['NEW', *RANKED[2:10], *RANKED[10:30], 'S00', 'S01']      # S00 is now 30th, S01 31st
    assert ranked.index('S00') == 29
    s = sc.plan(filled(), ranked, {t: 10.0 for t in [*RANKED, 'NEW']}, date(2027, 2, 15), '2027-02')
    e = s['events'][-1]
    assert [o['t'] for o in e['sell']] == ['S01'] and [o['t'] for o in e['buy']] == ['NEW']
    assert 'S00' in e['keep'] and len(e['keep']) == 9


def test_no_purchase_above_a_tenth_and_never_more_cash_than_there_is():
    s = filled()
    s['pos']['S05']['px'] = 30.0
    close = {**{t: 10.0 for t in RANKED}, 'S05': 30.0}
    e = sc.plan(s, [t for t in RANKED if t not in ('S05', 'S06')], close, date(2027, 2, 15), '2027-02')['events'][-1]
    worth = s['cash'] + sum(p['sh'] * close[t] for t, p in s['pos'].items())
    assert len(e['buy']) == 2 and all(o['thb'] <= worth / 10 for o in e['buy'])


def test_stock_too_expensive_for_one_lot_is_passed_over():
    s = first(close={**{t: 10.0 for t in RANKED}, 'S03': 5000.0})
    assert [o['t'] for o in s['events'][0]['buy']] == [t for t in RANKED[:11] if t != 'S03']


def test_ranking_adds_gain_and_calm_and_leaves_out_bad_stocks():
    days = pd.bdate_range('2025-06-02', '2027-01-15')
    n = len(days)
    def stock(year_gain, swing, volume=1e7, last_month=1.0):
        c = [10 * year_gain ** (i / n) * (1 + swing * (i % 2)) * (last_month if i > n - 20 else 1) for i in range(n)]
        f = frame(days)
        return f.assign(Close=c, Open=c, Volume=volume)
    px = {'TDEX': frame(days), 'BEST': stock(1.8, .001), 'WILD': stock(1.6, .05), 'FLAT': stock(1.0, .002), 'BAD': stock(.7, .06),
          'QUIET': stock(2, 0, volume=100), 'YOUNG': stock(2, 0).tail(200), 'JUMP': stock(1.5, .01, last_month=2.0),
          'STOPPED': stock(2, 0).iloc[:-10]}
    ranked = sc.rank(px, days[-1])
    assert ranked[0] == 'BEST' and ranked[-1] == 'BAD' and set(ranked) == {'BEST', 'WILD', 'FLAT', 'BAD'}


def test_ranking_never_uses_later_prices():
    days = pd.bdate_range('2025-06-02', '2027-01-29')
    grow = lambda g: frame(days).assign(Close=[10 * g ** (i / len(days)) for i in range(len(days))])
    px = {'TDEX': frame(days), 'A': grow(1.5), 'B': grow(1.2)}
    before = sc.rank(px, days[-11])
    px['B'].loc[days[-10]:, 'Close'] = 500.0
    assert sc.rank(px, days[-11]) == before


def test_latest_month_does_not_count_towards_the_gain():
    days = pd.bdate_range('2025-06-02', '2027-01-15')
    late = frame(days)
    late.loc[days[-15]:, 'Close'] = 12.0                      # +20%, but only in the last three weeks
    steady = frame(days).assign(Close=[10 + i * .002 for i in range(len(days))])
    assert sc.rank({'TDEX': frame(days), 'LATE': late, 'STEADY': steady}, days[-1])[0] == 'STEADY'


@pytest.fixture
def job(monkeypatch):
    box = {'state': None, 'sent': [], 'fetched': 0, 'ranked': RANKED}
    monkeypatch.setattr(sc, 'load', lambda: json.loads(json.dumps(box['state'])))
    monkeypatch.setattr(sc, 'save', lambda s: box.update(state=json.loads(json.dumps(s))))
    def prices(ts, start):
        return {t: frame([d for d in JAN if d < pd.Timestamp(box['today'])]) for t in ts}
    def fetch(today, held=()):
        box['fetched'] += 1
        return prices([*RANKED, *held, *sc.BENCH], None), {}
    monkeypatch.setattr(sc, 'prices', prices)
    monkeypatch.setattr(sc, 'fetch', fetch)
    monkeypatch.setattr(sc, 'rank', lambda px, day: box['ranked'])
    monkeypatch.setattr(sc, '_send', box['sent'].append)
    def run(day):
        box['today'] = day
        return sc.run_day(now=at(day))
    box['run'] = run
    sc._cache.clear()
    yield box
    sc._cache.clear()


def test_list_is_made_once_on_the_morning_after_trading_day_10(job):
    assert 'skipped' in job['run']('2027-01-08') and 'skipped' in job['run']('2027-01-15')   # 9 days finished
    assert job['state'] is None and job['fetched'] == 0
    job['run']('2027-01-18')                                   # Fri 15 Jan was day 10
    job['run']('2027-01-18')
    job['run']('2027-01-19')
    assert len(job['sent']) == 1 and job['fetched'] == 1
    assert job['state']['events'][0]['date'] == '2027-01-18' and job['state']['checked'] == '2027-01-15'


def test_missed_list_is_caught_up_but_not_late_in_the_month(job):
    assert 'skipped' in job['run']('2027-01-29')
    job['run']('2027-02-17')                                   # 12 days finished
    assert job['state']['events'][0]['month'] == '2027-02'


def test_next_month_settles_first_then_plans(job):
    job['run']('2027-01-18')
    job['ranked'] = RANKED[1:]
    job['run']('2027-02-15')
    s = job['state']
    assert s['events'][0]['filled'] == '2027-01-18' and [o['t'] for o in s['events'][1]['sell']] == ['S00']
    assert s['last'] == '2027-02-12' and len(job['sent']) == 2


def test_failed_send_is_retried_without_a_new_list(job, monkeypatch):
    good = sc._send
    def boom(e):
        raise RuntimeError('no')
    monkeypatch.setattr(sc, '_send', boom)
    with pytest.raises(RuntimeError):
        job['run']('2027-01-18')
    monkeypatch.setattr(sc, '_send', good)
    job['run']('2027-01-18')
    assert len(job['sent']) == 1 and job['fetched'] == 1


def test_run_after_the_open_waits_for_the_next_open(job):
    job['today'] = '2027-01-18'
    sc.run_day(now=at('2027-01-18', 5))                        # noon in Bangkok
    assert job['state']['events'][0]['date'] == '2027-01-19'


def test_too_few_stocks_stops_the_job_and_saves_nothing(job):
    job['ranked'] = RANKED[:20]
    with pytest.raises(RuntimeError, match='Only 20'):
        job['run']('2027-01-18')
    assert job['state'] is None


def test_held_stock_missing_from_the_download_stops_the_list(monkeypatch):
    names = [f'X{i:03d}' for i in range(120)]
    monkeypatch.setattr(sc, '_tv', lambda c, **q: [{'name': t, 'description': t, 'close': 10, 'average_volume_60d_calc': 1e7} for t in names])
    monkeypatch.setattr(sc, 'prices', lambda ts, start: {t: frame(JAN) for t in ts if t != 'X005'})
    with pytest.raises(RuntimeError, match='X005'):
        sc.fetch(date(2027, 2, 15), {'X005'})


def test_message():
    e = sc.build_embed(first())
    assert '**First list. Start with ฿1,000,000 on paper.**' in e['description'] and '🟢 **S00** 9,900 shares' in e['description']
    s = sc.plan(filled(), RANKED[1:], {t: 10.0 for t in RANKED}, date(2027, 2, 15), '2027-02')
    e = sc.build_embed(s)
    assert e['author']['name'] == '▲ 15 February 2027 · 1 sell · 1 buy'
    assert '**SELL 1 · fell out of the top 30**\n🔴 **S00** all 9,900 shares' in e['description'] and '**KEEP 9**' in e['description']


def test_webhook_link_never_reaches_the_error(monkeypatch):
    import app.config
    import output.notifications as n
    import requests
    secret = 'https://discord.test/api/webhooks/1/SECRET'
    monkeypatch.setattr(app.config, 'DISCORD_WEBHOOK_STRONG_CALM', secret)
    monkeypatch.setattr(n, '_persist_notification_event', lambda *a: None)
    def boom(*a, **k):
        raise requests.ConnectionError(f'failed for {secret}')
    monkeypatch.setattr(sc.requests, 'post', boom)
    with pytest.raises(RuntimeError) as e:
        sc._send({})
    assert 'SECRET' not in str(e.value)


def test_days_with_missing_volume_still_count():
    f = frame(JAN)
    f.loc['2027-01-06':'2027-01-08', 'Volume'] = 0             # Yahoo did this in 2024
    assert sc.trading_days(f, date(2027, 1, 15)) == 10


def test_suspended_stock_is_left_out():
    days = pd.bdate_range('2025-06-02', '2027-01-15')
    halted = frame(days)
    halted.loc[days[-8]:, 'Volume'] = 0                        # Yahoo repeats the last price with no volume
    assert sc.rank({'TDEX': frame(days), 'HALTED': halted, 'OK': frame(days)}, days[-1]) == ['OK']


def test_next_check_moves_on_after_a_list_or_a_missed_month():
    assert sc.next_check(None, date(2027, 2, 1)) == '2027-02-15'
    assert sc.next_check(None, date(2027, 2, 24)) == '2027-03-15'
    assert sc.next_check({'events': [{'month': '2027-02'}]}, date(2027, 2, 12)) == '2027-03-15'


def test_page_data_before_and_after_the_start(job):
    v = sc.view(now=at('2027-01-05'))
    assert v == {'started': False, 'start_cash': 1_000_000.0, 'keep_rank': 30, 'next': '2027-01-15'}
    sc._cache.clear()
    job['run']('2027-01-18')
    v = sc.view(now=at('2027-01-18'))
    assert v['started'] and len(v['waiting']['buy']) == 10 and v['stocks'] == []
    sc._cache.clear()
    job['today'] = '2027-01-20'
    v = sc.view(now=at('2027-01-20'))
    assert v['waiting'] is None and [s['rank'] for s in v['stocks']] == list(range(1, 11)) and v['warning'] is None
    assert len(v['changes']) == 1


def test_new_buy_missing_from_the_download_is_not_sold(job, monkeypatch):
    job['run']('2027-01-18')                                   # bought, but only settled next month
    before, good = json.dumps(job['state']), sc.prices
    drop = lambda px: {t: f for t, f in px.items() if t != 'S03'}
    monkeypatch.setattr(sc, 'prices', lambda ts, start: drop(good(ts, start)))
    monkeypatch.setattr(sc, 'fetch', lambda today, held=(): (drop(good([*RANKED, *sc.BENCH], None)), {t: t for t in RANKED}))
    with pytest.raises(RuntimeError, match='S03'):
        job['run']('2027-02-15')
    assert json.dumps(job['state']) == before


def test_late_message_says_the_open_has_passed(job, monkeypatch):
    good, late = sc._send, []
    def boom(e):
        raise RuntimeError('no')
    monkeypatch.setattr(sc, '_send', boom)
    with pytest.raises(RuntimeError):
        job['run']('2027-01-18')
    monkeypatch.setattr(sc, '_send', late.append)
    job['run']('2027-01-27')
    assert 'This message is late' in late[0]['description'] and 'next SET open' not in late[0]['footer']['text']
