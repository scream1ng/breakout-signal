/* bt-us.jsx — US "Strongest 20" paper list. Data: /api/us-strongest (+ /ranks, loaded after). */
const US_LINES = [['SPY', 'S&P 500', '#7d8b9b'], ['SPMO', 'SPMO fund', '#d99a00'], ['us', 'Strongest 20', '#1848c8']];
const US_GREEN = '#087a68', US_RED = '#c81e33';
const usMoney = (v) => '$' + Math.round(v).toLocaleString('en-US');
const usDate = (iso, opt) => new Date(iso + 'T00:00').toLocaleDateString('en-GB', opt);
const usMonth = (iso) => usDate(iso, { month: 'long', year: 'numeric' });
const usShares = (n) => `${n.toLocaleString('en-US')} share${n === 1 ? '' : 's'}`;

function UsPct({ v }) {
  return <span className="mono" style={{ color: v >= 0 ? US_GREEN : US_RED, fontWeight: 600 }}>{v >= 0 ? '+' : '−'}{Math.abs(v).toFixed(1)}%</span>;
}

function UsChart({ curve, lines = US_LINES }) {
  const w = 880, h = 240, L = 44;
  const pts = [Object.fromEntries(lines.map(([k]) => [k, 1])), ...curve];
  const vals = pts.flatMap(p => lines.map(([k]) => (p[k] - 1) * 100));
  const lo = Math.min(...vals), hi = Math.max(...vals), span = Math.max(hi - lo, 4);
  const step = [1, 2, 5, 10, 25, 50, 100, 200, 500].find(s => span / s <= 6) || 1000;
  const top = hi + span * 0.08, bot = lo - span * 0.08;
  const X = (i) => L + (w - L - 10) * i / (pts.length - 1);
  const Y = (v) => 8 + (h - 34) * (top - v) / (top - bot);
  const grid = [];
  for (let v = Math.ceil(bot / step) * step; v <= top; v += step) grid.push(v);
  const every = Math.ceil(new Set(curve.map(p => p.d.slice(0, 7))).size / 8);
  const months = curve.map((p, i) => [p.d, i + 1]).filter(([d, i]) => i === 1 || d.slice(0, 7) !== curve[i - 2].d.slice(0, 7)).filter((_, i) => i % every === 0);
  return (
    <div className="mt-card" style={{ padding: 16, marginBottom: 14 }}>
      <div style={{ display: 'flex', gap: 16, fontSize: 12, color: 'var(--mut)', marginBottom: 6 }}>
        {[...lines].reverse().map(([k, name, c]) => <span key={k}><i style={{ display: 'inline-block', width: 16, height: 3, borderRadius: 2, background: c, marginRight: 6, verticalAlign: 'middle' }}></i>{name}</span>)}
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label="Result since the start" style={{ fontSize: 11, fill: '#6a7a8c' }}>
        {grid.map(v => <g key={v}><line x1={L} x2={w - 10} y1={Y(v)} y2={Y(v)} stroke="#e6eaf0" /><text x="0" y={Y(v) + 4}>{v}%</text></g>)}
        {months.map(([d, i]) => <text key={d} x={X(i)} y={h - 4} textAnchor="middle">{usDate(d, { month: 'short' })}</text>)}
        {lines.map(([k, , c]) => <path key={k} fill="none" stroke={c} strokeWidth={k === 'us' ? 2.6 : 1.8} strokeLinejoin="round"
          d={'M' + pts.map((p, i) => `${X(i).toFixed(1)} ${Y((p[k] - 1) * 100).toFixed(1)}`).join('L')} />)}
      </svg>
    </div>
  );
}

function UsOrders({ title, color, rows, names, render }) {
  return (
    <div>
      <div style={{ fontSize: 15, fontWeight: 700, color, marginBottom: 6 }}>{title}</div>
      {rows.map(o =>
        <div key={o.t} style={{ display: 'flex', gap: 9, alignItems: 'baseline', padding: '8px 0', borderTop: '1px solid var(--bd-soft)', fontSize: 13 }}>
          <b>{o.t}</b>
          <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--mut)', fontSize: 12 }}>{names[o.t]}</span>
          <span className="mono">{usShares(o.sh)}</span>
          <span className="mono" style={{ minWidth: 62, textAlign: 'right' }}>{render(o)}</span>
        </div>)}
      {rows.length === 0 && <div style={{ fontSize: 12, color: 'var(--mut)' }}>None this month</div>}
    </div>
  );
}

