from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from app.core import dividend as dv

LIST = [f'S{i:02d}' for i in range(20)]
MON = datetime(2027, 1, 4, 1, 5, tzinfo=timezone.utc)     # 08:05 Bangkok
REAL_SEND, REAL_LIST = dv._send, dv.make_list
at = lambda d: datetime(2027, 1, d, 1, 5, tzinfo=timezone.utc)


def frame(days, price=10.0, divs=None, opens=None, splits=None):
    ix = pd.to_datetime(days)
    get = lambda m, d, z: (m or {}).get(str(d.date()), z)
    return pd.DataFrame({'Open': [get(opens, d, price) for d in ix], 'Close': price, 'Volume': 1e7,
                         'Dividends': [get(divs, d, 0.0) for d in ix], 'Stock Splits': [get(splits, d, 0.0) for d in ix]}, index=ix)


def prices(days, **special):
    return {**{t: frame(days) for t in [*LIST, 'NEW', *dv.BENCH]}, **special}


def started(days=('2027-01-04',), **special):
    s = dv.new_state()
    s['list'] = {'month': '2027-01', 'at': '2026-12-30', 'tickers': LIST}
    return dv.settle(dv.plan(s, [], {t: 10.0 for t in LIST}, date(2027, 1, 4)), prices(days, **special), date.fromisoformat(days[-1]))


def test_first_list_buys_twenty_equal_places_in_lots_of_100():
    s = started()
    assert len(s['pos']) == 20 and s['cash'] >= 0
    assert {p['sh'] for p in s['pos'].values()} == {4900}      # 50,000 baht / 10.04
    assert s['events'][0]['filled'] == '2027-01-04'
    assert s['curve'][0]['us'] == pytest.approx(1, abs=0.005)


def test_stock_is_reviewed_only_on_its_own_xd_date(monkeypatch):
    s = started()
    s['list']['tickers'] = ['NEW', *LIST[2:]]                  # S00 and S01 left the list
    monkeypatch.setattr(dv, 'fetch_yahoo_xd', lambda t: '2027-01-11')
    tv = {'S00': [['2027-01-11', 0.5]], 'S01': [['2027-01-11', 0.5]], 'S05': [['2027-01-08', 0.5]]}
    assert dv.review(s, tv, {}, date(2027, 1, 8)) == ([], [])   # off the list, but not XD yet
    assert s['pos']['S05']['seen'] == '2027-01-08'
    sells, unsure = dv.review(s, tv, {}, date(2027, 1, 11))
    assert [o['t'] for o in sells] == ['S00', 'S01'] and not unsure


def test_no_sell_until_both_sources_agree(monkeypatch):
    s = started()
    s['list']['tickers'] = LIST[1:]
    tv = {'S00': [['2027-01-11', 0.5]]}
    monkeypatch.setattr(dv, 'fetch_yahoo_xd', lambda t: '2027-01-12')
    sells, unsure = dv.review(s, tv, {}, date(2027, 1, 11))
    assert sells == [] and unsure == [{'t': 'S00', 'tv': '2027-01-11', 'yahoo': '2027-01-12'}]
    text = dv.build_warning(unsure)
    assert 'S00' in text['author']['name'] and 'TradingView says XD 11 January 2027\nYahoo says XD 12 January 2027' in text['description']
    monkeypatch.setattr(dv, 'fetch_yahoo_xd', lambda t: '2027-01-11')   # corrected a day later
    sells, _ = dv.review(s, tv, {}, date(2027, 1, 12))
    assert sells == [{'t': 'S00', 'xd': '2027-01-11', 'div': 0.5}]


def test_yahoo_being_down_never_sells(monkeypatch):
    s = started()
    s['list']['tickers'] = LIST[1:]
    def down(t):
        raise OSError('down')
    monkeypatch.setattr(dv, 'fetch_yahoo_xd', down)
    sells, unsure = dv.review(s, {'S00': [['2027-01-11', 0.5]]}, {}, date(2027, 1, 11))
    assert sells == [] and unsure[0]['yahoo'] is None


def swap(monkeypatch, amount=0.5):
    s = started()
    s['list']['tickers'] = [*LIST[1:], 'NEW']
    monkeypatch.setattr(dv, 'fetch_yahoo_xd', lambda t: '2027-01-11')
    sells, _ = dv.review(s, {'S00': [['2027-01-11', amount]]}, {}, date(2027, 1, 11))
    return dv.plan(s, sells, {t: 10.0 for t in [*LIST, 'NEW']}, date(2027, 1, 11))


@pytest.mark.parametrize('yahoo_has_it', [True, False])
def test_swap_gets_the_dividend_once_less_tax(monkeypatch, yahoo_has_it):
    s = swap(monkeypatch)
    days = ['2027-01-04', '2027-01-11']
    s00 = frame(days, divs={'2027-01-11': 0.5} if yahoo_has_it else None, opens={'2027-01-11': 9.5})
    out = dv.settle(s, prices(days, S00=s00), date(2027, 1, 11))
    assert 'S00' not in out['pos'] and out['pos']['NEW']['date'] == '2027-01-11'
    assert out['paid'] == [['S00', '2027-01-11', 0.5, 2205]]    # 4,900 x 0.5 x 90%
    assert out['events'][-1]['sell'][0]['profit'] == round(4900 * (9.5 * .996 - 10 * 1.004) + 2205)
    assert out['cash'] >= 0


