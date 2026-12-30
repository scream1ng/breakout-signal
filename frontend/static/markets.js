/* Signal (what to do), Portfolio (what is held), Backtest (does it work), Macro (the world today) and FAQ (how it works).
   Data: /api/markets (practice accounts), /api/news (gold and Bitcoin calls), /api/signal-log (record), /api/market-chart (prices), /api/market-moves (how each stock is doing)
   /api/macro (world map), /api/system (the Status page) and markets-results.json (10-year test). Amounts are percentages of the account, so they fit an account of any size. */
const $ = (s) => document.querySelector(s), STOCKS = ['th', 'us', 'au'], SOLO = ['gold', 'btc'], MARKETS = [...STOCKS, ...SOLO], PAGES = ['signal', 'portfolio', 'backtest', 'macro'], PLAIN = ['signal', 'macro', 'status'];   // plain: no market switch
const NAME = { th: 'Thailand', au: 'Australia', us: 'USA', gold: 'Gold', btc: 'Bitcoin' }, SHORT = { th: 'TH', us: 'US', au: 'AU', gold: 'Gold', btc: 'BTC' };
const FUND = { th: 'SET50 fund', au: 'ASX 200 fund', us: 'S&P 500 fund' }, CUR = { th: '฿', us: '$', au: 'A$', gold: '$', btc: '$' };
const SURE = {
  gold: ['Smoother, not richer', 0, [[1, 'Smaller worst fall: 27%, just holding 34%'], [0, 'Earned less than holding: 9.3% a year against 12.2%'], [0, 'Beat holding in only 1 of the last 10 years'], [0, 'Picked as the best of eight rules on the same prices, so part of it may be luck']]],
  btc: ['Promising, not proven', 0, [[1, 'Smaller falls in both halves of the test, 2015 to 2020 and 2021 to 2026'], [1, 'Much better than holding in the crash years 2018, 2022 and 2026'], [0, 'Still fell 64% at worst'], [0, 'Most of the profit came in 2017. Without it: about 19% a year, holding 15%'], [0, 'Picked as the best of eight rules on the same prices, so part of it may be luck']]],
  th: ['Strongest evidence', 1, [[1, 'Beat random picks in 2003 to 2010, years it had never seen'], [1, 'Still ahead with only companies listed by 2012'], [0, 'Leans on big winners. Without 2021 it made 5.5% a year, the fund 2.2%'], [0, 'Barely beat random picks in 12 other countries before 2006'], [0, 'Failed companies are missing from the data. Counting them, expect nearer 7% a year']]],
  au: ['Promising, not proven', 0, [[1, 'Beat the fund in 75% of 5-year holds since 2010'], [1, 'The same idea beat random picks in 11 of 12 other countries before 2006'], [0, 'Since October 2022 it made 29%, the fund 58%'], [0, 'Most of the lead came in 2019. Without that year it made 8.0% a year, the fund 7.5%'], [0, 'Only matched random picks with companies listed by 2012'], [0, 'Behind the fund when limited to big, busy stocks']]],
  us: ['Not proven', 0, [[1, 'Beat the fund in 85% of 5-year holds since 2010'], [1, 'Beat random picks in 1975 to 1999, most clearly after 1984'], [0, 'About level with random picks in 2000 to 2005'], [0, 'Behind the fund in 2009 to 2012']]],
};
/* ── FAQ: [question, answer] ── */
const LIST_BUY = (n) => `Once a month, the ${n} stocks are ranked by how far the price is above its 200-day average (the average price of the last 200 days). The top 15 fill the empty places.`;
const LATE = 'Follow only the new buys from today. Don\'t copy old positions: their best days may be over. Your result will differ from the portfolio page at first.';
const CLOSED = 'Use the next day the market is open. The page knows the main holidays, but not every one.';
const ASK = {
  th: [['When do I buy?', 'The day after a stock closes at a new 2-year high. It must trade at least ฿10 million a day.'], ['When do I sell?', 'The day after it closes 15% below its highest close since you bought it. Sell all of it. There is no profit target: a few big winners make most of the profit.'],
    ['How much do I buy?', 'The percentage on the Signal page, usually 10% of your account. That makes 10 stocks at most.'], ['How many shares is that?', 'Example: 10% of ฿200,000 is ฿20,000. At ฿14.50 a share that is 1,300 shares, because Thai shares are sold in lots of 100. If 10% is not enough for 100 shares, skip that stock. ฿300,000 or more works best.'],
    ['What time do I order?', 'Any time that day, sells first. Don\'t chase the price up. One day late cost nothing in tests, five days late cost about 4 points a year.'], ['Why does buying stop sometimes?', 'When the SET50 fund is below its 200-day average, the market is falling. Then buy nothing, and keep what you hold until it sells.'], ['I start today. What now?', LATE], ['What if the market is closed?', CLOSED]],
  us: [['When do I buy?', LIST_BUY('500 busiest')], ['When do I sell?', 'At the monthly check, when a stock has left the top quarter of the list. Between place 15 and there, keep it.'], ['How much do I buy?', 'The percentage on the Signal page, about 7% or less. Stocks that swing a lot get less.'],
    ['Why does buying stop sometimes?', 'When the S&P 500 fund is below its 200-day average, the market is falling. Then the list only sells.'], ['Is this a trade signal?', 'No. Only Thailand is. The USA is shown for information.'], ['What if the market is closed?', CLOSED]],
  au: [['When do I buy?', LIST_BUY('busy') + ' They must trade at least A$1 million a day.'], ['When do I sell?', 'At the monthly check, when a stock has left the top quarter of the list. Also on any day it closes 30% below its highest close.'], ['How much do I buy?', 'The percentage on the Signal page, about 7% or less. Stocks that swing a lot get less. An order must be at least A$500.'],
    ['Does buying ever stop?', 'No. In tests a pause did not help in Australia.'], ['Is this a trade signal?', 'No. Only Thailand is. Australia is shown for information.'], ['What if the market is closed?', CLOSED]],
  gold: [['When do I buy?', 'At the end of a month, if the price is higher than 12 months ago.'], ['When do I sell?', 'At the end of a month, if the price is lower than 12 months ago.'], ['How often does it change?', 'About 3 times in 2 years.'], ['Is it better than just holding?', 'No, holding earned more. The rule only made the big falls smaller.'], ['How much do I buy?', 'The rule doesn\'t say. Decide the amount before you buy.']],
  btc: [['When do I buy?', 'When it closes 3% above its 200-day average (the average price of the last 200 days).'], ['When do I sell?', 'When it closes 3% below that average. In between, do nothing.'], ['Is it better than just holding?', 'Mostly in crash years. In 7 of the last 10 years holding did as well or better.'], ['How much do I buy?', 'The rule doesn\'t say. It has lost more than half before, so use only money you can lose.']],
};
// From 20,000 reshuffled 10-year runs of the backtest, slowed to 7% a year.
const EXPECT = { th: 'Plan for about 7% a year, a fall of about 30% at some point, and a 1 in 4 chance of still being down after 5 years.' };
const PATHS = { bell: 'M6 16.500v-5.500a6 6 0 1 1 12 0v5.500l1.500 1.500h-15zM10 21h4', signal: 'M3 12h4l3-7 4 14 3-7h4', portfolio: 'M12 3v9l7.5 5M12 3a9 9 0 1 0 7.5 14A9 9 0 0 0 12 3z', backtest: 'M4 19V5M4 19h16M8 15l4-5 3 3 5-7', macro: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c3.6 4 3.6 14 0 18M12 3c-3.6 4-3.6 14 0 18', faq: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM9.7 9.4a2.4 2.4 0 1 1 3.4 2.3c-.8.4-1.1.9-1.1 1.7M12 16.6h.01', cross: 'M6 6l12 12M18 6L6 18', side: 'M6 4.500h12a2.500 2.500 0 0 1 2.500 2.500v10a2.500 2.500 0 0 1-2.500 2.500H6A2.500 2.500 0 0 1 3.500 17V7A2.500 2.500 0 0 1 6 4.500zM9.500 4.500v15', dark: 'M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z', light: 'M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.300l1.4 1.400M17.3 17.300l1.4 1.400M5.3 18.700l1.400-1.400M17.3 6.700l1.400-1.400' };
const TITLE = { signal: 'Signal', portfolio: 'Portfolio', backtest: 'Backtest', macro: 'Macro', faq: 'FAQ', status: 'Status' };
const icon = (k) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${PATHS[k]}"/></svg>`;

// Three candles, the last one breaks above the dashed old high. Same drawing as icon.svg.
const LOGO = '<svg class="logo" viewBox="0 0 47 47" fill="currentColor" aria-hidden="true"><rect x="1" y="11.5" width="7" height="5" rx="2.2"/><rect x="10.5" y="11.5" width="7" height="5" rx="2.2"/><rect x="20" y="11.5" width="7" height="5" rx="2.2"/><rect x="1" y="26" width="11" height="19" rx="3"/><rect x="16" y="21.5" width="11" height="19" rx="3"/><rect x="31" y="2" width="15" height="34" rx="3.6"/></svg>';

