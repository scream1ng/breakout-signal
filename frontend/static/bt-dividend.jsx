/* bt-dividend.jsx — Thai "Dividend 20" paper list. Data: /api/dividend. Shares its chart with bt-us.jsx. */
const { UsChart: DvChart, UsPct: DvPct, usDate: dvDate } = window;
const DV_LINES = [['TDEX', 'TDEX fund', '#7d8b9b'], ['1DIV', '1DIV fund', '#d99a00'], ['us', 'Dividend 20', '#1848c8']];
const DV_GREEN = '#087a68', DV_RED = '#c81e33';
const dvBaht = (v) => '฿' + Math.round(v).toLocaleString('en-US');
const dvDay = (iso) => dvDate(iso, { day: 'numeric', month: 'short' });
const dvNext = (n) => n ? `${n[1] ? '' : 'about '}${dvDay(n[0])}` : '—';

function DvProfit({ v }) {
  return <span className="mono" style={{ color: v >= 0 ? DV_GREEN : DV_RED, fontWeight: 600 }}>{v >= 0 ? '+' : '−'}{dvBaht(Math.abs(v))}</span>;
}

function DvBought({ rows }) {
  return rows.map((o, i) => <span key={o.t}>{i > 0 && ', '}<b>{o.t}</b> <span style={{ color: 'var(--mut)', fontSize: 12 }}>{o.sh.toLocaleString('en-US')} shares{o.more ? ' more' : ''}</span></span>);
}

function DvOrders({ title, note, rows }) {
  return (
    <div className="mt-card" style={{ marginBottom: 14 }}>
      <div className="card-head"><span className="card-head-t">{title}</span><span className="card-head-c">{note}</span></div>
      <table className="mt">
        <thead><tr><th>Date</th><th>Sold</th><th className="r">Profit with dividends</th><th style={{ paddingLeft: 40 }}>Bought</th></tr></thead>
        <tbody>{rows.map(e =>
          <tr key={e.date}>
            <td>{dvDay(e.date)}</td>
            <td>{e.sell.length ? e.sell.map(o => <div key={o.t}><b>{o.t}</b> <span style={{ color: 'var(--mut)', fontSize: 12 }}>{o.sh.toLocaleString('en-US')} shares</span></div>) : '—'}</td>
            <td className="r">{e.sell.map(o => <div key={o.t}><DvProfit v={o.profit} /></div>)}</td>
            <td style={{ paddingLeft: 40, whiteSpace: 'normal', lineHeight: 1.7 }}><DvBought rows={e.buy} /></td>
          </tr>)}</tbody>
      </table>
    </div>
  );
}

function DividendView({ data }) {
  if (data === false) return <div className="page"><div className="loading">Failed to load Dividend 20.</div></div>;
  if (!data) return <div className="page"><div className="loading">Loading Dividend 20…</div></div>;
  const head = (
    <div className="page-head">
      <div><h1 className="page-t">Thai dividend 20</h1><p className="page-sub">Each stock is checked on its own XD date{data.as_of ? ` · prices to ${dvDay(data.as_of)}` : ''}</p></div>
      <span className="pf-stage open">Paper only</span>
    </div>
  );
  if (!data.started) return (
    <div className="page">{head}
      <div className="mt-card" style={{ padding: '44px 20px', textAlign: 'center', color: 'var(--mut)', fontSize: 13.5 }}>
        Starts {dvDate(data.start, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })} with {dvBaht(data.start_cash)} on paper.
      </div>
    </div>
  );

  const { total, names, curve, waiting, swaps, unsure } = data;
  const cards = [
    ['Paper account', dvBaht(data.value)], ['Dividend 20', <DvPct v={total.us} />], ['TDEX fund', <DvPct v={total.TDEX} />],
    ['1DIV fund', <DvPct v={total['1DIV']} />], ['Dividends received', dvBaht(data.dividends)],
  ];
  const soon = data.stocks.filter(s => s.next).sort((a, b) => a.next[0].localeCompare(b.next[0])).slice(0, 6);
  return (
    <div className="page">{head}
      {data.warning && <div className="mt-card" style={{ padding: '11px 16px', marginBottom: 14, fontSize: 12.5, color: '#92400e', background: '#fffbeb' }}>{data.warning}</div>}
      {unsure.length > 0 && <div className="mt-card" style={{ padding: '11px 16px', marginBottom: 14, fontSize: 12.5, color: '#92400e', background: '#fffbeb' }}>
        TradingView and Yahoo disagree on the XD date of {unsure.map(u => u.t).join(', ')}. No sell until they agree.</div>}
      <div className="sc-row" style={{ gridTemplateColumns: 'repeat(5,1fr)' }}>
        {cards.map(([l, v]) => <div key={l} className="sc"><div className="sc-v mono" style={{ color: 'var(--navy)' }}>{v}</div><div className="sc-l">{l}</div></div>)}
      </div>

      {waiting && <DvOrders title="Orders waiting" note="filled at the next SET open" rows={[waiting]} />}

      {soon.length > 0 && <div className="mt-card" style={{ marginBottom: 14 }}>
        <div className="card-head"><span className="card-head-t">Next XD dates</span><span className="card-head-c">“about” = guess from last year, until the company announces it · off the list on XD date = sell</span></div>
        <div style={{ display: 'flex', gap: 10, padding: '14px 16px' }}>
          {soon.map(s => <div key={s.t} style={{ flex: 1, minWidth: 0, border: '1px solid var(--bd-soft)', borderRadius: 10, padding: '10px 12px' }}>
            <div style={{ fontSize: 12, color: 'var(--mut)' }}>{dvNext(s.next)}</div>
            <div style={{ fontWeight: 700, fontSize: 15, margin: '2px 0' }}>{s.t}</div>
            <div style={{ fontSize: 12, fontWeight: 600, color: s.on ? DV_GREEN : DV_RED }}>{s.on ? 'on the list' : 'off the list now'}</div>
          </div>)}
        </div>
      </div>}

      {curve.length > 0 && <DvChart curve={curve} lines={DV_LINES} />}

      {swaps.length > 0 && <DvOrders title="Swaps" note="at the SET open on the XD date" rows={[...swaps].reverse()} />}

      {data.stocks.length > 0 && <div className="mt-card">
        <div className="card-head"><span className="card-head-t">The {data.stocks.length} stocks now</span><span className="card-head-c">{data.stocks.some(s => s.big) && <><b style={{ color: DV_RED, fontSize: 14 }}>!</b> = had an unusually big one-time dividend</>}</span></div>
        <table className="mt">
          <thead><tr><th>Stock</th><th className="r">Next XD</th><th className="r">Pays a year</th><th className="r">Shares</th><th className="r">Value</th><th className="r">Price gain</th><th className="r">Dividends received</th></tr></thead>
          <tbody>{data.stocks.map(s =>
            <tr key={s.t}>
              <td><b>{s.t}</b> <span style={{ color: 'var(--mut)', fontSize: 12 }}>{names[s.t]}</span>{s.big && <b style={{ color: DV_RED, fontSize: 16, lineHeight: 1, marginLeft: 8 }}>!</b>}</td>
              <td className="r" style={{ color: s.next && s.next[1] ? 'var(--ink)' : 'var(--mut)' }}>{dvNext(s.next)}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{s.y == null ? '—' : `${s.y.toFixed(1)}%`}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{s.sh.toLocaleString('en-US')}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{dvBaht(s.value)}</td>
              <td className="r"><DvPct v={s.g} /></td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{dvBaht(s.got)}</td>
            </tr>)}</tbody>
        </table>
      </div>}
    </div>
  );
}