def test_no_purchase_goes_above_one_twentieth(monkeypatch):
    s = swap(monkeypatch)
    worth = s['cash'] + sum(p['sh'] * p['px'] for p in s['pos'].values())
    assert all(o['thb'] <= worth * 1.01 / 20 for o in s['events'][-1]['buy'])


def test_late_dividend_is_credited_once_and_repeat_is_ignored():
    s = started()
    days = ['2027-01-04', '2027-01-05', '2027-01-06', '2027-01-07']
    s = dv.settle(s, prices(days[:2]), date(2027, 1, 5))                       # Yahoo does not have it yet
    late = frame(days, divs={'2027-01-05': 0.5, '2027-01-07': 0.5})            # then has it twice
    s = dv.settle(s, prices(days, S03=late), date(2027, 1, 7))
    assert s['pos']['S03']['got'] == pytest.approx(4900 * 0.5 * 0.9)
    assert dv.settle(s, prices(days, S03=late), date(2027, 1, 7)) == s         # settling twice changes nothing


def test_buying_on_the_xd_date_gives_no_dividend():
    s = started(S04=frame(['2027-01-04'], divs={'2027-01-04': 0.5}))
    assert s['paid'] == []


def test_zero_prices_are_ignored(monkeypatch):
    s = swap(monkeypatch)
    days, zero = ['2027-01-04', '2027-01-11'], {'2027-01-11': 0.0}
    out = dv.settle(s, prices(days, S00=frame(days, opens=zero), NEW=frame(days, opens=zero)), date(2027, 1, 11))
    assert out['events'][-1]['sell'][0]['profit'] > -1000 and out['pos']['NEW']['cost'] == pytest.approx(10.04)
    s = started(**{'1DIV': frame(['2027-01-04'], opens={'2027-01-04': 0.0})})
    assert s['curve'][0]['1DIV'] == 1


def test_same_xd_date_counts_once_even_if_amounts_differ(monkeypatch):
    days = ['2027-01-04', '2027-01-11']
    s00 = frame(days, divs={'2027-01-11': 0.05})
    out = dv.settle(swap(monkeypatch, amount=0.0525), prices(days, S00=s00), date(2027, 1, 11))
    assert len(out['paid']) == 1


def test_late_fund_dividend_is_counted_once():
    days = ['2027-01-04', '2027-01-05', '2027-01-06', '2027-01-07']
    s = dv.settle(started(), prices(days[:2]), date(2027, 1, 5))
    late = {'1DIV': frame(days, divs={'2027-01-05': 1.0, '2027-01-07': 1.0})}
    s = dv.settle(s, prices(days, **late), date(2027, 1, 7))
    assert s['curve'][-1]['1DIV'] == pytest.approx(1.09)


def test_held_stock_missing_from_the_download_stops_the_list(monkeypatch):
    names = [f'X{i:03d}' for i in range(120)]
    monkeypatch.setattr(dv, '_tv', lambda c, **q: [{'name': t, 'description': t, 'close': 10, 'average_volume_60d_calc': 1e7} for t in names])
    monkeypatch.setattr(dv, 'prices', lambda ts, start: {t: frame(['2026-12-30']) for t in ts if t != 'X005'})
    with pytest.raises(RuntimeError, match='X005'):
        REAL_LIST(date(2027, 1, 4), {'X005'})


def test_split_keeps_the_value():
    days = ['2027-01-04', '2027-01-05']
    s = dv.settle(started(), prices(days, S02=frame(days, price=5.0, splits={'2027-01-05': 2.0})), date(2027, 1, 5))
    assert s['pos']['S02']['sh'] == 9800 and s['curve'][-1]['us'] == pytest.approx(s['curve'][0]['us'])


def test_message_matches_the_approved_design(monkeypatch):
    first = dv.plan({**dv.new_state(), 'list': {'tickers': LIST}}, [], {t: 10.0 for t in LIST}, date(2027, 1, 4))
    assert '**First list. Start with ฿1,000,000 on paper.**' in dv.build_embed(first)['description']
    e = dv.build_embed(swap(monkeypatch))
    assert e['author']['name'].startswith('▲ 11 January 2027 · 1 sell · ')
    assert '**SELL 1 · XD today, no longer in the calm 20**\n🔴 **S00** all 4,900 shares' in e['description']
    assert '💰 Dividend ฿0.5 a share · ฿2,205 after tax' in e['description'] and '🟢 **NEW** ' in e['description']
    assert e['footer']['text'] == 'Paper only · SET opens 10:00 am today' and len(e['description']) < 4096