const store = (k, v) => { try { return v === undefined ? localStorage.getItem(k) : localStorage.setItem(k, v); } catch { return null; } };
let D = null, R = null, N = null, L = null, G = null, W = null, S = null, land = '764', failed = false, all = new Set(), pick = null, range = 1, Q = {}, B = { want: [] };
// The address says where we are: #signal, #portfolio-us, #backtest-gold. So the phone's back swipe works.
let page = 'signal', market = 'th';
function where() {
  const [p, m] = location.hash.slice(1).split('-'); all.clear();
  page = p in TITLE ? p : 'signal'; if (MARKETS.includes(m)) market = m;
}
where();
let done = new Set(); try { done = new Set(JSON.parse(store('bs_done') || '[]')); } catch { /* start empty */ }

const wide = () => innerWidth >= 1000, desk = () => innerWidth >= 820;   // wide: room for a chart next to the page. desk: side menu instead of the dock
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const n0 = (x) => Math.round(x).toLocaleString('en-US');
const pct = (x, d = 0) => { const a = Math.abs(x).toFixed(d); return (+a === 0 ? '' : x > 0 ? '+' : '−') + (+a >= 1000 ? (+a).toLocaleString('en-US') : a) + '%'; };
const tone = (x, d = 0) => { const t = pct(x, d); return `<span class="${t[0] === '+' ? 'up' : t[0] === '−' ? 'down' : 'muted'}">${t}</span>`; };
const part = (x) => +x.toFixed(1) + '%';   // 6.6%, not 7%: fifteen orders of 7% would be more than the account
const price = (x) => x < 1 ? x.toFixed(3) : x >= 1000 ? n0(x) : x.toFixed(2);
const day = (s, o = { day: 'numeric', month: 'short', year: 'numeric' }) => new Date(s + 'T00:00').toLocaleDateString('en-GB', o);
const SHORTDAY = { day: 'numeric', month: 'short' };
// Times come in UTC and are shown in the reader's own time: "today 18:10", "Sat 16 Jan, 06:20".
function when(iso, from = false) {
  if (!iso) return '';
  const d = new Date(iso), at = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }), days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 864e5);
  const on = d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }).replace(',', '');
  return from ? `${on}, from ${at}` : days === 0 ? `today ${at}` : days === 1 ? `tomorrow ${at}` : `${on}, ${at}`;
}
const full = (x) => !x.nm || x.nm.toUpperCase() === x.t ? '' : esc(x.nm);   // PTT is just PTT
const act = (a, small) => `<span class="act ${a.toLowerCase()}${small ? ' small' : ''}">${a}</span>`;
const doing = (a) => a === 'Buy' || a === 'Sell', badge = (a, small) => doing(a) ? act(a, small) : '';   // a badge only when there is something to do
const orders = (m) => [...(D[m].orders?.list || [])].sort((a, b) => (a.o === 'BUY') - (b.o === 'BUY'));
const key = (m, o) => `${m}${o.from}${o.o}${o.t}`;
const rank = (m, r) => r ? `Rank ${r}${D[m].listed ? ` of ${D[m].listed}` : ''}` : 'Left the list';
const why = (m, o) => o.why === 'high' ? 'New 2-year high' : o.why === 'trail' ? `${Math.round(D[m].trail * 100)}% below its high` : rank(m, o.rank);
const call = (a) => N?.markets?.[a];
const owns = (a) => ['Buy', 'Hold'].includes(call(a)?.call);
const limit = (x) => esc(x.level.replace(/^\w+ /, '').replace(' at month end', ''));   // "above $70,297"

/* ── Charts ── */
function chart(id, pts, h, o) {
  if (pts.length < 2) return '<p class="muted" style="padding:14px 0">The chart starts after the next trading day.</p>';
  const w = Math.min(o.w || 1000, desk() ? 760 : innerWidth - 70), t = (x) => o.log ? Math.log(x) : x, vals = pts.flatMap((p) => [p[1], p[2]]);
  const lo = Math.min(...vals), hi = Math.max(...vals), left = o.marks ? 42 : 1, foot = o.years ? 24 : 8;
  const X = (i) => left + (w - left - 5) * i / (pts.length - 1), Y = (v) => 8 + (h - 8 - foot) * (t(hi) - t(v)) / ((t(hi) - t(lo)) || 1);
  const path = (k) => 'M' + pts.map((p, i) => `${X(i).toFixed(1)} ${Y(p[k]).toFixed(1)}`).join('L');
  const grid = (o.marks || []).filter((v) => v >= lo && v <= hi).map((v) => `<line x1="${left}" x2="${w}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--sep)" stroke-width=".7"/><text x="0" y="${Y(v) + 4}" font-size="12" fill="var(--muted)">${o.label(v)}</text>`).join('');
  const years = (o.years || []).map(([i, s]) => `<text x="${X(i)}" y="${h - 4}" font-size="12" text-anchor="middle" fill="var(--muted)">${s}</text>`).join('');
  const end = pts.length - 1, dot = o.marks ? `<circle cx="${X(end)}" cy="${Y(pts[end][1])}" r="4" fill="var(--up)"/>` : '';
  return `<div class="chart" ${id ? `data-chart="${id}" data-left="${left}" data-w="${w}"` : ''}><svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(o.alt)}">${grid}${years}<path d="${path(2)}" fill="none" stroke="var(--fund)" stroke-width="1.6" stroke-linejoin="round"/><path d="${path(1)}L${X(end).toFixed(1)} ${h - foot}L${left} ${h - foot}Z" fill="var(--up)" opacity=".1"/><path d="${path(1)}" fill="none" stroke="var(--up)" stroke-width="2.4" stroke-linejoin="round"/>${dot}<line class="cur" y1="4" y2="${h - foot}" stroke="var(--muted)" visibility="hidden"/></svg>${id ? '<div class="tip glass"></div>' : ''}</div>`;
}

const legend = (a, b) => `<div class="leg"><span><i style="background:var(--up)"></i>${a}</span><span><i style="background:var(--fund)"></i>${b}</span></div>`;

// The rule in one picture. Shapes only, no real prices.
const dot = (x, y, c, t, dx, dy, a = 'start') => `<circle cx="${x}" cy="${y}" r="7" fill="var(--${c})" stroke="var(--card)" stroke-width="2"/><text x="${x + dx}" y="${y + dy}" text-anchor="${a}" fill="var(--${c}-text)" font-weight="700">${t}</text>`;
const lineOf = (d) => `<path d="${d}" fill="none" stroke="var(--ink)" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>`;
const dash = (d, c) => `<path d="${d}" fill="none" stroke="var(--${c})" stroke-width="2" stroke-dasharray="5 4"/>`;
const ranks = (mid, rest) => `<text x="4" y="24" class="soft">Strongest</text><text x="356" y="24" text-anchor="end" class="soft">Weakest</text>
  <rect x="4" y="38" width="60" height="44" rx="10" fill="var(--buy)"/><rect x="67" y="38" width="86" height="44" rx="10" fill="var(--hold)"/><rect x="156" y="38" width="200" height="44" rx="10" fill="var(--sell)"/>
  <g fill="#fff" font-weight="700" text-anchor="middle"><text x="34" y="65">Buy</text><text x="110" y="65">Keep</text><text x="256" y="65">Sell</text></g>
  <g class="soft"><text x="34" y="104" text-anchor="middle">1 to 15</text><text x="110" y="104" text-anchor="middle">${mid}</text><text x="256" y="104" text-anchor="middle">${rest}</text></g><text x="180" y="146" text-anchor="middle" class="soft">Checked once a month</text>`;