function UsStrongestView({ data }) {
  const [picked, setPicked] = React.useState(null);
  const [live, setLive] = React.useState(null);   // today's ranks and trend marks
  const ranks = live?.ranks, weak = live?.weak || [];
  const started = !!data?.started;
  React.useEffect(() => {
    if (!started) return;
    fetch('/api/us-strongest/ranks').then(r => r.ok ? r.json() : null).then(d => d && setLive(d)).catch(() => {});
  }, [started]);

  if (data === false) return <div className="page"><div className="loading">Failed to load US strongest 20.</div></div>;
  if (!data) return <div className="page"><div className="loading">Loading US strongest 20…</div></div>;

  const next = `${usDate(data.next_list, { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}, 8:00 am`;
  const head = (
    <div className="page-head">
      <div><h1 className="page-t">US strongest 20</h1><p className="page-sub">Next list: {next}{data.as_of ? ` · prices to ${usDate(data.as_of, { day: 'numeric', month: 'short' })}` : ''}{live?.market ? ` · ${live.market.icon} ${live.market.text}` : ''}</p></div>
      <span className="pf-stage open">Paper only</span>
    </div>
  );
  if (!started) return (
    <div className="page">{head}
      <div className="mt-card" style={{ padding: '44px 20px', textAlign: 'center', color: 'var(--mut)', fontSize: 13.5 }}>
        The first list has not been made yet. It starts with {usMoney(data.start_cash)} on paper.
      </div>
    </div>
  );

  const { months, names, total, curve } = data;
  const sel = picked == null ? months.length - 1 : picked;
  const m = months[sel];
  const cards = [
    ['Paper account', usMoney(data.value), 'var(--navy)'],
    ['Strongest 20', <UsPct v={total.us} />],
    ['S&P 500', <UsPct v={total.SPY} />],
    ['Biggest fall', `${data.drop ? '−' : ''}${data.drop.toFixed(0)}%`, data.drop ? US_RED : 'var(--navy)'],
  ];
  const stocks = data.stocks.map(s => ({ ...s, rank: ranks ? (ranks[s.t] ?? null) : s.rank })).sort((a, b) => weak.includes(a.t) - weak.includes(b.t) || (a.rank || 999) - (b.rank || 999));
  return (
    <div className="page">{head}
      {data.warning && <div className="mt-card" style={{ padding: '11px 16px', marginBottom: 14, fontSize: 12.5, color: '#92400e', background: '#fffbeb' }}>{data.warning}</div>}
      <div className="sc-row" style={{ gridTemplateColumns: 'repeat(4,1fr)' }}>
        {cards.map(([l, v, c]) => <div key={l} className="sc"><div className="sc-v mono" style={{ color: c }}>{v}</div><div className="sc-l">{l}</div></div>)}
      </div>

      <div className="mt-card" style={{ marginBottom: 14 }}>
        <div className="card-head"><span className="card-head-t">{usMonth(m.date)} orders</span>
          <span className="card-head-c">{m.filled ? `filled at the US open, ${usDate(m.filled, { day: 'numeric', month: 'short' })}` : 'waiting for the next US open'}</span></div>
        <div style={{ padding: '14px 16px' }}>
          <div style={{ display: 'grid', gridTemplateColumns: m.sell.length || m.keep.length ? '1fr 1fr' : '1fr', gap: 28 }}>
            {(m.sell.length > 0 || m.keep.length > 0) && <UsOrders title={`Sell ${m.sell.length}`} color={US_RED} rows={m.sell} names={names} render={o => <UsPct v={o.g} />} />}
            <UsOrders title={`Buy ${m.buy.length}`} color={US_GREEN} rows={m.buy} names={names} render={o => usMoney(o.usd)} />
          </div>
          {m.keep.length > 0 && <>
            <div style={{ fontSize: 15, fontWeight: 700, margin: '16px 0 8px' }}>Keep {m.keep.length}</div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>{m.keep.map(t => <span key={t} style={{ background: 'var(--row)', borderRadius: 6, padding: '4px 8px', fontSize: 12, fontWeight: 600 }}>{t}</span>)}</div>
          </>}
          {m.skip.length > 0 && <div style={{ fontSize: 12, color: 'var(--mut)', marginTop: 10 }}>Skipped {m.skip.join(', ')}: one share costs too much</div>}
        </div>
      </div>

      {curve.length > 0 && <UsChart curve={curve} />}

      {curve.length > 0 && <div className="mt-card" style={{ marginBottom: 14 }}>
        <div className="card-head"><span className="card-head-t">Month by month</span><span className="card-head-c">click a month to see its orders</span></div>
        <table className="mt">
          <thead><tr><th>Month</th><th className="r">Strongest 20</th><th className="r">S&amp;P 500</th><th className="r">SPMO</th><th className="r">Sold / bought</th></tr></thead>
          <tbody>{months.map((x, i) => [x, i]).reverse().map(([x, i]) =>
            <tr key={x.date} onClick={() => setPicked(i)} style={{ cursor: 'pointer', background: i === sel ? 'var(--blue-soft)' : undefined }}>
              <td>{usMonth(x.date)}{i === months.length - 1 && <span style={{ color: 'var(--mut2)' }}> so far</span>}</td>
              <td className="r"><UsPct v={x.ret.us} /></td><td className="r"><UsPct v={x.ret.SPY} /></td><td className="r"><UsPct v={x.ret.SPMO} /></td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{x.sell.length} / {x.buy.length}</td>
            </tr>)}</tbody>
        </table>
      </div>}

      {stocks.length > 0 && <div className="mt-card">
        <div className="card-head"><span className="card-head-t">The {stocks.length} stocks now</span><span className="card-head-c">{weak.length > 0 && <><b style={{ color: US_RED, fontSize: 14 }}>!</b> = below its SMA50 and SMA200 · </>}{ranks ? 'red rank = past 40, due to be sold next month' : 'loading today’s ranks…'}</span></div>
        <table className="mt">
          <thead><tr><th>Rank</th><th>Stock</th><th className="r">Shares</th><th className="r">Bought at</th><th className="r">Value</th><th className="r">Gain</th></tr></thead>
          <tbody>{stocks.map(s =>
            <tr key={s.t}>
              <td className="mono" style={{ color: s.rank && s.rank <= 40 ? 'var(--ink)' : US_RED, fontWeight: s.rank && s.rank <= 40 ? 400 : 700 }}>{s.rank ?? '—'}</td>
              <td><b>{s.t}</b> <span style={{ color: 'var(--mut)', fontSize: 12 }}>{names[s.t]}</span>{weak.includes(s.t) && <b style={{ color: US_RED, fontSize: 16, lineHeight: 1, marginLeft: 8 }}>!</b>}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{s.sh}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>${s.cost.toFixed(2)}</td>
              <td className="r mono" style={{ color: 'var(--ink)' }}>{usMoney(s.value)}</td>
              <td className="r"><UsPct v={s.g} /></td>
            </tr>)}</tbody>
        </table>
      </div>}
    </div>
  );
}

