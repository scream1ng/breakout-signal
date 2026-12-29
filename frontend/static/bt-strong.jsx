/* bt-strong.jsx — Thai "Strong 10" paper list. Data: /api/strong-calm. Shares its chart with bt-us.jsx, its order table with bt-dividend.jsx. */
const { UsChart: SgChart, UsPct: SgPct, usDate: sgDate, DvOrders: SgOrders, dvBaht: sgBaht, dvDay: sgDay } = window;
const SG_LINES = [['TDEX', 'TDEX fund', '#7d8b9b'], ['us', 'Strong 10', '#1848c8']];

function StrongView({ data }) {
  if (data === false) return <div className="page"><div className="loading">Failed to load Strong 10.</div></div>;
  if (!data) return <div className="page"><div className="loading">Loading Strong 10…</div></div>;
  const head = (
    <div className="page-head">
      <div><h1 className="page-t">Thai strong 10</h1><p className="page-sub">Next list: about {sgDay(data.next)}{data.as_of ? ` · prices to ${sgDay(data.as_of)}` : ''}</p></div>
      <span className="pf-stage open">Paper only</span>
    </div>
  );
  if (!data.started) return (
    <div className="page">{head}
      <div className="mt-card" style={{ padding: '44px 20px', textAlign: 'center', color: 'var(--mut)', fontSize: 13.5 }}>
        The first list has not been made yet. It comes after the 10th trading day of the month and starts with {sgBaht(data.start_cash)} on paper.
      </div>
    </div>
  );

  const { total, names, curve, waiting, changes, stocks } = data;
  const cards = [
    ['Paper account', sgBaht(data.value)], ['Strong 10', <SgPct v={total.us} />],
    ['TDEX fund', <SgPct v={total.TDEX} />], ['Dividends received', sgBaht(data.dividends)],
  ];
  return (
    <div className="page">{head}
      {data.warning && <div className="mt-card" style={{ padding: '11px 16px', marginBottom: 14, fontSize: 12.5, color: '#92400e', background: '#fffbeb' }}>{data.warning}</div>}
      <div className="sc-row" style={{ gridTemplateColumns: 'repeat(4,1fr)' }}>
        {cards.map(([l, v]) => <div key={l} className="sc"><div className="sc-v mono" style={{ color: 'var(--navy)' }}>{v}</div><div className="sc-l">{l}</div></div>)}
      </div>

      {waiting && (waiting.sell.length > 0 || waiting.buy.length > 0) && <SgOrders title="Orders waiting" note="filled at the next SET open" rows={[waiting]} />}

      {curve.length > 0 && <SgChart curve={curve} lines={SG_LINES} />}

      {stocks.length > 0 && <div className="mt-card" style={{ marginBottom: 14 }}>
        <div className="card-head"><span className="card-head-t">The {stocks.length} stocks now</span><span className="card-head-c">places from the {sgDay(data.checked)} close · sold when past {data.keep_rank}</span></div>
        <table className="mt">
          <thead><tr><th>Place</th><th>Stock</th><th className="r">Bought</th><th className="r">Shares</th><th className="r">Value</th><th className="r">Price gain</th><th className="r">Dividends received</th></tr></thead>
          <tbody>{stocks.map(s =>
            <tr key={s.t}>
              <td className="mono" style={{ color: 'var(--ink)' }}>{s.rank ?? '—'}</td>
              <td><b>{s.t}</b> <span style={{ color: 'var(--mut)', fontSize: 12 }}>{names[s.t]}</span></td>
              <td className="r" style={{ color: 'var(--ink)' }}>{sgDate(s.date, { day: 'numeric', month: 'short', year: 'numeric' })}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{s.sh.toLocaleString('en-US')}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{sgBaht(s.value)}</td>
              <td className="r"><SgPct v={s.g} /></td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{sgBaht(s.got)}</td>
            </tr>)}</tbody>
        </table>
      </div>}

      {changes.length > 0 && <SgOrders title="Trades" note="at the SET open" rows={[...changes].reverse()} />}
    </div>
  );
}

/* FAQ panel shown instead of the breakout help when this page is open */
const SG_FAQ = [
  ['What is it?', [
    'A list of 10 Thai stocks that rose a lot over the past year without big daily swings.',
    'It is a paper test with ฿1,000,000. No real money is used and no orders are placed for you.']],
  ['How does it pick stocks?', [
    'Once a month it gives every easy-to-trade Thai stock two places: one for its 12-month gain, leaving out the latest month, and one for how calm its daily price moves are. It adds the two and takes the best.',
    'Easy to trade means about ฿10 million changes hands on a normal day. Funds and property trusts are left out.',
    'It only looks at price and dividends. It does not look at profits or news.']],
  ['What do Buy, Sell and Keep mean?', [
    'Buy: the best-placed stocks you do not own yet, until you hold 10.',
    'Sell: a stock you own has dropped past place 30. Sell all of it.',
    'Keep: still in the top 30. Do nothing.']],
  ['Why sell at 30 and not at 10?', [
    'Places move a little every month. Selling as soon as a stock leaves the top 10 meant almost three times as many trades, and in tests it made less.']],
  ['Why once a month?', [
    'In tests, checking every day or every week made less money, because it traded more.',
    'The exact day of the month made little difference.']],
  ['How much of each?', [
    'The first list splits the money into 10 equal parts, about ฿100,000 each. After that, the money from the stocks sold is split between the new ones, never more than 10% of the account for one stock.',
    'It buys in lots of 100 shares. Stocks you keep are not resized.']],
  ['When do I buy and sell?', [
    'At the SET open (10:00 am) on the day of the message. If the market is closed that day, the next trading day.',
    'In tests, waiting for a dip or a new high did not help.',
    'There is no stop loss, so a stock can fall a long way before the next list.']],
  ['Does it make money?', [
    'In a test of the 10 years to December 2026 it made about 5.8% a year after costs and dividend tax, 75% in total. The TDEX fund made 3.0% a year, 35% in total.',
    'It fell 34% at its worst, and TDEX fell 39%. It did worse than TDEX in 5 of the 10 years.',
    'These are tests on past prices, and they miss companies that have left the market. Real results can be worse, and you can lose money.']],
  ['What is the biggest risk?', [
    'It can fill up with one type of company. In December 2026 most of the list was banks, so bad news for banks would hit almost everything at once.']],
  ['Should I use real money?', [
    'Not yet. Watch it here against TDEX for at least a year. If it cannot beat TDEX, that fund is the easier choice.']],
];

function StrongHelp() {
  return (
    <div className="hd-body">
      <div className="hd-sec">
        <h3>Thai strong 10 · once a month</h3>
        <div className="hd-kv"><span>Prices used</span><span className="mono">close of the 10th trading day</span></div>
        <div className="hd-kv"><span>Message on Discord</span><span className="mono">next morning · about 8:20 am</span></div>
        <div className="hd-kv"><span>Buy and sell</span><span className="mono">SET open · 10:00 am</span></div>
      </div>
      {SG_FAQ.map(([q, a]) =>
        <div key={q} className="hd-sec">
          <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--navy)', marginBottom: 6 }}>{q}</div>
          {a.map(t => <p key={t} style={{ fontSize: 12.5, lineHeight: 1.6, color: 'var(--ink)', margin: '0 0 6px' }}>{t}</p>)}
        </div>)}
    </div>
  );
}

Object.assign(window, { StrongView, StrongHelp });