const DRAW = {
  th: `${dash('M8 72H132', 'muted')}<text x="8" y="62" class="soft">2-year high</text>${lineOf('M8 118L30 88L52 112L76 80L98 106L120 90L138 62L164 74L188 40L210 54L238 20L262 44L280 36L300 83L316 100')}${dash('M138 118H188V98H238V82H352', 'sell')}${dot(138, 62, 'buy', 'Buy', -6, -14, 'end')}${dot(300, 83, 'sell', 'Sell', 14, -8)}<text x="138" y="140" fill="var(--sell-text)">15% below the highest price</text>
    <g class="soft"><text x="8" y="176">1. New high</text><text x="138" y="176">2. Let it run</text><text x="352" y="176" text-anchor="end">3. Falls 15%</text></g>`,
  us: ranks('to 125', '126 to 500'), au: ranks('top quarter', 'the rest'),
  gold: `${lineOf('M8 120L40 104L72 112L104 84L140 92L176 56L212 66L250 34L284 72L318 96L348 116')}${dash('M40 104H212', 'buy')}${dash('M176 56H318', 'sell')}<circle cx="40" cy="104" r="4" fill="var(--muted)"/><circle cx="176" cy="56" r="4" fill="var(--muted)"/>${dot(212, 66, 'buy', 'Buy', 0, -16, 'middle')}${dot(318, 96, 'sell', 'Sell', 12, -12)}<text x="40" y="142" class="soft">12 months ago</text><text x="180" y="176" text-anchor="middle" class="soft">Higher than 12 months ago: buy. Lower: sell.</text>`,
  btc: `${lineOf('M8 112L36 118L64 104L92 112L124 72L152 80L184 34L212 48L240 30L268 72L292 98L320 112L350 104')}<path d="M8 96C90 100 130 86 190 74S300 66 350 80" fill="none" stroke="var(--fund)" stroke-width="2.4"/>${dot(118, 79, 'buy', 'Buy', -12, -8, 'end')}${dot(276, 80, 'sell', 'Sell', 12, -6)}<text x="180" y="148" text-anchor="middle" class="soft">Grey line: 200-day average</text><text x="180" y="172" text-anchor="middle" class="soft">3% above the average: buy. 3% below: sell.</text>`,
};