/* FAQ panel shown instead of the Thai help when this page is open */
const US_FAQ = [
  ['What is it?', [
    'A list of the 20 US stocks that rose the most over the past year, picked from the S&P 500 (about 500 of the biggest US companies).',
    'It is a paper test with $20,000. No real money is used and no orders are placed for you.']],
  ['How does it pick stocks?', [
    'Once a month it ranks every stock by its 12-month gain, leaving out the latest month. Rank 1 rose the most.',
    'It only looks at price. It does not look at profits or news, and it cannot know which stocks will rise next.']],
  ['What do Buy, Sell and Keep mean?', [
    'Buy: the strongest stocks you do not own yet, until you hold 20.',
    'Sell: a stock you own has dropped below rank 40. Sell all of it.',
    'Keep: still in the top 40. Do nothing.']],
  ['How much of each?', [
    'The first month splits the money into 20 equal parts, about $1,000 each. After that, the money from the stocks sold is split equally between the new ones.',
    'Amounts are not exactly equal, because it buys whole shares only. If one share costs too much, that place stays empty until next month.']],
  ['When do I buy?', [
    'The same evening as the message, when the US market opens. If it is a US holiday, the next trading day. The message always shows the time.',
    'The price will be a little different from the message. In past tests about 9 in 10 were within 2%. If a stock opens much higher, buy fewer shares.',
    'One or two days late made little difference in past tests.']],
  ['When do I sell?', [
    'Only when a monthly message says Sell. There is no stop loss, so a stock can fall a long way before the next list.',
    'A red rank on this page means the stock is past 40 now. It is sold next month if it is still past 40.']],
  ['Does it make money?', [
    'In a 5-year test to December 2026 it made 107% after costs. The S&P 500 made 66% and the SPMO fund 111%.',
    'Over 10 years it made 240%, less than the S&P 500 (283%) and SPMO (430%). It also fell 52% at its worst.',
    'These are tests on past prices, before tax. Real results can be worse, and you can lose money.']],
  ['Should I use real money?', [
    'Not yet. Watch it here against the S&P 500 and SPMO for at least a year. If it cannot beat SPMO, that fund is the easier choice.']],
];

function UsHelp() {
  return (
    <div className="hd-body">
      <div className="hd-sec">
        <h3>US strongest 20 · each month</h3>
        <div className="hd-kv"><span>List arrives on Discord</span><span className="mono">first Monday · 8:00 am</span></div>
        <div className="hd-kv"><span>Buy and sell</span><span className="mono">same evening · 9:30 pm</span></div>
        <div className="hd-kv"><span>In US summer time</span><span className="mono">same evening · 8:30 pm</span></div>
        <p className="hd-note">Bangkok time. US summer time runs from mid-March to early November.</p>
      </div>
      {US_FAQ.map(([q, a]) =>
        <div key={q} className="hd-sec">
          <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--navy)', marginBottom: 6 }}>{q}</div>
          {a.map(t => <p key={t} style={{ fontSize: 12.5, lineHeight: 1.6, color: 'var(--ink)', margin: '0 0 6px' }}>{t}</p>)}
        </div>)}
    </div>
  );
}

Object.assign(window, { UsStrongestView, UsHelp, UsChart, UsPct, usDate });
