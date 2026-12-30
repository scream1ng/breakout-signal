from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.core import markets as k
from app.core import news

DAYS = pd.date_range('2024-10-01', '2027-06-30')


def frame(values) -> pd.DataFrame:
    f = pd.DataFrame({'Open': values, 'Close': values}, index=DAYS, dtype=float)
    return f.assign(High=f.Close, Low=f.Close, Volume=1.0, Dividends=0.0, **{'Stock Splits': 0.0})


@pytest.fixture
def box(monkeypatch):
    b = {'db': {}, 'sent': [], 'px': {c['ticker']: frame(100) for c in news.ASSETS.values()}, 'hook': 'https://discord.test/secret'}
    b['px']['BTC-USD'].loc['2026-01-01':'2027-01-10', ['Open', 'Close']] = 80      # below its average, then a jump on 11 January
    b['px']['BTC-USD'].loc['2027-01-11':, ['Open', 'Close']] = 120
    b['px']['GC=F'].loc['2026-06-01':, ['Open', 'Close']] = 90                     # lower than a year ago
    monkeypatch.setattr(news, '_load', lambda key: json.loads(json.dumps(b['db'].get(key))))
    monkeypatch.setattr(news, '_save', lambda key, v: b['db'].update({key: json.loads(json.dumps(v))}))
    monkeypatch.setattr(k, 'webhook', lambda m: b['hook'])
    monkeypatch.setattr(k, '_send', lambda m, e: b['sent'].extend((m, x) for x in e))
    b['until'] = None
    monkeypatch.setattr(k, 'prices', lambda t, start: {x: b['px'][x][:b['until']] for x in t if x in b['px']})
    b['go'] = lambda d, hour=1: news.run(datetime.fromisoformat(f'{d}T{hour:02d}:05').replace(tzinfo=timezone.utc))
    return b


def calls(b):
    return [(c['market'], c['call'], c['day']) for c in b['db']['signal_log']['calls']]


# ── Rules ─────────────────────────────────────────────────────────────────────
def test_band_keeps_the_last_call_between_the_two_lines():
    p = pd.Series(100.0, pd.date_range('2025-01-01', periods=260))
    p.iloc[210], p.iloc[220:225], p.iloc[230] = 110, 101, 90
    s = news.switches('band', p, p.index[-1]).reindex(p.index).ffill()
    assert s.iloc[210] and s.iloc[222] and not s.iloc[230] and not s.iloc[259]


def test_year_rule_only_uses_months_that_are_over():
    p = pd.Series(range(1, 501), pd.date_range('2025-01-01', periods=500), dtype=float)
    s = news.switches('year', p, pd.Timestamp('2026-04-15'))
    assert s.index[-1] == pd.Timestamp('2026-03-31') and s.all()


# ── The daily job ─────────────────────────────────────────────────────────────
def test_first_day_sends_the_summary_and_records_no_call(box):
    box['go']('2027-01-08')
    e = box['sent'][0][1]
    assert box['sent'][0][0] == 'news' and calls(box) == []
    assert 'title' not in e and '⚪ **USA: no orders**' in e['description'] and 'Hold' not in e['description'] and '⚪ **Gold: no orders**' in e['description'] and '⚪ **Bitcoin: no orders**' in e['description']
    box['go']('2027-01-08', 2)
    assert len(box['sent']) == 1


def test_a_changed_call_is_sent_recorded_once_and_followed_a_day_later(box):
    box['go']('2027-01-11')
    assert calls(box) == []                                  # today's price is not final yet
    box['go']('2027-01-12')
    box['go']('2027-01-12', 2)
    assert calls(box) == [('btc', 'BUY', '2027-01-11')] and [e.get('title') for _, e in box['sent']][1:] == ['🟢 Bitcoin: buy today']
    x = news.view()['markets']['btc']
    assert x['call'] == 'Buy' and x['follow'] == 0 and x['hold'] == 50      # the jump itself is never counted as profit
    box['go']('2027-01-13')
    box['go']('2027-01-20')
    assert news.view()['markets']['btc']['call'] == 'Hold' and news.view()['markets']['btc']['follow'] == pytest.approx(-.3)