/* ── Shared pieces ── */
const seg = () => `<div class="seg" role="group" aria-label="Market" style="--i:${MARKETS.indexOf(market)}">${MARKETS.map((m) => `<button data-market="${m}" aria-label="${NAME[m]}" ${m === market ? 'aria-current="true"' : ''}>${SHORT[m]}</button>`).join('')}</div>`;
const flip = () => { const to = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'; return `<button class="flip" data-flip="1" aria-label="Switch to ${to} mode">${icon(to)}<span>${to === 'dark' ? 'Dark' : 'Light'} mode</span></button>`; };
const help = () => `<button class="help" data-page="faq" aria-label="FAQ: how it works" ${page === 'faq' ? 'aria-current="page"' : ''}>${icon('faq')}<span>FAQ</span></button>`;   // read once, so not in the main menu
const bell = () => `<button class="bell" data-bell="1" aria-label="Notifications: ${B.want.length ? 'on' : 'off'}" ${B.want.length ? 'data-on' : ''}>${icon('bell')}<span>Notifications</span><em>${B.want.length ? 'On' : 'Off'}</em></button>`;
function head() {
  if (!desk()) return `<header class="head"><h1>${TITLE[page]}</h1>${bell()}${help()}${flip()}</header>`;
  if (page === 'signal') { const [h, p] = headline(); return `<header class="head"><h1>${h}</h1>${p ? `<p class="muted">${p}</p>` : ''}</header>`; }
  return `<header class="head${['portfolio', 'backtest', 'macro'].includes(page) ? ' quiet' : ''}"><h1>${TITLE[page]}${PLAIN.includes(page) ? '' : `<span> · ${NAME[market]}</span>`}${page === 'portfolio' ? '<span> · practice money</span>' : ''}</h1></header>`;
}
const sec = (title, right, body) => `<section class="sec"><div class="row"><h2>${title}</h2>${right ? `<span class="end">${right}</span>` : ''}</div>${body}</section>`;
const list = (rows) => `<div class="card list">${rows}</div>`;
const more = (id, n) => `<button class="more" data-all="${id}">Show ${n} more</button>`;
// Lists are always complete. Only the record of calls, which grows for years, starts with its newest 20.
const few = (id, rows, n = 20) => all.has(id) || rows.length <= n + 1 ? rows.join('') : rows.slice(0, n).join('') + more(id, rows.length - n);
const same = (m, t) => wide() && pick && pick.m === m && pick.t === t ? ' sel' : '';
const open = (m, t) => `data-open="${m}" data-t="${esc(t)}"`;
const late = (x) => `<div class="note" role="alert"><b>Prices are late. Don't trade yet.</b>${x.next ? `Next try ${when(x.next)}.` : 'It tries again by itself.'}</div>`;
const facts = (rows) => `<dl class="card pad facts">${rows.filter(Boolean).map(([a, b]) => `<div><dt>${a}</dt><dd>${b}</dd></div>`).join('')}</dl>`;
const NEWSDOWN = '<p class="card pad muted">Could not load. Open the page again in a minute.</p>';

/* ── Pages ── */
function orderRow(m, o) {
  const k = key(m, o), buy = o.o === 'BUY';
  return `<div class="item cols orders${same(m, o.t)}"><button class="pick" ${open(m, o.t)}>${act(buy ? 'Buy' : 'Sell')}<span class="grow"><b class="cut">${esc(o.t)}</b><span class="muted s cut">${why(m, o)}</span></span><span class="wide-only r">${CUR[m]}${price(o.px)}</span><span class="end"><b>${buy ? part(o.pct) : 'All'}</b><span class="muted s">${buy ? 'of account' : 'you own'}</span></span></button><label class="done"><input class="tick" type="checkbox" data-done="${esc(k)}" ${done.has(k) ? 'checked' : ''} aria-label="Done: ${buy ? 'buy' : 'sell'} ${esc(o.t)}"><span>Done</span></label></div>`;
}
function stockSection(m) {
  const d = D[m], rows = orders(m);
  return sec(NAME[m] + (d.info ? ' <span class="info">info only</span>' : ''), `<span class="muted s">${when(d.orders.opens, true)}</span>`, orderList(m, rows));
}
const orderList = (m, rows) => `<div class="cap cols orders wide-only"><span>Order</span><span>Stock</span><span>Why</span><span class="r">Last close</span><span class="r">Amount</span><span class="r">Done</span></div>` + list(rows.map((o) => orderRow(m, o)).join(''));
const ordered = (m) => !D[m].late && orders(m).length > 0;
// Thailand is the only trade signal, so it comes first. On a computer its orders are the title of the page.
function thai() {
  const d = D.th, rows = orders('th');
  const pause = d.started && !d.buying ? `<p class="muted s hint">No buys now: the ${esc(d.fund)} is below its 200-day average.</p>` : '';
  const body = d.late ? late(d) : rows.length ? orderList('th', rows) : desk() ? '' : list(`<div class="item quiet"><span class="grow">No orders</span><span class="muted s end">${d.started ? 'Next' : 'First'} check ${when(d.next)}</span></div>`);
  return desk() ? body + pause ? `<section class="sec">${body + pause}</section>` : '' : sec(NAME.th, rows.length && !d.late ? `<span class="muted s">${when(d.orders.opens, true)}</span>` : '', body + pause);
}
function headline() {
  if (!D) return ['Signal', ''];
  const d = D.th, n = orders('th').length, practice = 'Practice money.';
  if (d.late) return ['Thai prices are late', practice];
  if (!n) return ['No Thai orders', `${d.started ? 'Next' : 'First'} check ${when(d.next)}. ${practice}`];
  const at = new Date(d.orders.opens), today = at.toDateString() === new Date().toDateString();
  return [`${n} Thai order${n > 1 ? 's' : ''} for ${today ? 'today' : at.toLocaleDateString('en-GB', { weekday: 'long' })}`,
    `Place ${n > 1 ? 'them' : 'it'} from ${at.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })} on ${at.toLocaleDateString('en-GB', { day: 'numeric', month: 'long' })}. ${practice}`];
}
// Every quiet market says the same: no orders, what it waits for, and when it is checked again.
const LATER = ['<span class="warn">Late prices</span>', 'Don\'t trade yet'];
function otherRow(m) {
  const solo = SOLO.includes(m), x = solo ? call(m) : D[m];
  let [order, wait] = ['No orders', ''], next = when(x.next), go = solo ? open(m, m) : `data-page="portfolio" data-market="${m}"`;
  if (!x.started) [wait, go] = ['The first check', solo ? '' : go];
  else if (x.late) [order, wait] = LATER;
  else if (!solo) wait = !x.buying ? (desk() ? 'Market above its 200-day average' : 'A stronger market') : x.trail && x.hold.length ? (desk() ? `Monthly list, or a stock falling ${Math.round(x.trail * 100)}%` : `List or a ${Math.round(x.trail * 100)}% fall`) : desk() ? 'The next monthly list' : 'The next list';
  else {
    if (doing(x.call)) [order, wait] = [act(x.call), m === 'gold' ? `${owns(m) ? 'Higher' : 'Lower'} than 12 months ago` : `3% ${owns(m) ? 'above' : 'below'} its 200-day average`];
    else wait = `${desk() ? 'Price' : owns(m) ? 'Sells' : 'Buys'} ${limit(x)}`;
    if (m === 'gold') next = 'Month end';
  }
  if (!desk() && order === 'No orders' && !(solo && x.started)) wait = `Waiting for ${wait[0].toLowerCase()}${wait.slice(1)}`;   // no column title on a phone
  const tag = go ? 'button' : 'div';
  return `<${tag} class="item cols others${same(m, m)}" ${go}><span class="grow"><b>${NAME[m]}</b><span class="muted s">${wait}</span></span><span class="end"><span>${order}</span><span class="muted s">${next}</span></span></${tag}>`;
}
function others() {
  const quiet = ['us', 'au'].filter((m) => !ordered(m)), news = !N ? '<div class="loading"></div>' : N.failed ? NEWSDOWN : '';
  return sec('Other markets <span class="info">info only</span>', '', `<div class="cap cols others wide-only"><span>Market</span><span>Order</span><span>What we wait for</span><span class="r">Next check</span></div>` + (quiet.length || !news ? list([...quiet, ...(news ? [] : SOLO)].map(otherRow).join('')) : '') + news);
}

/* How a stock is doing: the last day, 1 month, 3 months and its strength against the market */
const move = (m, t) => Q[m]?.stocks?.[t], num = (x, d) => x == null ? '<span class="muted">–</span>' : tone(x, d), when1 = (m) => !Q[m]?.day ? 'Day' : Q[m].today ? 'Today' : day(Q[m].day, SHORTDAY);
const doingFacts = (m, t) => { const x = move(m, t), f = Q[m]?.market, vs = (k) => f?.[k] == null ? '' : ` <span class="muted">market ${pct(f[k])}</span>`; return x ? [[when1(m), num(x.d, 1)], ['1 month', num(x.m1) + vs('m1')], ['3 months', num(x.m3) + vs('m3')], ['Strength', x.rs == null ? '–' : `${x.rs} <span class="muted">market about 70</span>`]] : []; };
const shade = (i, n) => `color-mix(in srgb, var(--ink) ${Math.round(88 - 62 * i / Math.max(n - 1, 1))}%, var(--card))`;
// An account with nothing in it looks the same in every market, also before its first check.
const summary = (made, line) => `<section><div class="big">${tone(made, 1)}</div><p class="muted">${line}</p></section>`;
const starts = (x) => `starts ${new Date(x.next).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}`;
const single = (row, hint) => `<section class="sec"><div class="cap"><span class="grow"></span><span>% of account</span></div>${list(row)}${hint ? `<p class="muted s hint">${hint}</p>` : ''}</section>`;
const onlyCash = (hint) => single('<div class="item hold"><span class="grow"><b>Cash</b></span><span class="w">100%</span></div>', hint);
function portfolio() {
  const m = market;
  if (SOLO.includes(m)) {
    const x = call(m);
    if (!N) return '<div class="loading"></div>'; if (N.failed) return NEWSDOWN;
    if (!x.started) return summary(0, `${starts(x)} · buy and keep 0.0%`) + onlyCash(`Nothing bought yet. First check ${when(x.next)}`);
    return (x.late ? late(x) : '') + summary(x.follow, `since ${day(x.start)} · buy and keep ${pct(x.hold, 1)}`) + (owns(m)
      ? single(`<button class="item hold${same(m, m)}" ${open(m, m)}><span class="grow"><b>${NAME[m]}</b>${badge(x.call, 1)}</span><span class="w">100%</span></button>`, `Sells ${limit(x)}${m === 'gold' ? ' at month end' : `. Next check ${when(x.next)}`}`)
      : onlyCash(`Buys ${limit(x)}${m === 'gold' ? ' at month end' : `. Next check ${when(x.next)}`}`));
  }
  const d = D[m], note = d.late ? late(d) : '';
  if (!d.started) return note + summary(0, `${starts(d)} · market 0.0%`) + onlyCash(`No stocks yet. First check ${when(d.next)}`);
  if (!d.hold.length) return note + summary(d.curve.at(-1)[1], `since ${day(d.start)} · market ${pct(d.curve.at(-1)[2], 1)}`) + onlyCash(`No stocks yet. ${orders(m).length ? `First orders ${when(d.orders.opens, true)}` : `Next check ${when(d.next)}`}`);
  const gone = d.curve.at(-1), rows = [...d.hold].sort((a, b) => b.pct - a.pct), most = Math.max(d.cash, ...rows.map((h) => h.pct), 1), c = CUR[m];
  const bar = (v, cash) => `<i class="bar wide-only${cash ? ' cash' : ''}"><i style="width:${100 * v / most}%"></i></i>`;
  return note + summary(gone[1], `since ${day(d.start)} · market ${pct(gone[2], 1)}`) + `
    <div class="alloc" role="img" aria-label="Share of each stock">${rows.map((h, i) => `<i style="flex:${h.pct};background:${shade(i, rows.length)}"></i>`).join('')}${d.cash > 0 ? `<i style="flex:${d.cash};background:var(--fill)"></i>` : ''}</div>
    <section class="sec"><div class="cap cols holds"><span class="grow"><span class="wide-only">Stock</span></span><span class="wide-only r">Bought</span><span class="wide-only r">Last close</span><span class="wide-only r">${d.trail ? 'Sell below' : 'Rank'}</span><span class="wide-only"></span><span class="r">% of account</span><span class="g">Profit</span></div>
    ${list(rows.map((h, i) => `<button class="item hold cols holds${same(m, h.t)}" ${open(m, h.t)}><i class="sw" style="background:${shade(i, rows.length)}"></i><span class="grow"><b class="cut">${esc(h.t)}</b>${h.selling ? act('Sell', 1) : ''}<span class="wide-only muted s cut">${full(h)}</span></span><span class="wide-only r muted">${c}${price(h.px)}</span><span class="wide-only r">${c}${price(h.now)}</span><span class="wide-only r muted">${h.line ? c + price(h.line) : h.rank || 'New'}</span>${bar(h.pct)}<span class="w">${part(h.pct)}</span><b class="g">${tone(h.g)}</b></button>`).join('') + `<div class="item hold cols holds"><i class="sw" style="background:var(--fill)"></i><span class="grow"><b>Cash</b></span><span class="wide-only"></span><span class="wide-only"></span><span class="wide-only"></span>${bar(d.cash, 1)}<span class="w">${part(d.cash)}</span><span class="g"></span></div>`)}</section>`;
}
const AFTER = [['3m', '3 months'], ['1m', '1 month'], ['1w', '1 week']];
function record(m) {
  if (L?.of !== m) return '<div class="loading"></div>'; if (L.failed) return NEWSDOWN;
  const mine = L.calls.filter((c) => c.market === m), sold = D[m]?.trades || [];
  if (!mine.length && !sold.length) return '<p class="card pad muted">No calls yet. Every Buy and Sell is saved here, then checked after 1 week, 1 month and 3 months.</p>';
  const right = L.score.filter((x) => x.market === m && x['1m']?.finished >= 10).map((x) => `${x['1m'].right_percent}% of ${n0(x['1m'].finished)} ${x.call === 'BUY' ? 'buys' : 'sells'} were right after 1 month`).join(', ');
  return (mine.length ? list(few('calls', mine.map((c) => { const k = AFTER.find(([k]) => typeof c.after[k] === 'number'); return `<div class="item">${act(c.call === 'BUY' ? 'Buy' : 'Sell')}<span class="grow"><b class="cut">${esc(SOLO.includes(m) ? c.name : c.ticker)}</b><span class="muted s cut">${day(c.day)}, at ${CUR[m]}${price(c.price)}</span></span><span class="end">${k ? `<b>${tone(c.after[k[0]], 1)}</b><span class="muted s">after ${k[1]}</span>` : '<span class="muted s">Too early</span>'}</span></div>`; }))) : '') + `<p class="muted s hint">${right ? right + '. ' : ''}The change is the price move, so a good Sell shows a fall.</p>`
    + (sold.length ? `<div class="card pad"><table><thead><tr><th>Sold</th><th>Bought</th><th>Sold on</th><th>Result</th></tr></thead><tbody>${sold.map((t) => `<tr><td>${esc(t.t)}</td><td>${day(t.b, SHORTDAY)}</td><td>${day(t.s, SHORTDAY)}</td><td>${tone(t.g)}</td></tr>`).join('')}</tbody></table></div>` : '');
}
function backtest() {
  const m = market, solo = SOLO.includes(m), word = solo ? 'Buy and keep' : 'Market';
  if (!R) return '<div class="loading"></div><div class="loading"></div>';
  const d = R[m], years = [2018, 2020, 2022, 2024, 2026].map((y) => [d.ten.findIndex((p) => p[0] >= `${y}-01-01`), y]), now = d.ten.at(-1), test = solo && call(m)?.test;
  const wait = (k) => { let hi = 0, at, most = 0; for (const p of d.ten) { if (p[k] >= hi) { hi = p[k]; at = p[0]; } most = Math.max(most, new Date(p[0]) - new Date(at)); } return (most / 31557600000).toFixed(1); };
  const grew = (x) => x >= 10 ? Math.round(x) : x.toFixed(1);
  return `<section><div class="big">${tone(d.ann[0], 1)}<small> a year</small></div><p class="muted">${word} ${pct(d.ann[1], 1)} · 10 years, after costs</p>${m === 'th' ? '<p><b>Expect about 7% a year in real life</b></p>' : d.ann[0] < d.ann[1] ? '<p><b>Just holding made more. The rule only made the falls smaller.</b></p>' : ''}</section>
    <section class="card pad chartbox">${chart('ten', d.ten, desk() ? 280 : 220, { marks: m === 'btc' ? [1, 3, 10, 30, 100] : [1, 2, 3, 4, 5, 6, 8], label: (v) => v + '×', years, log: 1, alt: 'Growth over ten years' })}<div style="margin-top:10px">${legend('Our rule', word)}</div></section>
    ${facts([[`${CUR[m]}1 million became`, `${CUR[m]}${grew(now[1])} million`], ['Worst fall', `${tone(d.fall[0])} <span class="muted s vs">${word.toLowerCase()} ${pct(d.fall[1])}</span>`], ['Longest recovery', `${wait(1)} years <span class="muted s vs">${word.toLowerCase()} ${wait(2)}</span>`], ['Years our rule won', `${d.years.filter((y) => y[1] > y[2]).length} of ${d.years.length}`], test && [`Since ${test.since}`, `${tone(test.year[0], 1)} a year <span class="muted s vs">buy and keep ${pct(test.year[1], 1)}</span>`], ['Proof', `<button class="link" data-sure>${SURE[m][0]}</button>`]]).replace('facts"', 'facts stats"')}
    <div class="card pad"><table><thead><tr><th>Year</th><th>Our rule</th><th>${word}</th></tr></thead><tbody>${[...d.years].reverse().map((y) => `<tr><td>${y[0]}</td><td><b>${tone(y[1])}</b></td><td class="muted">${pct(y[2])}</td></tr>`).join('')}</tbody></table></div>
    ${sec('Real calls since launch', '', record(m))}`;
}
function faq() {
  const m = market, sure = `<ul class="checks">${SURE[m][2].map(([ok, t]) => `<li><b role="img" aria-label="${ok ? 'Passed' : 'Weak point'}" class="${ok ? 'up' : 'down'}">${ok ? '✓' : '✕'}</b><span>${t}</span></li>`).join('')}</ul>`;
  const rows = [...ASK[m], ['How sure are we?', `<p><b>${SURE[m][0]}</b></p>${sure}`, 'sure'], ['Can I lose money?', `Yes. ${EXPECT[m] || 'Expect less than the backtest in real life.'}`]];
  return `<div class="card pad draw"><svg viewBox="0 0 360 186" role="img" aria-label="How the ${NAME[m]} rule works">${DRAW[m]}</svg></div><div class="card list">${rows.map(([q, a, id], i) => `<details class="qa" ${id ? `id="${id}"` : ''} ${i ? '' : 'open'}><summary>${q}</summary><div class="muted">${a}</div></details>`).join('')}</div>
    <p class="muted s hint"><a href="#status">System status</a></p>`;
}

/* ── Macro: how strong every market is against the world ── */
const mix = (a, b, t) => 'rgb(' + a.map((v, i) => Math.round(v + (b[i] - v) * t)).join(',') + ')';
const heat = (v) => { const t = Math.max(0, Math.min(1, (v - 30) / 55)), low = [224, 84, 95], mid = [227, 167, 46], high = [12, 155, 125]; return t < .5 ? mix(low, mid, t * 2) : mix(mid, high, t * 2 - 1); };
const power = (x) => x.rsm_hist?.at(-1);
const OOPS = (what) => `<div class="note" role="alert"><b>${what} could not load.</b>Try again in a few minutes.</div><button class="wide" data-again>Try again</button>`;
function macro() {
  if (!G) return '<div class="loading"></div><div class="loading"></div>';
  if (!G.indices?.length) return OOPS('The markets');
  const main = G.indices.filter((x) => !x.sub), on = {}, up = main.filter((x) => x.chg > 0).length;
  for (const x of main) if (!x.noMap) on[x.iso] = x;
  if (!on[land]) land = on['764'] ? '764' : Object.keys(on)[0];
  const x = on[land], order = (rows) => [...rows].sort((a, b) => (power(b) ?? -1) - (power(a) ?? -1));
  const row = (r, name, sub) => { const p = power(r); return `<div class="item hold"><i class="sw" style="background:${p == null ? 'var(--fill)' : heat(p)}"></i><span class="grow"><b class="cut">${esc(name)}</b><span class="muted s cut">${esc(sub)}</span></span><span class="w">${p == null ? '–' : Math.round(p)}</span><b class="g">${tone(r.chg, 1)}</b></div>`; };
  const group = (title, rows) => rows.length ? sec(title, '', `<div class="cap"><span class="grow"></span><span>Strength</span><span class="g">Last day</span></div>${list(rows.join(''))}`) : '';
  const quote = (r, dp = r.last >= 1000 ? 0 : 2) => r.last.toLocaleString('en-US', { minimumFractionDigits: dp, maximumFractionDigits: dp });
  const map = W && !W.failed ? `<svg class="map" viewBox="0 0 820 300" role="img" aria-label="World map coloured by strength. The same numbers are in the list.">${Object.entries(W).map(([id, d]) => `<path d="${d}" ${on[id] ? `data-land="${id}" fill="${power(on[id]) == null ? 'var(--open)' : heat(power(on[id]))}"${id === land ? ' class="on"' : ''}` : 'fill="var(--open)"'}/>`).join('')}${on[land] && W[land] ? `<path d="${W[land]}" class="ring"/>` : ''}</svg>` : W ? '<p class="muted gap">The map could not load. The list still works.</p>' : '<div class="loading"></div>';
  return `<section><div class="big">${up} of ${main.length}<small> markets went up</small></div><p class="muted">Last trading day · updated ${when(G.generated_at)}</p></section>
    <section class="card pad">${map}${x ? `<div class="row picked"><i class="sw" style="background:${power(x) == null ? 'var(--fill)' : heat(power(x))}"></i><span class="grow"><b>${esc(x.ctry)}</b> <span class="muted s">${esc(x.idx)}</span></span><span class="end"><b>${tone(x.chg, 1)}</b> <span class="muted s">week ${pct(x.wk, 1)}</span></span></div>` : ''}
      <div class="scale s muted"><span>Weak</span><i></i><span>Strong</span></div></section>
    <p class="muted s hint">Strength goes from 1 to 99: how well it did against the world fund over the last month.</p>
    <div class="trio"><div>${group('Stock markets', order(G.indices).map((r) => row(r, r.sub ? r.idx : r.ctry, r.sub ? 'USA' : r.idx)))}</div>
    <div class="stack">${group('Commodities', order(G.commodities || []).map((r) => row(r, r.name, '$' + quote(r))))}${group('Crypto', order(G.crypto || []).map((r) => row(r, r.name, '$' + quote(r))))}${group('Currencies', order(G.fx || []).map((r) => row(r, r.name, quote(r, r.dp ?? 2))))}</div></div>`;
}

/* ── Status: did every job run? Not in the menu, only linked from the FAQ ── */
const JOB = { market_th: 'Thai orders', fill_th: 'Thai practice buys and sells', remind_th: 'Thai reminder, 09:45', market_us: 'USA list', market_au: 'Australia list', news: 'Gold and Bitcoin calls', intraday_scan: 'Old scan, during the day', review_scan: 'Old scan, 16:25 review', eod_scan: 'Old scan, after the close', live_backtest: 'Old scan, backtest' };
function status() {
  if (!S) return '<div class="loading"></div><div class="loading"></div>';
  if (S.failed) return OOPS('The status');
  const next = {}; for (const [id, at] of Object.entries(S.next_runs)) { const k = id.replace(/_\d+$/, ''); if (at && (!next[k] || at < next[k])) next[k] = at; }
  const ids = [...new Set([...Object.keys(JOB), ...Object.keys(next)])].filter((k) => next[k]);
  const bad = ids.filter((k) => ['failed', 'stale'].includes(S.last_runs[k]?.status));
  const row = (k) => { const r = S.last_runs[k], wrong = bad.includes(k); return `<div class="item"><span class="grow"><b>${esc(JOB[k] || k)}</b><span class="muted s">${r ? `Ran ${when(r.started_at)}` : 'No recent run'}${next[k] ? ` · next ${when(next[k])}` : ''}</span>${wrong ? `<span class="down s">${esc((r.error || 'It stopped before the end.').slice(0, 200))}</span>` : ''}</span><b class="${wrong ? 'down' : r?.status === 'completed' ? 'up' : 'muted'}">${wrong ? 'Failed' : r?.status === 'completed' ? 'OK' : r ? 'Running' : 'Waiting'}</b></div>`; };
  return `<section><div class="big">${!S.scheduler_running ? 'Stopped' : bad.length ? `${bad.length} failed` : 'All working'}</div><p class="muted">${S.scheduler_running ? 'The daily checks run on their own.' : 'The daily checks are not running. Restart the app in Railway.'}</p></section>
    ${sec('Daily checks', '', list([...bad, ...ids.filter((k) => !bad.includes(k))].map(row).join('')))}`;
}

/* ── One stock: the same facts next to the chart on a computer and in a sheet on a phone ── */
function detail(m, t) {
  if (SOLO.includes(m)) {
    const x = call(m); if (!x?.started) return null;
    const c = CUR[m];
    return { m, t, nm: '', name: NAME[m], act: x.call, now: x.price, big: tone(x.this_year, 1), small: 'price this year', facts: [['Price now', c + n0(x.price)], m === 'gold' ? ['Price a year ago', c + n0(x.year_ago)] : ['200-day average', c + n0(x.average)], [owns(m) ? 'Sell below' : 'Buy above', limit(x).replace(/^\w+ /, '')], ['Next check', m === 'gold' ? 'Month end' : when(x.next)]] };
  }
  const d = D[m], h = d.hold?.find((x) => x.t === t), o = orders(m).find((x) => x.t === t), c = CUR[m];
  if (!h && !o) return null;
  if (h) return { m, t, nm: h.nm, name: t, h, act: h.selling ? 'Sell' : 'Hold', now: h.now, big: tone(h.g), small: 'since bought', line: h.line, hi: h.hi,
    facts: [...(h.selling && o ? [['Why', why(m, o)], ['Order', when(d.orders.opens, true)]] : []), ['Bought', `${c}${price(h.px)} <span class="muted">${day(h.d, SHORTDAY)}</span>`], ['Last close', c + price(h.now)], ...doingFacts(m, t), h.line ? ['Sell below', c + price(h.line)] : ['Rank', h.rank ? `${h.rank}, sells past ${d.limit}` : 'New'], ['Part of account', part(h.pct)], h.quiet && ['Warning', 'No trades for weeks. Check the news.']] };
  return { m, t, nm: o.nm, name: t, o, act: o.o === 'BUY' ? 'Buy' : 'Sell', now: o.px, big: o.o === 'BUY' ? part(o.pct) : 'All', small: o.o === 'BUY' ? 'of your account' : 'you own',
    facts: [['Why', why(m, o)], ['Last close', c + price(o.px)], ...doingFacts(m, t), o.o === 'BUY' && d.trail && ['Sell below', `${c}${price(o.px * (1 - d.trail))} <span class="muted">moves up with it</span>`], ['Order', when(d.orders.opens, true)]] };
}
const meter = (x) => { if (!x.line || x.hi <= x.line) return ''; const at = Math.max(0, Math.min(100, 100 * (x.now - x.line) / (x.hi - x.line))); return `<div class="meter"><i style="left:${at}%"></i></div><div class="row s ends"><b class="down">Sell below ${CUR[x.m]}${price(x.line)}</b><span class="muted end">High ${CUR[x.m]}${price(x.hi)}</span></div>`; };
function openSheet() {
  const x = detail(pick.m, pick.t); if (!x) return;
  $('#sheet').innerHTML = `<div class="grab"><div class="row"><div class="grow"><h2 id="sheet-title" class="cut">${esc(x.name)}</h2><p class="muted s cut">${full(x)}</p></div>${badge(x.act)}<button class="x" data-close aria-label="Close">${icon('cross')}</button></div></div><div class="big">${x.big}<small> ${x.small}</small></div>${meter(x)}${facts(x.facts)}`;
  if (!$('#sheet').open) $('#sheet').showModal();
}
function panel() {
  const x = pick && detail(pick.m, pick.t); if (!x) return '';
  return `<div class="row names"><h2 class="cut">${esc(x.name)}</h2><span class="muted cut">${full(x)}</span>${badge(x.act)}<button class="x end" data-shut="1" aria-label="Close the chart">${icon('cross')}</button></div><div class="row top"><p class="now grow">${x.now ? `<b>${CUR[x.m]}${price(x.now)}</b> ` : ''}<span>${x.big} <span class="muted">${x.small}</span></span></p><div class="per" role="group" aria-label="Period">${[[.25, '3M'], [1, '1Y'], [2, '2Y']].map(([v, n]) => `<button data-range="${v}" ${v === range ? 'aria-current="true"' : ''}>${n}</button>`).join('')}</div></div><div id="plot"></div>${facts(x.facts)}`;
}
/* ── The price chart (computer only): TradingView's own small library, loaded when it is first needed ── */
let library = null, plot = null, drawn = '';
const bars = {};
const loadLibrary = () => library ||= new Promise((yes, no) => { const s = document.createElement('script'); s.src = 'https://unpkg.com/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js'; s.integrity = 'sha384-OK7vELvjHdhUFi31JYioPIcRHTROLdcDa6ZsNWgvgLaKj+9JqhU0Ad8g4wz3CXjA'; s.crossOrigin = 'anonymous'; s.onload = yes; s.onerror = () => { library = null; no(new Error('chart')); }; document.head.append(s); });
async function drawPlot() {
  if (plot) { plot.remove(); plot = null; }
  const x = pick && detail(pick.m, pick.t), id = x && `${x.m}/${x.t}/${D[x.m]?.as_of || call(x.m)?.day}`; if (!x || !$('#plot')) return;
  drawn = id; $('#plot').innerHTML = '<div class="loading"></div>';
  try {
    const [r] = await Promise.all([bars[id] || fetch(`/api/market-chart/${x.m}/${encodeURIComponent(x.t)}`).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }), loadLibrary()]);
    if (drawn !== id || !$('#plot')) return;
    if (r.candles.length < 2) throw new Error('empty');
    bars[id] = r; paint(x, r.candles);
  } catch { if (drawn === id && $('#plot')) $('#plot').innerHTML = '<p class="muted gap">The chart could not load. <button class="link" data-redraw>Try again</button></p>'; }
}
function paint(x, days) {
  const last = x.now || days.at(-1)[4], box = $('#plot'), LW = window.LightweightCharts, css = getComputedStyle(document.documentElement), c = (n) => css.getPropertyValue('--' + n).trim(), small = last < 1;
  box.innerHTML = ''; if (plot) plot.remove();
  plot = LW.createChart(box, { autoSize: true, layout: { background: { color: 'transparent' }, textColor: c('muted'), fontFamily: getComputedStyle(document.body).fontFamily, fontSize: 12 }, grid: { vertLines: { visible: false }, horzLines: { color: c('sep') } },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: .12, bottom: .08 } }, timeScale: { borderVisible: false, rightOffset: 4 }, handleScroll: { mouseWheel: false }, handleScale: { mouseWheel: false }, localization: { locale: 'en-GB' } });
  const format = { type: 'price', precision: small ? 3 : last >= 1000 ? 0 : 2, minMove: small ? .001 : last >= 1000 ? 1 : .01 };
  const main = plot.addCandlestickSeries({ upColor: c('cup'), downColor: c('cdown'), wickUpColor: c('cup'), wickDownColor: c('cdown'), borderVisible: false, priceFormat: format, priceLineVisible: false });
  main.setData(days.map(([time, open, high, low, close]) => ({ time, open, high, low, close })));
  const add = (data, color, title, o = {}) => plot.addLineSeries({ color, lineWidth: 2, title, priceFormat: format, priceLineVisible: false, crosshairMarkerVisible: false, ...o }).setData(data);
  const level = (p, color, title) => main.createPriceLine({ price: p, color, lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title });
  const close = days.map((d) => d[4]), marks = [];
  if (x.h) {
    const at = days.find((d) => d[0] >= x.h.d);
    if (at) marks.push({ time: at[0], position: 'belowBar', shape: 'arrowUp', color: c('buy-text'), text: `Bought ${price(x.h.px)}` });
    if (x.line) {        // the sell line only moves up, 15% or 30% below the highest close so far
      let hi = x.h.px; const keep = x.line / x.hi, path = days.filter((d) => d[0] >= x.h.d).map((d) => { hi = Math.max(hi, d[4]); return { time: d[0], value: Math.min(hi * keep, x.line) }; });
      if (path.length) { path.at(-1).value = x.line; add(path, c('sell-text'), 'Sell below', { lineType: 1 }); }
    }
  }
  const told = x.m in D && D[x.m].orders?.date, i = told ? Math.max(1, days.findLastIndex((d) => d[0] <= told)) : days.length - 1;   // the day the order was decided
  if (x.o?.o === 'BUY') {
    if (x.o.why === 'high') level(Math.max(...close.slice(Math.max(0, i - 500), i)), c('ink'), '2-year high');
    marks.push({ time: days[i][0], position: 'aboveBar', shape: 'arrowDown', color: c('buy-text'), text: 'Buy' });
  }
  if (x.act === 'Sell' && x.m !== 'gold' && x.m !== 'btc') marks.push({ time: days[i][0], position: 'aboveBar', shape: 'arrowDown', color: c('sell-text'), text: 'Sell' });
  if (x.m === 'gold') level(call('gold').month_end, c('ink'), owns('gold') ? 'Sell below' : 'Buy above');
  if (['us', 'au', 'btc'].includes(x.m) && days.length > 200) { let sum = 0; const avg = []; close.forEach((v, i) => { sum += v - (i >= 200 ? close[i - 200] : 0); if (i >= 199) avg.push({ time: days[i][0], value: sum / 200 }); }); add(avg, c('fund'), '200-day average'); }
  main.setMarkers(marks.sort((a, b) => a.time < b.time ? -1 : 1));
  zoom(days);
}
function zoom(days) {
  const last = days.at(-1)[0], d = new Date(last + 'T00:00Z'); d.setUTCDate(d.getUTCDate() - Math.round(range * 365));
  const start = days.findIndex((x) => x[0] >= d.toISOString().slice(0, 10)), h = detail(pick.m, pick.t)?.h, at = h ? days.findIndex((x) => x[0] >= h.d) : -1;
  const i = at >= start ? Math.max(0, Math.min(start, at - 40)) : start;   // room for the word Bought
  plot.timeScale().setVisibleLogicalRange({ from: Math.max(0, i), to: days.length + 3 });
}

