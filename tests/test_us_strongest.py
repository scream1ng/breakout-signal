from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from app.core import us_strongest as us

NAMES = {f'S{i:02d}': f'Company {i}' for i in range(60)}
RANKED = list(NAMES)
CLOSE = {t: 100.0 for t in RANKED}
REAL_SEND = us._send
MON = datetime(2027, 1, 4, 1, 0, tzinfo=timezone.utc)     # 08:00 Bangkok


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    monkeypatch.setattr(us, 'trend', lambda t, now: {'SPY': [True, True]})
    monkeypatch.setattr(us, 'fetch_sectors', lambda: {})


def frame(rows, splits=None, divs=None):
    """rows: {day: (open, close)}"""
    f = pd.DataFrame({pd.Timestamp(d): {'Open': o, 'Close': c, 'Adj Close': c} for d, (o, c) in rows.items()}).T
    f['Dividends'] = [(divs or {}).get(str(d.date()), 0.0) for d in f.index]
    f['Stock Splits'] = [(splits or {}).get(str(d.date()), 0.0) for d in f.index]
    return f


def prices(days, **special):
    px = {t: frame({d: (100, 100) for d in days}) for t in [*RANKED, *us.BENCH]}
    return {**px, **special}


def first_list():
    return us.plan(us.new_state(), RANKED, CLOSE, NAMES, date(2027, 1, 4), date(2027, 1, 3))


def test_first_monday_and_next_list():
    assert us.first_monday(2027, 1) == date(2027, 1, 4)
    assert us.first_monday(2027, 2) == date(2027, 2, 1)
    assert us.next_list_date(None, date(2026, 12, 28)) == date(2027, 1, 4)
    assert us.next_list_date(None, date(2027, 1, 4)) == date(2027, 1, 4)
    assert us.next_list_date(first_list(), date(2027, 1, 10)) == date(2027, 2, 1)


def test_us_open_in_bangkok_time():
    assert us.next_open_text(MON) == 'tonight 9:30 pm'
    assert us.next_open_text(datetime(2027, 6, 7, 1, 0, tzinfo=timezone.utc)) == 'tonight 8:30 pm'
    assert us.next_open_text(datetime(2027, 9, 6, 1, 0, tzinfo=timezone.utc)) == 'Tue 8:30 pm'    # Labor Day
    assert us.next_open_text(datetime(2027, 7, 5, 1, 0, tzinfo=timezone.utc)) == 'Tue 8:30 pm'    # 4 July observed


def test_first_list_buys_twenty_equal_whole_share_slots():
    m = first_list()['months'][0]
    assert [b['t'] for b in m['buy']] == RANKED[:20]
    assert not m['sell'] and not m['keep']
    assert all(b['sh'] == int(b['sh']) and b['sh'] in (9, 10) for b in m['buy'])
    assert sum(b['usd'] for b in m['buy']) <= us.START_CASH


def test_fill_at_open_with_cost_and_never_negative_cash():
    days = ['2027-01-04', '2027-01-05']
    px = prices(days, S00=frame({days[0]: (150, 150), days[1]: (150, 300)}))   # opens 50% higher than planned
    s = us.settle(first_list(), px, date(2027, 1, 5))
    assert s['cash'] >= 0
    assert s['pos']['S00']['cost'] == pytest.approx(150 * (1 + us.COST))
    assert s['months'][0]['filled'] == '2027-01-04' and s['last'] == '2027-01-05'
    worth = s['cash'] + sum(p['sh'] * p['px'] for p in s['pos'].values())
    assert s['curve'][-1]['us'] == pytest.approx(worth / us.START_CASH)
    assert us.settle(s, px, date(2027, 1, 5)) == s      # settling twice changes nothing


def test_settle_in_two_steps_equals_one_step_with_split_and_dividend():
    days = ['2027-01-04', '2027-01-05', '2027-01-06']
    # Yahoo shows old prices already divided by the 2-for-1 split on the 6th
    after = frame({d: (50, 50) for d in days}, splits={'2027-01-06': 2.0}, divs={'2027-01-05': 1.0})
    before = frame({d: (100, 100) for d in days[:2]}, divs={'2027-01-05': 2.0})
    one = us.settle(first_list(), prices(days, S00=after), date(2027, 1, 6))
    two = us.settle(us.settle(first_list(), prices(days[:2], S00=before), date(2027, 1, 5)),
                    prices(days, S00=after), date(2027, 1, 6))
    assert one['pos']['S00']['sh'] == two['pos']['S00']['sh'] == 2 * first_list()['months'][0]['buy'][0]['sh']
    assert one['curve'][-1]['us'] == pytest.approx(two['curve'][-1]['us'])