def test_a_change_on_a_saturday_comes_before_the_summary(box):
    box['px']['BTC-USD'].loc['2027-01-11':'2027-01-14', ['Open', 'Close']] = 80
    box['go']('2027-01-14')
    box['go']('2027-01-16')
    new, week = [e for _, e in box['sent']][1:]
    assert (new['title'], new['color']) == ('🟢 Bitcoin: buy today', 0x23a55a) and 'title' not in week and '🟢 **Bitcoin: buy**' in week['description']
    assert 'Open the page' in week['description'] and 'Open the page' not in new['description'] and 'Buy above $100 at month end' in week['description']


def test_next_check_is_the_next_morning_slot():
    at = lambda late, text: news.next_check(late, datetime.fromisoformat(text).replace(tzinfo=timezone.utc))[:16]
    assert at(False, '2027-01-08T00:00') == '2027-01-08T01:05' and at(False, '2027-01-08T01:30') == '2027-01-09T01:05' and at(True, '2027-01-08T01:30') == '2027-01-08T02:35'


def test_days_missed_while_the_site_was_down_are_filled_in(box):
    box['go']('2027-01-08')
    box['go']('2027-01-20')
    assert [r[0] for r in box['db']['signal_log']['checks']['btc']][-3:] == ['2027-01-17', '2027-01-18', '2027-01-19']
    assert news.view()['markets']['btc']['follow'] == pytest.approx(-.3)


def test_summary_comes_every_saturday_once(box):
    for d in range(8, 24):
        box['go'](f'2027-01-{d:02d}')
    assert sum('**Gold: ' in e['description'] for _, e in box['sent']) == 4       # the first day, then 9, 16 and 23 January


def test_late_prices_of_one_market_do_not_stop_the_others(box):
    del box['px']['STW.AX']
    with pytest.raises(RuntimeError, match='Australia'):
        box['go']('2027-01-12')
    assert box['sent'] == []                                                # wait for the second try
    with pytest.raises(RuntimeError, match='Australia'):
        box['go']('2027-01-12', 2)
    assert 'late for Australia' in box['sent'][0][1]['description'] and 'Bitcoin' in box['sent'][0][1]['description']
    assert not news.view()['markets']['au']['started']


def test_a_failed_message_is_sent_at_the_next_try(box, monkeypatch):
    box['go']('2027-01-11')
    monkeypatch.setattr(k, '_send', lambda m, e: (_ for _ in ()).throw(RuntimeError('not sent')))
    with pytest.raises(RuntimeError):
        box['go']('2027-01-12')
    monkeypatch.setattr(k, '_send', lambda m, e: box['sent'].extend((m, x) for x in e))
    box['go']('2027-01-12', 2)
    assert box['sent'][-1][1]['title'] == '🟢 Bitcoin: buy today' and len(calls(box)) == 1


# ── The record ────────────────────────────────────────────────────────────────
def order(o, t, px, day, start):
    return {'message': {'date': day, 'up': True, 'list': [{'o': o, 't': t, 'n': 100, 'px': px, 'why': 'high' if o == 'BUY' else 'trail', 'rank': None, 'from': start}]},
            'names': {t: 'Company'}, 'limit': None}


def test_orders_are_recorded_once_and_measured_against_the_fund(box):
    box['px']['AAA.BK'], box['px']['TDEX.BK'] = frame(10), frame(5)
    box['px']['AAA.BK'].loc['2027-01-20':, 'Close'] = 11
    news.record_orders('th', order('BUY', 'AAA.BK', 10, '2027-01-08', '2027-01-11'))
    news.record_orders('th', order('BUY', 'AAA.BK', 10, '2027-01-11', '2027-01-11'))      # still waiting the next day
    box['until'] = '2027-01-22'
    box['go']('2027-01-23')
    c = box['db']['signal_log']['calls'][0]
    assert calls(box)[0] == ('th', 'BUY', '2027-01-08') and sum(x[0] == 'th' for x in calls(box)) == 1
    assert c['after'] == {'1w': 0.0} and c['why']['reason'] == 'new 2-year high'
    box['until'] = None
    box['go']('2027-02-20')
    got = news.record('th')
    assert got['calls'][0]['after']['1m'] == 10.0 and got['calls'][0]['fund']['1m'] == 0.0 and got['calls'][0]['ticker'] == 'AAA'
    assert got['score'][0]['1m'] == {'finished': 1, 'average': 10.0, 'right_percent': 100, 'average_against_fund': 10.0}