/* ── Drawing ── */
function body() {
  if (page === 'macro') return macro();
  if (page === 'status') return status();
  if (failed && !D) return '<div class="note" role="alert"><b>The page could not load.</b>Check your connection and try again.</div><button class="wide" data-retry>Try again</button>';
  if (!D) return '<div class="loading"></div><div class="loading"></div>';
  if (page === 'backtest') return backtest();
  if (page === 'faq') return faq();
  const quiet = page === 'signal' && [D.th.started && !D.th.discord && 'the Thai orders', N && !N.failed && !N.discord && 'the news'].filter(Boolean);
  const left = page === 'portfolio' ? portfolio() : thai() + ['us', 'au'].filter(ordered).map(stockSection).join('') + others() + (quiet.length ? `<p class="muted s hint">Discord is not connected for ${quiet.join(' and ')}.</p>` : '');
  return left + (desk() ? '' : '<p class="muted s hint">Practice money. No real orders are placed.</p>');
}
const tabs = () => PAGES.map((p) => `<button data-page="${p}" ${p === page ? 'aria-current="page"' : ''}>${icon(p)}<span>${TITLE[p]}</span></button>`).join('');
function menu() {
  const slim = store('bs_slim') === '1', result = (m) => SOLO.includes(m) ? call(m)?.follow ?? (N?.markets ? 0 : null) : D?.[m] && (D[m].curve?.at(-1)?.[1] ?? 0);
  document.body.classList.toggle('slim', slim);
  const links = MARKETS.map((m) => { const r = result(m); return `<button data-market="${m}" aria-label="${NAME[m]}" ${m === market && !PLAIN.includes(page) ? 'aria-current="true"' : ''}><b>${SHORT[m]}</b><span>${NAME[m]}</span>${r == null ? '' : `<em>${tone(r, 1)}</em>`}</button>`; }).join('');
  $('#side').innerHTML = `<div class="brand">${LOGO}<span>Breakout Signal</span><button data-slim="1" aria-label="${slim ? 'Show' : 'Hide'} the menu names">${icon('side')}</button></div><nav aria-label="Main">${tabs()}</nav><p class="muted">Markets</p><nav class="lands" aria-label="Markets">${links}</nav>${bell()}${help()}${flip()}`;
}
function draw(fresh) {
  const f = document.activeElement, back = ['market', 'page', 'open', 'done', 'range', 'flip', 'slim', 'bell'].map((k) => f?.dataset?.[k] && `${f.closest('aside') ? 'aside ' : f.closest('#pane') ? '#pane ' : f.closest('.dock') ? '.dock ' : 'main '}[data-${k}="${CSS.escape(f.dataset[k])}"]${f.dataset.t ? `[data-t="${CSS.escape(f.dataset.t)}"]` : ''}`).find(Boolean);
  if (pick && (!wide() || !D || !['signal', 'portfolio'].includes(page) || !detail(pick.m, pick.t))) pick = null;
  document.body.classList.toggle('open', !!pick); menu();
  const dock = $('#dock');   // built once, so the pills slide
  if (!dock.firstChild) dock.innerHTML = `${seg().replace('class="seg"', 'class="seg glass"')}<div class="tabs">${tabs()}</div>`;
  const [pill, bar] = dock.children; pill.hidden = PLAIN.includes(page) || !D;
  pill.style.setProperty('--i', MARKETS.indexOf(market)); bar.classList.toggle('none', !PAGES.includes(page)); bar.style.setProperty('--i', Math.max(0, PAGES.indexOf(page)));
  dock.querySelectorAll('button').forEach((b) => (b.dataset.page || b.dataset.market) === (b.dataset.page ? page : market) ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  const app = $('#app'); app.className = PLAIN.includes(page) ? '' : 'pill';
  app.innerHTML = head() + body();
  $('#pane').hidden = !pick; $('#pane').innerHTML = pick ? panel() : '';
  if ($('#plot')) drawPlot(); else if (plot) { plot.remove(); plot = null; }
  const to = back && $(back) || fresh && $('main h1'); if (to) { if (to.matches('h1')) to.tabIndex = -1; to.focus({ preventScroll: true }); }
  if (fresh) { scrollTo(0, 0); app.scrollTop = 0; $('#pane').scrollTop = 0; }
}
function go(p, m = market) { const to = PLAIN.includes(p) ? p : `${p}-${m}`; if (location.hash !== '#' + to) location.hash = to; else draw(true); }
addEventListener('hashchange', () => { where(); pick = null; if ($('#sheet').open) $('#sheet').close(); draw(true); loadPage(); });

/* ── Events ── */
addEventListener('click', (e) => {
  if (e.target === $('#sheet')) return $('#sheet').close();
  const c = e.target.closest('[data-land]'); if (c) { land = c.dataset.land; draw(); return; }
  const b = e.target.closest('button'); if (!b) return; const d = b.dataset;
  if (d.flip) flipTheme();
  else if (d.bell) bellSheet();
  else if (d.page) go(d.page, d.market);
  else if (d.market) go(PLAIN.includes(page) ? 'portfolio' : page, d.market);
  else if (d.slim) { store('bs_slim', store('bs_slim') === '1' ? '0' : '1'); draw(); }
  else if (d.shut) shut();
  else if (d.open) { pick = { m: d.open, t: d.t }; if (wide()) draw(); else openSheet(); }
  else if (d.range) { range = +d.range; document.querySelectorAll('[data-range]').forEach((x) => +x.dataset.range === range ? x.setAttribute('aria-current', 'true') : x.removeAttribute('aria-current')); if (plot && bars[drawn]) zoom(bars[drawn].candles); }
  else if (d.all) { const at = [...b.parentNode.children].indexOf(b); all.add(d.all); draw(); const next = [...document.querySelectorAll('main .list')].at(-1)?.children[at]; if (next) { next.tabIndex = -1; next.focus({ preventScroll: true }); } }
  else if ('sure' in d) { go('faq'); setTimeout(() => { const q = $('#sure'); if (q) { q.open = true; q.scrollIntoView({ block: 'center' }); } }, 60); }
  else if ('close' in d) $('#sheet').close();
  else if ('again' in d) { G = W = S = null; draw(); loadPage(); }
  else if ('redraw' in d) drawPlot();
  else if ('retry' in d) { failed = false; draw(); load(); }
});
function shut() { const { m, t } = pick; pick = null; draw(); $(`main [data-open="${m}"][data-t="${CSS.escape(t)}"]`)?.focus({ preventScroll: true }); }
addEventListener('keydown', (e) => { if (e.key === 'Escape' && pick && wide() && !sheet.open) shut(); });
addEventListener('change', (e) => { if (e.target.dataset?.want) return choose(); const k = e.target.dataset?.done; if (!k) return; e.target.checked ? done.add(k) : done.delete(k); store('bs_done', JSON.stringify([...done].slice(-200))); });
let from = null; const sheet = $('#sheet');   // pull the top of the sheet down to close it
sheet.addEventListener('pointerdown', (e) => { if (e.target.closest('.grab') && !e.target.closest('button')) { from = e.clientY; sheet.setPointerCapture(e.pointerId); } });
sheet.addEventListener('pointermove', (e) => { if (from !== null) sheet.style.transform = `translateY(${Math.max(0, e.clientY - from)}px)`; });
for (const ev of ['pointerup', 'pointercancel']) sheet.addEventListener(ev, (e) => { if (from === null) return; const far = ev === 'pointerup' && e.clientY - from > 100; from = null; sheet.style.transform = ''; if (far) sheet.close(); });
for (const ev of ['pointermove', 'pointerdown', 'pointerleave']) addEventListener(ev, (e) => {
  const c = e.target.closest?.('[data-chart]');
  document.querySelectorAll('.tip').forEach((t) => { t.style.visibility = 'hidden'; }); document.querySelectorAll('.cur').forEach((t) => t.setAttribute('visibility', 'hidden'));
  if (!c) return;
  const p = R[market].ten, w = +c.dataset.w, left = +c.dataset.left, box = c.querySelector('svg').getBoundingClientRect();
  const i = Math.max(0, Math.min(p.length - 1, Math.round(((e.clientX - box.left) / box.width * w - left) / (w - left - 5) * (p.length - 1)))), x = left + (w - left - 5) * i / (p.length - 1), cur = c.querySelector('.cur'), tip = c.querySelector('.tip'), f = (v) => v.toFixed(2) + '×';
  cur.setAttribute('x1', x); cur.setAttribute('x2', x); cur.setAttribute('visibility', 'visible');
  tip.textContent = `${day(p[i][0])}: ${f(p[i][1])}, ${SOLO.includes(market) ? 'buy and keep' : 'market'} ${f(p[i][2])}`; tip.style.visibility = 'visible'; tip.style.left = Math.max(0, Math.min(box.width - tip.offsetWidth, x / w * box.width - tip.offsetWidth / 2)) + 'px';
}, true);
let size = innerWidth; addEventListener('resize', () => { if (innerWidth !== size) { size = innerWidth; if (wide() && sheet.open) sheet.close(); draw(); } });
addEventListener('theme', () => { document.querySelectorAll('.flip').forEach((b) => { b.outerHTML = flip(); }); if (plot) drawPlot(); });

/* ── Notifications: the bell, for this device only ── */
const canPush = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
const apple = () => /iPhone|iPad/.test(navigator.userAgent) || (navigator.maxTouchPoints > 1 && /Macintosh/.test(navigator.userAgent));
const post = async (url, data) => { const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }); if (!r.ok) throw new Error(r.status); return r.json(); };
const myDevice = async () => (await navigator.serviceWorker.getRegistration('/'))?.pushManager.getSubscription();
function setBell(want) { B.want = want; const on = want.length > 0; document.querySelectorAll('.bell').forEach((b) => { b.toggleAttribute('data-on', on); b.ariaLabel = `Notifications: ${on ? 'on' : 'off'}`; b.querySelector('em').textContent = on ? 'On' : 'Off'; }); }
function bellSheet(problem = '') {
  const blocked = canPush() && Notification.permission === 'denied', off = blocked || !canPush();
  const rows = [['th', 'Orders, and again at 09:45'], ['us', 'The monthly list'], ['au', 'The monthly list and sells'], ['gold', 'When the call changes'], ['btc', 'When the call changes']];
  const help = blocked ? '<p><b>Notifications are blocked for this site.</b></p><p class="muted">Allow them in the settings of your phone or browser, then open this page again.</p>'
    : canPush() ? '<p class="muted s">Only for this device. No message means nothing to do.</p>'
    : apple() ? `<p><b>On iPhone and iPad, first put this site on your Home Screen</b></p><ol class="steps">${['Open this page in Safari', 'Tap Share, then Add to Home Screen', 'Open Breakout Signal from the Home Screen and tap the bell'].map((x) => `<li>${x}</li>`).join('')}</ol>`
    : '<p><b>This browser can\'t show notifications.</b></p><p class="muted">Try Chrome, Edge, Firefox or Safari.</p>';
  $('#sheet').innerHTML = `<div class="grab"><div class="row"><h2 id="sheet-title" class="grow">Notifications</h2><button class="x" data-close aria-label="Close">${icon('cross')}</button></div></div><div class="card list wants">${rows.map(([k, b]) => `<label class="item"><span class="grow"><b>${NAME[k]}</b><span class="muted s">${b}</span></span><input type="checkbox" role="switch" class="switch" data-want="${k}" ${B.want.includes(k) ? 'checked' : ''} ${off ? 'disabled' : ''}></label>`).join('')}</div><div class="ask">${problem ? `<p class="down" role="alert">${problem}</p>` : ''}${help}</div>`;
  if (!$('#sheet').open) $('#sheet').showModal();
}
let saving = Promise.resolve();
async function choose() {
  const allowed = await Notification.requestPermission();      // first, while the tap still counts. It asks only once
  if (allowed !== 'granted') return bellSheet(allowed === 'denied' ? '' : 'Not allowed yet. Switch it on again and choose Allow.');
  saving = saving.then(saveBell).catch(() => bellSheet('Could not save your choice. Try again in a minute.'));      // one at a time, so the last switch wins
}
async function saveBell() {
  const want = [...document.querySelectorAll('[data-want]:checked')].map((x) => x.dataset.want);
  if (!$('[data-want]') || want.join() === B.want.join()) return;
  let sub = await myDevice();
  if (!want.length) {
    if (sub) { const { endpoint } = sub; await sub.unsubscribe(); post('/api/push/off', { endpoint }).catch(() => {}); }      // the server also drops it after the next message
    return setBell([]);
  }
  const fresh = !sub || !B.want.length;
  if (fresh) {
    await sub?.unsubscribe();
    await navigator.serviceWorker.register('/sw.js'); const reg = await navigator.serviceWorker.ready;
    const { key } = await fetch('/api/push/key').then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: Uint8Array.from(atob(key.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0)) });
  }
  try { setBell((await post('/api/push/on', { ...sub.toJSON(), want })).want); } catch (e) { if (fresh) await sub.unsubscribe(); throw e; }
}
async function checkBell() {      // what this device has on: the server knows
  if (!canPush() || Notification.permission !== 'granted') return;
  const sub = await myDevice().catch(() => null); if (!sub) return;
  saving = saving.then(async () => { setBell((await post('/api/push/on', sub)).want); if ($('[data-want]')) bellSheet(); }).catch(() => {});
}
navigator.serviceWorker?.addEventListener('message', (e) => { if (!e.data?.go) return; if (sheet.open) sheet.close(); const { hash } = new URL(e.data.go); if (location.hash === hash) draw(true); else location.hash = hash; load(); loadNews(); });