def second_list(ranked):
    s = us.settle(first_list(), prices(['2027-01-04', '2027-01-29']), date(2027, 1, 29))
    return us.plan(s, ranked, CLOSE, NAMES, date(2027, 2, 1), date(2027, 1, 31))


def test_second_month_sells_past_40_keeps_to_40():
    ranked = RANKED[1:40] + ['S40', 'S00'] + RANKED[41:]         # S00 is now rank 41, S19 rank 19
    m = second_list(ranked)['months'][-1]
    assert [o['t'] for o in m['sell']] == ['S00'] and m['sell'][0]['rank'] == 41
    assert len(m['keep']) == 19 and [b['t'] for b in m['buy']] == ['S20']
    assert second_list(RANKED[1:40] + ['S00'] + RANKED[40:])['months'][-1]['sell'] == []   # rank 40 stays


def test_share_too_expensive_is_skipped():
    s = us.plan(us.new_state(), RANKED, {**CLOSE, 'S03': 5000.0}, NAMES, date(2027, 1, 4), date(2027, 1, 3))
    m = s['months'][0]
    assert m['skip'] == ['S03'] and len(m['buy']) == 19


def test_message_matches_the_approved_short_design():
    first = us.build_embed(first_list(), MON)
    assert first['author']['name'] == '▲ January 2027 · 0 sell · 20 buy'
    assert '🟢 **S00** 9 shares · about $' in first['description']
    assert first['footer']['text'] == 'Paper only · US opens tonight 9:30 pm'
    later = us.build_embed(second_list(RANKED[1:40] + ['S40', 'S00'] + RANKED[41:]), MON)['description']
    assert '**SELL 1 · fell out of the top 40**\n🔴 **S00** all 9 shares' in later
    assert '**KEEP 19**' in later and '**Last month**' in later and 'SPMO' in later
    assert len(later) < 4096


@pytest.fixture
def job(monkeypatch):
    box = {'state': None, 'sent': 0}
    monkeypatch.setattr(us, 'load', lambda: box['state'])
    monkeypatch.setattr(us, 'save', lambda s: box.update(state=json.loads(json.dumps(s))))
    monkeypatch.setattr(us, 'fetch_members', lambda: NAMES)
    monkeypatch.setattr(us, 'rank', lambda m, now: (RANKED, CLOSE))
    monkeypatch.setattr(us, '_send', lambda e: box.update(sent=box['sent'] + 1))
    return box


def test_job_makes_and_sends_one_list_a_month(job):
    assert us.run_month(now=MON)['new_list'] is True
    assert us.run_month(now=MON)['new_list'] is False
    assert job['sent'] == 1 and len(job['state']['months']) == 1


@pytest.mark.parametrize('day', [datetime(2027, 1, 2, 1, tzinfo=timezone.utc), datetime(2026, 12, 28, 1, tzinfo=timezone.utc)])
def test_job_does_nothing_outside_its_week(job, day):
    assert 'skipped' in us.run_month(now=day)
    assert job['state'] is None and job['sent'] == 0


def test_failed_send_is_retried_without_a_new_list(job, monkeypatch):
    good = us._send
    def boom(e):
        raise RuntimeError('no')
    monkeypatch.setattr(us, '_send', boom)
    with pytest.raises(RuntimeError):
        us.run_month(now=MON)
    monkeypatch.setattr(us, '_send', good)
    assert us.run_month(now=MON)['new_list'] is False
    assert job['sent'] == 1 and len(job['state']['months']) == 1


def test_missing_price_for_held_stock_stops_the_job(job, monkeypatch):
    us.run_month(now=MON)
    job['state']['pos'] = {'S05': {'sh': 9, 'cost': 100, 'px': 100, 'date': '2027-01-04'}}
    monkeypatch.setattr(us, '_refresh', lambda s, now: s)
    monkeypatch.setattr(us, 'rank', lambda m, now: (RANKED, {t: 100.0 for t in RANKED if t != 'S05'}))
    with pytest.raises(RuntimeError, match='S05'):
        us.run_month(now=datetime(2027, 2, 1, 1, 0, tzinfo=timezone.utc))