def test_a_database_error_never_wipes_the_record(monkeypatch):
    monkeypatch.setattr('app.storage.db.SessionLocal', lambda: (_ for _ in ()).throw(RuntimeError('db down')))
    saved = []
    monkeypatch.setattr(news, '_save', lambda *a: saved.append(a))
    with pytest.raises(RuntimeError):
        news.record_orders('th', order('BUY', 'AAA.BK', 10, '2027-01-08', '2027-01-11'))
    assert saved == []


# ── API and AI access ─────────────────────────────────────────────────────────
def test_pages_and_ai_tools_read_the_record(box, monkeypatch):
    import main_app
    import mcp_server
    box['go']('2027-01-11')
    box['go']('2027-01-12')
    with TestClient(main_app.app) as client:
        monkeypatch.setattr(mcp_server, '_get', lambda path: client.get('/api/' + path).json())
        assert client.get('/api/news').json()['markets']['btc']['call'] == 'Buy' or date.today() > date(2027, 1, 18)
        got = mcp_server.get_signal_log('BTC', limit=1)
        assert got['total'] == 1 and got['calls'][0]['call'] == 'BUY' and len(got['checks']['btc']) == 1
        assert mcp_server.get_signal_log('nothing')['total'] == 0
        assert 'secret' not in json.dumps(mcp_server.get_market_news())
        assert 'Tried and rejected' in mcp_server.get_ai_log()['text']


def test_gold_shows_the_price_the_next_month_end_is_compared_with():
    days = pd.bdate_range('2025-01-01', '2027-01-08')
    close = pd.Series(range(1000, 1000 + len(days)), days, dtype=float)
    frame = pd.DataFrame({'Open': close, 'Close': close, 'Volume': 1.0, 'Dividends': 0.0})
    x, _ = news.update('gold', None, frame, date(2027, 1, 11))
    assert x['month_end'] == pytest.approx(close.asof(pd.Timestamp('2026-01-31'))) and x['year_ago'] == pytest.approx(close['2026-01-08'])
    assert f"${x['month_end']:,.0f}" in news.level('gold', x)


def test_ai_can_send_a_test_message(monkeypatch):
    """The tool calls the site's own test address, and says why when nothing was sent."""
    import io
    import urllib.error
    import mcp_server
    asked = []

    def site(req, timeout):
        asked.append((req.method, req.full_url))
        if req.full_url.endswith('/news'):
            raise urllib.error.HTTPError(req.full_url, 502, '', {}, io.BytesIO(b'{"detail": "DISCORD_WEBHOOK_NEWS is not set"}'))
        return io.BytesIO(b'{}')
    monkeypatch.setattr(mcp_server.urllib.request, 'urlopen', site)
    assert mcp_server.send_test_notification(' TH ') == {'sent': True, 'channel': 'th'}
    assert asked == [('POST', f'{mcp_server.BASE}/api/notify/test/th')]
    assert mcp_server.send_test_notification('news')['error'] == 'DISCORD_WEBHOOK_NEWS is not set'
    assert not mcp_server.send_test_notification('../jobs/run/news')['sent'] and len(asked) == 2


def test_the_weekly_summary_only_names_stocks_that_were_bought(monkeypatch):
    s = k.new_state('us')
    s.update(start='2027-01-01', last='2027-01-01', top=['AAA', 'BBB', 'CCC'])
    monkeypatch.setattr(k, 'load', lambda m: s)
    assert 'AAA' not in news.strongest('us') and 'Next monthly check' in news.strongest('us')
    s['pos'] = {'BBB': {}}
    assert 'Strongest stocks held: BBB\n' in news.strongest('us')