async function get(url) { try { const r = await fetch(url); if (!r.ok) throw new Error(r.status); return await r.json(); } catch { return { failed: true }; } }
let missed = false;
sheet.addEventListener('close', () => { if (missed) redraw(); });   // data that came while a stock was open
const redraw = () => { missed = sheet.open; if ((D || PLAIN.includes(page)) && !sheet.open && !(page === 'faq' && $('.qa'))) draw(); else menu(); };   // the FAQ needs no data, and a redraw would close its answers
async function load() { const got = await get('/api/markets'); failed = !!got.failed; if (failed && D) return; if (failed) return draw(); const same = pick && JSON.stringify(got) === JSON.stringify(D); D = got; if (!same) redraw(); STOCKS.filter((m) => D[m].hold?.length || orders(m).length).forEach(loadMoves); }
async function loadMoves(m) { const got = await get(`/api/market-moves/${m}`); const same = pick && JSON.stringify(got) === JSON.stringify(Q[m]); if (!got.failed || !Q[m]) Q[m] = got; if (!same && (page === 'portfolio' || page === 'signal')) redraw(); }   // the same again: an open chart keeps its place
// The rest comes on its own, so a problem there never hides the Thai orders.
async function loadNews() { const got = await get('/api/news'), same = pick && JSON.stringify(got) === JSON.stringify(N); if (!got.failed || !N) N = got; if (!same) redraw(); }
async function loadLog() {        // one market at a time, so rare gold calls are never pushed out by many stock orders
  if (page !== 'backtest') return; const m = market, got = await get(`/api/signal-log?market=${m}&limit=500`);
  if (m !== market) return; if (!got.failed || L?.of !== m) L = { ...got, of: m }; if (page === 'backtest') redraw();
}
async function loadResults() { const got = await get('/static/markets-results.json'); if (got.failed) return void setTimeout(loadResults, 5000); R = got; if (page === 'backtest') redraw(); }
async function loadPage() {       // what only one page needs
  if (page === 'macro') { const [g, w] = await Promise.all([get('/api/macro'), W && !W.failed ? W : get('/static/world.json')]); W = w; if (g.indices?.length || !G?.indices?.length) G = g; if (page === 'macro') redraw(); }
  else if (page === 'status') { S = await get('/api/system?limit=200'); if (page === 'status') redraw(); }
  else loadLog();
}
draw(); load(); loadNews(); loadPage(); loadResults(); checkBell();
const again = () => { if (!document.hidden && !sheet.open) { load(); loadNews(); if (page !== 'backtest') loadPage(); } };
document.addEventListener('visibilitychange', again); setInterval(again, 3e5);   // every 5 minutes, so a page left open shows tonight's orders