/* FAQ panel shown instead of the breakout help when this page is open */
const DV_FAQ = [
  ['What is it?', [
    'A list of 20 calm Thai stocks that pay high dividends.',
    'It is a paper test with ฿1,000,000. No real money is used and no orders are placed for you.']],
  ['How does it pick stocks?', [
    'At each month end it takes the 100 most-traded Thai stocks, then the 50 with the highest dividends, then the 20 whose prices move the least.',
    'It does not look at profits or news.']],
  ['What is an XD date?', [
    'The first day a new buyer no longer gets the next dividend. Own the stock at the close of the day before, and the dividend is yours, even if you sell on the XD morning.',
    'The price usually opens lower that day, by about the size of the dividend.']],
  ['When does it buy and sell?', [
    'Only on a stock’s own XD date, at the SET open (10:00 am). Still on the list: keep it and collect the dividend. Off the list: sell it all and buy the calmest listed stock you do not own.',
    'You get a Discord message at about 8:05 am, only on a day with a swap.']],
  ['What does “100 shares more” mean?', [
    'After a swap, spare cash tops up stocks you already own. A purchase never takes one stock above 5% of the account.']],
  ['What if an XD date is wrong?', [
    'Before a sell, TradingView and Yahoo must show the same date. If they do not, you get a warning and nothing is sold until they agree.']],
  ['Does it make money?', [
    'In a test from 2017 to December 2026 it made about 5.7% a year after costs and dividend tax. The 1DIV fund made 5.4% and TDEX 2.3%.',
    'It fell 40% at its worst. Over the last 5 years, 1DIV did better.',
    'These are tests on past prices, and they miss companies that have left the market. Real results can be worse, and you can lose money.']],
  ['Should I use real money?', [
    'Not yet. Watch it here against 1DIV and TDEX for at least a year. If it cannot beat 1DIV, that fund is the easier choice.',
    'The paper account counts a dividend on the XD date. In real life the money usually arrives a few weeks later.']],
];

function DividendHelp() {
  return (
    <div className="hd-body">
      <div className="hd-sec">
        <h3>Thai dividend 20 · on XD dates</h3>
        <div className="hd-kv"><span>Message on Discord</span><span className="mono">about 8:05 am</span></div>
        <div className="hd-kv"><span>Buy and sell</span><span className="mono">SET open · 10:00 am</span></div>
        <div className="hd-kv"><span>Busy months</span><span className="mono">Feb–May · Aug–Oct</span></div>
      </div>
      {DV_FAQ.map(([q, a]) =>
        <div key={q} className="hd-sec">
          <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--navy)', marginBottom: 6 }}>{q}</div>
          {a.map(t => <p key={t} style={{ fontSize: 12.5, lineHeight: 1.6, color: 'var(--ink)', margin: '0 0 6px' }}>{t}</p>)}
        </div>)}
    </div>
  );
}

Object.assign(window, { DividendView, DividendHelp, DvOrders, dvBaht, dvDay });