def test_webhook_link_never_reaches_the_error(monkeypatch):
    import app.config
    import output.notifications as n
    secret = 'https://discord.test/api/webhooks/1/SECRET'
    seen = []
    monkeypatch.setattr(app.config, 'DISCORD_WEBHOOK_STRONGEST', secret)
    monkeypatch.setattr(n, '_persist_notification_event', lambda *a: seen.append(a))
    def fail(*a, **k):
        raise us.requests.ConnectionError(f'cannot reach {secret}')
    monkeypatch.setattr(us.requests, 'post', fail)
    with pytest.raises(RuntimeError) as e:
        us._send({})
    assert 'SECRET' not in str(e.value) and 'SECRET' not in str(seen)


def test_test_message_is_marked_and_saves_nothing(job, monkeypatch):
    seen = []
    monkeypatch.setattr(us, '_send', seen.append)
    monkeypatch.setattr(us, '_webhook', lambda: 'x')
    us.send_test(now=MON)
    assert seen[0]['author']['name'].startswith('TEST · ') and 'Test only' in seen[0]['footer']['text']
    assert job['state'] is None


def test_test_endpoint_says_when_webhook_is_missing(job, monkeypatch):
    from fastapi.testclient import TestClient
    import app.api.system as system
    import app.config
    import main_app
    monkeypatch.setattr(system, 'OPS_API_TOKEN', '')
    monkeypatch.setattr(app.config, 'DISCORD_WEBHOOK_STRONGEST', '')
    monkeypatch.setattr(us, '_send', REAL_SEND)
    r = TestClient(main_app.app).post('/api/notify/test/strongest')     # no lifespan: scheduler stays off
    assert r.status_code == 502 and 'DISCORD_WEBHOOK_STRONGEST is not set' in r.json()['detail']


REAL_TREND = us.trend


def test_trend_compares_the_last_close_with_both_averages(monkeypatch):
    idx = pd.bdate_range(end='2026-12-31', periods=230)
    series = {'SPY': [100.0] * 229 + [110.0], 'DN': [100.0] * 229 + [90.0],
              'MIX': [50.0] * 150 + [100.0] * 79 + [95.0], 'NEW': [1.0] * 230}
    px = {t: pd.DataFrame({'Close': v}, index=idx) for t, v in series.items()}
    px['NEW'] = px['NEW'].tail(120)                         # too young for SMA200: no mark
    monkeypatch.setattr(us, '_download', lambda t, start, adjust: px)
    tr = REAL_TREND(['DN', 'MIX', 'NEW'], MON)
    assert tr == {'SPY': [True, True], 'DN': [False, False], 'MIX': [False, True]}
    assert us._weak(tr) == ['DN'] and us._market(tr)['mood'] == 'strong'
    assert us._market({'SPY': [False, True]})['text'] == 'S&P 500 is above its SMA200 but below its SMA50'
    assert us._market({'SPY': [False, False]})['icon'] == '📉' and us._market({}) is None


def test_message_groups_marked_stocks_last_and_shows_what_changed(monkeypatch):
    s = second_list(RANKED[1:40] + ['S40', 'S00'] + RANKED[41:])
    monkeypatch.setattr(us, 'trend', lambda t, now: {'SPY': [False, False], 'S01': [False, False], 'S20': [False, False]})
    monkeypatch.setattr(us, 'fetch_sectors', lambda: {**{t: 'Technology' for t in RANKED}, 'S20': 'Energy'})
    us._add_info(s, MON)
    text = us.build_embed(s, MON)['description']
    assert text.startswith('📉 **Market is weak**\nS&P 500 is below its SMA50 and SMA200')
    assert '**KEEP 19**\nS02 · ' in text and '· S19 · S01\u00a0❗\n❗ price is below' in text
    assert [l for l in text.split('\n') if l.startswith('🟢 **S20**')][0].endswith('❗')
    assert '**What changed**\nEnergy 0 → 1 · Technology 20 → 19' in text and len(text) < 4096


def test_list_is_the_same_and_still_sent_when_trend_fails(job, monkeypatch):
    us.run_month(now=MON)
    with_trend = job['state']['months'][0]
    job.update(state=None, sent=0)
    def boom(*a):
        raise OSError('down')
    monkeypatch.setattr(us, 'trend', boom)
    monkeypatch.setattr(us, 'fetch_sectors', boom)
    assert us.run_month(now=MON)['new_list'] is True and job['sent'] == 1
    assert job['state']['months'][0]['buy'] == with_trend['buy'] and 'weak' not in job['state']['months'][0]