def test_list_rule(monkeypatch):
    monkeypatch.setattr(dv, 'HOLD', 2)
    monkeypatch.setattr(dv, 'HIGH_YIELD', 3)
    days = pd.bdate_range('2025-06-02', '2026-12-30')
    def stock(swing, div, volume=1e7):
        f = frame(days, divs={'2026-08-03': div})
        f['Close'] = [10 + swing * (i % 2) for i in range(len(f))]
        return f.assign(Volume=volume)
    px = {'TDEX': frame(days), 'CALM': stock(.1, 1), 'MID': stock(.2, 1), 'WILD': stock(.9, 1), 'NODIV': stock(0, .01),
          'QUIET': stock(0, 2, volume=100), 'YOUNG': stock(0, 2).tail(100)}
    assert dv.pick(px, days[-1]) == ['CALM', 'MID']


@pytest.fixture
def job(monkeypatch):
    box = {'state': None, 'sent': []}
    monkeypatch.setattr(dv, 'load', lambda: json.loads(json.dumps(box['state'])))
    monkeypatch.setattr(dv, 'save', lambda s: box.update(state=json.loads(json.dumps(s))))
    monkeypatch.setattr(dv, 'make_list', lambda today, held=(): ({'month': today.isoformat()[:7], 'at': '2026-12-30', 'tickers': LIST}, {}))
    monkeypatch.setattr(dv, 'prices', lambda ts, start: prices([d for d in ('2026-12-30', '2027-01-04', '2027-01-05', '2027-01-11') if d < box['today']]))
    monkeypatch.setattr(dv, 'fetch_xd', lambda ts: {})
    monkeypatch.setattr(dv, 'fetch_yahoo_xd', lambda t: None)
    monkeypatch.setattr(dv, '_send', box['sent'].append)
    def run(day):
        box['today'] = f'2027-01-{day:02d}'
        return dv.run_day(now=at(day))
    box['run'] = run
    return box


def test_job_is_quiet_before_the_start_and_at_weekends(job):
    assert 'skipped' in dv.run_day(now=datetime(2026, 12, 29, 1, 5, tzinfo=timezone.utc))
    assert 'skipped' in job['run'](9)
    assert job['state'] is None and job['sent'] == []


def test_job_sends_the_first_list_once_then_stays_quiet(job):
    job['run'](4)
    job['run'](4)
    job['run'](5)
    assert len(job['sent']) == 1 and len(job['state']['events']) == 1 and len(job['state']['pos']) == 20


def test_failed_send_is_retried_without_a_new_list(job, monkeypatch):
    good = dv._send
    def boom(e):
        raise RuntimeError('no')
    monkeypatch.setattr(dv, '_send', boom)
    with pytest.raises(RuntimeError):
        job['run'](4)
    monkeypatch.setattr(dv, '_send', good)
    job['run'](4)
    assert len(job['sent']) == 1 and len(job['state']['events']) == 1


def test_date_warning_is_sent_once(job, monkeypatch):
    job['run'](4)
    monkeypatch.setattr(dv, 'fetch_xd', lambda ts: {'S00': [['2027-01-11', 0.5]]})
    monkeypatch.setattr(dv, 'fetch_yahoo_xd', lambda t: '2027-01-13')
    job['state']['list']['tickers'] = LIST[1:]
    job['run'](11)
    job['run'](11)
    job['run'](12)
    assert len(job['sent']) == 2 and 'Check this date' in job['sent'][1]['author']['name']
    assert 'S00' in job['state']['pos']


def test_bad_download_stops_the_job_and_saves_nothing(job, monkeypatch):
    monkeypatch.setattr(dv, 'prices', lambda ts, start: {t: frame(['2026-12-30']) for t in [*LIST[:10], *dv.BENCH]})
    with pytest.raises(RuntimeError, match='no prices'):
        job['run'](4)
    assert job['state'] is None


def test_webhook_link_never_reaches_the_error(monkeypatch):
    import app.config
    import output.notifications as n
    import requests
    secret = 'https://discord.test/api/webhooks/1/SECRET'
    monkeypatch.setattr(app.config, 'DISCORD_WEBHOOK_DIVIDEND', secret)
    monkeypatch.setattr(n, '_persist_notification_event', lambda *a: None)
    def boom(*a, **k):
        raise requests.ConnectionError(f'failed for {secret}')
    monkeypatch.setattr(dv.requests, 'post', boom)
    with pytest.raises(RuntimeError) as e:
        REAL_SEND({})
    assert 'SECRET' not in str(e.value)


def test_page_data_before_and_after_the_start(job, monkeypatch):
    dv._cache.clear()
    assert dv.view(now=MON) == {'started': False, 'start': '2027-01-04', 'start_cash': 1_000_000.0}
    dv._cache.clear()
    job['run'](4)
    v = dv.view(now=MON)
    assert v['started'] and len(v['waiting']['buy']) == 20 and v['stocks'] == []
    dv._cache.clear()
    job['today'] = '2027-01-05'
    v = dv.view(now=at(5))
    assert v['waiting'] is None and len(v['stocks']) == 20 and v['warning'] is None
    dv._cache.clear()
