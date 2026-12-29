/* bs-views.jsx — Terminal-style views. Data via props; helpers from window.BS.
 * Exports: Topbar, NavRail, ChartWorkspace, RightPanel, BacktestView,
 * PortfolioView, JobsView, HelpDrawer, RunModal. */
const { fmt0, fmt1, fmt2, fmtDatetime, tickerText, CC, CRIT_COLOR } = window.BS;

/* one shared grid so columns line up across every tab: Symbol | Level | Last | RVol | RSM | STR */
const GRID = '1fr 56px 58px 42px 30px 44px';
const HILITE = { Prime: 1, RVOL: 1 };   // criteria that tint signal rows (Alerts/EOD)
/* shared column widths for the two portfolio tables so they align */
const PF_COLS = (
  <colgroup>
    <col style={{ width: '9%' }} /><col style={{ width: '13%' }} /><col style={{ width: '12%' }} /><col style={{ width: '11%' }} />
    <col style={{ width: '12%' }} /><col style={{ width: '12%' }} /><col style={{ width: '19%' }} /><col style={{ width: '12%' }} />
  </colgroup>
);

const keyOf = (s) => tickerText(s);

/* ═══════════════════════ TOPBAR + NAV RAIL ═══════════════════════ */
function LogoMark({ size = 22 }) {
  return (
    <svg className="tb-mark" viewBox="0 0 28 28" width={size} height={size} fill="none" aria-hidden="true"
      stroke="#1848c8" strokeLinecap="round" strokeLinejoin="round">
      {/* dashed resistance line being broken */}
      <line x1="3.5" y1="16" x2="24.5" y2="16" strokeWidth="1.7" strokeDasharray="2 2.6" opacity="0.5" />
      {/* upward breakout arrow punching through */}
      <path d="M14 24 L14 6.5" strokeWidth="2.6" />
      <path d="M8 12 L14 5.5 L20 12" strokeWidth="2.6" />
    </svg>
  );
}

function Topbar({ schedulerRunning, date, onRefresh, refreshing, onHelp }) {
  return (
    <div className="tb">
      <a className="tb-logo" href="/" style={{ textDecoration: 'none' }} title="Back to the three markets"><LogoMark /> Breakout Signal</a>
      <div className="tb-r">
        <span className={`tb-dot ${schedulerRunning ? '' : 'off'}`}></span>
        <span>{schedulerRunning ? 'Scheduler running' : 'Scheduler stopped'}</span>
        <span className="tb-sep">·</span>
        <span className="mono">{date}</span>
        <button className={`tb-btn ${refreshing ? 'spin' : ''}`} onClick={onRefresh}><span className="ri">↻</span> Refresh</button>
        <button className="tb-btn tb-help" onClick={onHelp}>FAQ</button>
      </div>
    </div>
  );
}

/* Four strategies. Breakout has several pages, shown as tabs above the page. */
const BREAKOUT_PAGES = [['chart', 'Chart'], ['screener', 'Sector'], ['portfolio', 'Paper trades'], ['backtest', 'Backtest']];
const STRATEGIES = [['breakout', 'TH', 'Breakout'], ['dividend', 'TH', 'Dividend'], ['strong', 'TH', 'Strong 10'], ['us', 'US', 'Top 20']];

function NavRail({ active, onNav, jobs }) {
  const dotCls = (s) => s === 'running' ? 'rn' : (s === 'failed' || s === 'stale') ? 'fl' : s === 'completed' ? 'ok' : 'ny';
  const item = ([id, market, label]) =>
    <div key={id} className={`nr-i ${active === id ? 'act' : ''}`} onClick={() => onNav(id)}>
      {market && <span className="nr-mk">{market}</span>}
      <span className="nr-lb">{label}</span>
    </div>;
  return (
    <div className="nr">
      {STRATEGIES.map(item)}
      <div className="nr-spacer"></div>
      {item(['macro', null, 'Macro'])}
      {item(['jobs', null, 'Jobs'])}
      {(jobs || []).map((j, i) =>
        <div key={i} className="nr-job" title={`${j.label}: ${j.status}`}>
          <span className={`nr-job-dot ${dotCls(j.status)}`}></span>
        </div>)}
      <div style={{ height: 10 }}></div>
    </div>
  );
}

function BreakoutTabs({ tab, onTab }) {
  return (
    <div className="br-tabs">
      {BREAKOUT_PAGES.map(([id, label]) =>
        <button key={id} className={`br-tab ${tab === id ? 'on' : ''}`} onClick={() => onTab(id)}>{label}</button>)}
    </div>
  );
}

/* ═══════════════════════ RIGHT PANEL (tabbed lists) ═══════════════════════ */
/* derive criteria for a broken-out watchlist row (no criteria field on the item) */
function classify(s) {
  if ((s.stretch || 0) > 4) return 'STR';
  if (s.rvol >= 2 && s.rsm >= 80) return 'Prime';
  if (s.rvol >= 2) return 'RVOL';
  if (s.rsm >= 80) return 'RSM';
  return 'SMA50';
}

/* shared list row — Symbol | Level | Last | RVol | RSM | STR.
 * badgeCrit = criteria chip to show (or null); tintCrit = criteria to tint the row by (or null). */
function Row({ s, selected, onSelect, lvl, rvol, badgeCrit, tintCrit, fk }) {
  const str = s.stretch ?? null;
  const cc = tintCrit ? CRIT_COLOR[tintCrit] : null;
  const style = { gridTemplateColumns: GRID };
  if (cc) { style.background = cc + (selected ? '3a' : '20'); style.boxShadow = `inset 3px 0 0 ${cc}`; }
  else if (selected) { style.background = 'var(--blue-soft)'; style.boxShadow = 'inset 3px 0 0 var(--blue)'; }
  return (
    <button className={`wl-row ${selected ? 'sel' : ''} ${fk ? 'fk' : ''}`} style={style} onClick={() => onSelect(s)}>
      <span className={`wl-tk ${fk ? 'red' : ''}`}>{tickerText(s)}{badgeCrit && <span className={`bg ${CC[badgeCrit] || ''}`}>{badgeCrit}</span>}</span>
      <span className="wl-px mono b">{lvl != null ? fmt2(lvl) : '—'}</span>
      <span className="wl-px mono">{fmt2(s.close)}</span>
      <span className={`wl-rsm mono ${rvol >= 2 ? 'g' : 'dm'}`}>{rvol != null ? fmt1(rvol) + '×' : '—'}</span>
      <span className={`wl-rsm mono ${s.rsm >= 80 ? 'g' : 'dm'}`}>{s.rsm != null ? fmt0(s.rsm) : '—'}</span>
      <span className={`wl-rsm mono ${(str || 0) > 4 ? 'r' : 'dm'}`}>{str != null ? fmt1(str) + '×' : '—'}</span>
    </button>
  );
}

/* watchlist: criteria derived (no field on the item) + tint only when it broke */
function WatchRow({ s, selected, onSelect }) {
  const crit = s.broke ? (s.criteria || classify(s)) : null;
  return <Row s={s} selected={selected} onSelect={onSelect}
    lvl={s.levels?.[0]?.level ?? s.level ?? null} rvol={s.rvol ?? null}
    badgeCrit={crit} tintCrit={crit} />;
}

/* signals (alerts/eod/fakeouts): show criteria chip always, tint only Prime/RVOL */
function SignalRow({ s, selected, onSelect, fk }) {
  const crit = s.criteria || s.filter_type;
  return <Row s={s} selected={selected} onSelect={onSelect}
    lvl={s.level ?? s.bp ?? null} rvol={s.proj_rvol_now ?? s.proj_rvol ?? s.rvol ?? null}
    badgeCrit={crit} tintCrit={!fk && HILITE[crit] ? crit : null} fk={fk} />;
}

function RightPanel({ selected, onSelect, watchlist, intraday, fakeouts, eod }) {
  const [tab, setTab] = React.useState('watch');
  const items = watchlist?.items || [];
  const wlGroups = watchlist?.groups || {};
  const GROUP_ORDER = ['> MA10', '> MA20', '> MA50', 'Other'];
  const tagCls = (g) => g.includes('10') ? 'g10' : g.includes('20') ? 'g20' : g.includes('50') ? 'g50' : 'go';
  const copyStr = watchlist?.copy_str || '';
  const counts = { watch: items.length, alerts: (intraday || []).length, fk: (fakeouts || []).length, eod: (eod || []).length };
  const selKey = selected ? keyOf(selected) : null;
  const [copied, setCopied] = React.useState(false);
  const copyWL = () => { navigator.clipboard?.writeText(copyStr).catch(() => {}); setCopied(true); setTimeout(() => setCopied(false), 1500); };

  const TABS = [
    { id: 'watch', label: 'Watchlist' },
    { id: 'alerts', label: 'Alerts' },
    { id: 'fk', label: 'Fakeouts' },
    { id: 'eod', label: 'EOD' },
  ];

  return (
    <div className="rp">
      <div className="rp-tabs">
        {TABS.map(t =>
          <button key={t.id} className={`rp-tab ${tab === t.id ? 'on' : ''}`} onClick={() => setTab(t.id)}>
            {t.label}<span className="rp-ct">{counts[t.id]}</span>
          </button>)}
      </div>

      <div className="rp-colhead" style={{ gridTemplateColumns: GRID }}>
        <span>Symbol</span><span className="r">Level</span><span className="r">Last</span><span className="r">RVol</span><span className="r">RSM</span><span className="r">STR</span>
      </div>

      <div className="rp-scroll">
        {tab === 'watch' && items.length === 0 && <div className="rp-empty">No watchlist</div>}
        {tab === 'watch' && GROUP_ORDER.map(g => {
          const rows = wlGroups[g] || [];
          if (!rows.length) return null;
          return (
            <React.Fragment key={g}>
              <div className="wl-grp"><span className={`lbl ${tagCls(g)}`}>{g}</span><span className="c">{rows.length}</span></div>
              {rows.map((s, i) => <WatchRow key={g + i} s={s} selected={selKey === keyOf(s)} onSelect={onSelect} />)}
            </React.Fragment>
          );
        })}
        {tab === 'alerts' && (intraday || []).map((s, i) => <SignalRow key={i} s={s} selected={selKey === keyOf(s)} onSelect={onSelect} />)}
        {tab === 'alerts' && (intraday || []).length === 0 && <div className="rp-empty">No intraday alerts</div>}
        {tab === 'fk' && (fakeouts || []).map((s, i) => <SignalRow key={i} s={s} selected={selKey === keyOf(s)} onSelect={onSelect} fk />)}
        {tab === 'fk' && (fakeouts || []).length === 0 && <div className="rp-empty">No fakeouts today</div>}
        {tab === 'eod' && (eod || []).map((s, i) => <SignalRow key={i} s={s} selected={selKey === keyOf(s)} onSelect={onSelect} />)}
        {tab === 'eod' && (eod || []).length === 0 && <div className="rp-empty">No EOD signals</div>}
      </div>

      {tab === 'watch' &&
        <div className="rp-foot">
          <span className="rp-foot-lbl mono">TradingView import</span>
          <button className="rp-copy" onClick={copyWL}>{copied ? 'Copied!' : `Copy ${items.length}`}</button>
        </div>}
    </div>
  );
}

/* ═══════════════════════ CHART WORKSPACE (Chart tab) ═══════════════════════ */
function ChartWorkspace({ selected, onSelect, watchlist, intraday, fakeouts, eod }) {
  return (
    <div className="ws">
      <div className="ws-chart"><window.ChartPanel item={selected} /></div>
      <div className="ws-side">
        <RightPanel selected={selected} onSelect={onSelect}
          watchlist={watchlist} intraday={intraday} fakeouts={fakeouts} eod={eod} />
      </div>
    </div>
  );
}

/* ═══════════════════════ BACKTEST ═══════════════════════ */
function BacktestView({ backtest, onSelect }) {
  const [sort, setSort] = React.useState('pnl_pct');
  const [dir, setDir] = React.useState(-1);
  if (!backtest && backtest !== false) return <div className="page"><div className="loading">Loading backtest…</div></div>;
  if (backtest === false) return <div className="page"><div className="loading">Failed to load backtest.</div></div>;

  const live = backtest.live;
  const day = (iso) => new Date(iso + 'T00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  const head = (
    <div className="page-head">
      <div><h1 className="page-t">Backtest</h1><p className="page-sub">{live ? `The paper-trading rules, day by day · ${day(live.from)} to ${day(live.to)} · ${live.overall.n_stocks} stocks tested` : 'The paper-trading rules, day by day'}</p></div>
    </div>
  );
  if (!live) return (
    <div className="page">{head}
      <div className="mt-card" style={{ padding: '44px 20px', textAlign: 'center', color: 'var(--mut)', fontSize: 13.5 }}>
        No result yet. It is made on weekdays at 17:40.
      </div>
    </div>
  );

  const o = live.overall;
  const pct = (v, d = 1) => v == null ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(d)}%`;
  const color = (v) => v >= 0 ? 'var(--green)' : 'var(--red)';
  const SC = [
    ['Account result', pct(o.pnl_pct), color(o.pnl_pct)], ['SET index', pct(o.set_pct), color(o.set_pct)], ['Biggest fall', pct(o.worst_drop), 'var(--red)'],
    ['Closed trades', fmt0(o.n_trades), 'var(--navy)'], ['Win rate', fmt1(o.wr) + '%', 'var(--navy)'],
    ['Avg win / loss', `${pct(o.avg_win, 0)} / ${pct(o.avg_loss, 0)}`, 'var(--navy)'],
  ];
  const rows = [...live.rows].sort((a, b) => sort === 'ticker' ? dir * (a.ticker < b.ticker ? -1 : 1) : dir * ((a[sort] ?? -1) - (b[sort] ?? -1)));
  const onSort = (k, defDir = -1) => sort === k ? setDir(d => -d) : (setSort(k), setDir(defDir));
  const arrow = (k) => sort === k ? dir < 0 ? ' ▼' : ' ▲' : '';
  return (
    <div className="page">{head}
      <div className="sc-row" style={{ gridTemplateColumns: 'repeat(6,1fr)' }}>
        {SC.map(([l, v, c]) => <div key={l} className="sc"><div className="sc-v mono" style={{ color: c }}>{v}</div><div className="sc-l">{l}</div></div>)}
      </div>
      <div className="mt-card">
        <div className="card-head"><span className="card-head-t">By stock</span><span className="card-head-c">after fees · result is % of the whole account</span></div>
        <table className="mt">
          <thead><tr>
            <th className="sortable" onClick={() => onSort('ticker', 1)}>Ticker{arrow('ticker')}</th>
            <th className="r sortable" onClick={() => onSort('trades')}>Closed trades{arrow('trades')}</th>
            <th className="r sortable" onClick={() => onSort('wr')}>Win %{arrow('wr')}</th>
            <th className="r">Avg win</th><th className="r">Avg loss</th>
            <th className="r sortable" onClick={() => onSort('pnl_pct')}>Result{arrow('pnl_pct')}</th>
          </tr></thead>
          <tbody>
            {rows.length === 0 && <tr><td colSpan="6" style={{ textAlign: 'center', color: 'var(--mut3)', padding: 22 }}>No trades in this period</td></tr>}
            {rows.map(r =>
              <tr key={r.ticker}>
                <td><button className="mt-tk" onClick={() => onSelect && onSelect(r)}>{r.ticker}</button>{r.open > 0 && <span style={{ color: 'var(--mut)', fontSize: 12, marginLeft: 8 }}>holding</span>}</td>
                <td className="r mono dm">{r.trades}</td>
                <td className="r mono dm">{r.wr == null ? '—' : fmt1(r.wr) + '%'}</td>
                <td className="r mono dm">{pct(r.avg_win)}</td>
                <td className="r mono dm">{pct(r.avg_loss)}</td>
                <td className="r mono"><span className={r.pnl_pct >= 0 ? 'g' : 'r'}>{pct(r.pnl_pct, 2)}</span></td>
              </tr>)}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ═══════════════════════ PORTFOLIO ═══════════════════════ */
function PortfolioView({ portfolio, onSelect }) {
  if (!portfolio) return <div className="page"><div className="loading">Loading portfolio…</div></div>;
  if (portfolio === false) return <div className="page"><div className="loading">Failed to load portfolio.</div></div>;

  const { summary = {}, open = [], closed = [] } = portfolio;
  const sign = (v) => (v ?? 0) >= 0 ? '+' : '−';
  const pnlCls = (v) => (v ?? 0) >= 0 ? 'g' : 'r';
  const fmtDate = (iso) => { if (!iso) return '—'; try { return new Date(iso).toLocaleDateString('en-GB', { day: '2-digit', month: 'short' }); } catch { return iso; } };

  const invested = open.reduce((s, p) => s + (p.current_close ?? p.entry_price) * (p.shares_remaining || 0), 0);
  const cash = summary.available ?? 0;
  const equity = summary.equity ?? (cash + invested);
  const exposure = equity > 0 ? invested / equity * 100 : 0;
  const winners = open.filter(p => (p.unrealized_pnl ?? 0) > 0).length;
  const closedWins = closed.filter(c => (c.total_pnl ?? 0) > 0).length;

  const SC = [
    { l: 'Equity', v: `฿${fmt0(equity)}`, c: 'var(--navy)' },
    { l: 'Cash', v: `฿${fmt0(cash)}`, c: 'var(--navy)', s: 'available to trade' },
    { l: 'Realized', v: `${sign(summary.realized_pnl)}฿${fmt0(Math.abs(summary.realized_pnl || 0))}`, c: (summary.realized_pnl ?? 0) >= 0 ? 'var(--green)' : 'var(--red)', s: 'closed P&L' },
    { l: 'Realized %', v: `${(summary.realized_pct ?? 0) >= 0 ? '+' : ''}${fmt2(summary.realized_pct)}%`, c: (summary.realized_pct ?? 0) >= 0 ? 'var(--green)' : 'var(--red)', s: 'of capital' },
    { l: 'Exposure', v: `${fmt0(exposure)}%`, c: 'var(--navy)', s: `฿${fmt0(invested)} deployed` },
  ];

  const stageOf = (p) => p.tp2_hit ? 'tp2' : p.tp1_hit ? 'tp1' : p.be_activated ? 'be' : 'open';
  const stageTxt = { tp2: 'TP2', tp1: 'TP1', be: 'BE', open: 'OPEN' };

  return (
    <div className="page">
      <div className="page-head">
        <div><h1 className="page-t">Breakout</h1><p className="page-sub">{open.length} open · {winners} in profit · ฿{fmt0(summary.available)} cash available</p></div>
        <div className="pf-winrate"><span className="k">Win rate</span><span className={`v mono ${(summary.win_rate ?? 0) >= 50 ? 'g' : 'r'}`}>{fmt0(summary.win_rate)}%</span></div>
      </div>

      <div className="sc-row" style={{ gridTemplateColumns: 'repeat(5,1fr)' }}>
        {SC.map((s, i) => <div key={i} className="sc"><div className="sc-v mono" style={{ color: s.c }}>{s.v ?? '—'}</div><div className="sc-l">{s.l}</div>{s.s && <div className="sc-s">{s.s}</div>}</div>)}
      </div>

      <div className="mt-card" style={{ marginBottom: 14 }}>
        <div className="card-head"><span className="card-head-t">Open Positions</span><span className="card-head-c">value ฿{fmt0(invested)}</span></div>
        <table className="mt" style={{ tableLayout: 'fixed' }}>
          {PF_COLS}
          <thead><tr>
            <th>Date</th><th>Ticker</th><th>Setup</th><th className="r">Shares</th>
            <th className="r">Entry</th><th className="r">Last</th><th className="r">P/L</th><th className="r">Status</th>
          </tr></thead>
          <tbody>
            {open.length === 0 && <tr><td colSpan="8" style={{ textAlign: 'center', color: 'var(--mut3)', padding: 22 }}>No open positions</td></tr>}
            {open.map((p, i) => {
              const up = (p.current_close ?? p.entry_price) >= p.entry_price;
              const upnl = p.unrealized_pnl ?? 0;
              const cost = (p.entry_price || 0) * (p.shares || 0);
              const upct = cost ? upnl / cost * 100 : 0;
              const stg = stageOf(p);
              return (
                <tr key={i}>
                  <td className="mono dm">{fmtDate(p.entry_date)}</td>
                  <td><button className="mt-tk" onClick={() => onSelect && onSelect(p)}>{tickerText(p)}</button></td>
                  <td>{p.criteria && <span className={`bg ${CC[p.criteria] || ''}`}>{p.criteria}</span>}</td>
                  <td className="r mono dm">{fmt0(p.shares_remaining)}</td>
                  <td className="r mono" style={{ color: 'var(--ink)' }}>{fmt2(p.entry_price)}</td>
                  <td className="r mono"><span className={up ? 'g' : 'r'}>{fmt2(p.current_close)}</span></td>
                  <td className="r mono"><span className={pnlCls(upnl)}>{sign(upnl)}฿{fmt0(Math.abs(upnl))} <span className="pf-pct">({upct >= 0 ? '+' : ''}{fmt1(upct)}%)</span></span></td>
                  <td className="r"><span className={`pf-stage ${stg}`}>{stageTxt[stg]}</span></td>
                </tr>);
            })}
          </tbody>
        </table>
      </div>

      <div className="mt-card">
        <div className="card-head"><span className="card-head-t">Closed</span><span className="card-head-c">{closedWins}/{closed.length} wins</span></div>
        <table className="mt" style={{ tableLayout: 'fixed' }}>
          {PF_COLS}
          <thead><tr>
            <th>Date</th><th>Ticker</th><th>Setup</th><th className="r">Shares</th>
            <th className="r">Entry</th><th className="r">Exit</th><th className="r">P/L</th><th className="r">Status</th>
          </tr></thead>
          <tbody>
            {closed.length === 0 && <tr><td colSpan="8" style={{ textAlign: 'center', color: 'var(--mut3)', padding: 22 }}>No closed trades yet</td></tr>}
            {closed.map((t, i) => {
              const win = (t.total_pnl ?? 0) > 0;
              const cCost = (t.entry_price || 0) * (t.shares || 0);
              const cPct = cCost ? (t.total_pnl || 0) / cCost * 100 : 0;
              return (
                <tr key={i}>
                  <td className="mono dm">{fmtDate(t.exit_date)}</td>
                  <td><button className="mt-tk" onClick={() => onSelect && onSelect(t)}>{tickerText(t)}</button></td>
                  <td>{t.criteria && <span className={`bg ${CC[t.criteria] || ''}`}>{t.criteria}</span>}</td>
                  <td className="r mono dm">{fmt0(t.shares)}</td>
                  <td className="r mono" style={{ color: 'var(--ink)' }}>{fmt2(t.entry_price)}</td>
                  <td className="r mono"><span className={t.exit_price >= t.entry_price ? 'g' : 'r'}>{fmt2(t.exit_price)}</span></td>
                  <td className="r mono"><span className={pnlCls(t.total_pnl)}>{sign(t.total_pnl)}฿{fmt0(Math.abs(t.total_pnl || 0))} <span className="pf-pct">({cPct >= 0 ? '+' : ''}{fmt1(cPct)}%)</span></span></td>
                  <td className="r"><span className={`pf-stage ${win ? 'tp1' : 'loss'}`}>{t.exit_reason ?? '—'}</span></td>
                </tr>);
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ═══════════════════════ JOBS (scheduler + runs + console) ═══════════════════════ */
function JobsView({ jobs, runs, running, onRun, onRunClick, onNotify, notifying, log }) {
  const [page, setPage] = React.useState(0);
  const PAGE = 5;
  const list = runs || [];
  const pageCount = Math.max(1, Math.ceil(list.length / PAGE));
  const shown = list.slice(page * PAGE, page * PAGE + PAGE);
  const stCls = (s) => ({ running: 'rn', completed: 'ok', failed: 'fl', stale: 'fl' })[s] || 'never';
  const stTxt = (s) => ({ running: 'RUNNING', completed: 'OK', failed: 'FAILED', stale: 'STALE' })[s] || 'NEVER';

  return (
    <div className="page">
      <div className="page-head">
        <div><h1 className="page-t">Jobs</h1><p className="page-sub">Scheduler status, manual runs & activity log</p></div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn-dark" disabled={notifying?.discord} onClick={() => onNotify('discord')}>
            {notifying?.discord ? 'Sending…' : 'Discord Notify Test'}
          </button>
          <button className="btn-dark" disabled={notifying?.strongest} onClick={() => onNotify('strongest')}>
            {notifying?.strongest ? 'Sending…' : 'US Top 20 Test'}
          </button>
          <button className="btn-dark" disabled={notifying?.dividend} onClick={() => onNotify('dividend')}>
            {notifying?.dividend ? 'Sending…' : 'Dividend Test'}
          </button>
          <button className="btn-dark" disabled={notifying?.strong} onClick={() => onNotify('strong')}>
            {notifying?.strong ? 'Sending…' : 'Strong 10 Test'}
          </button>
        </div>
      </div>

      <div className="jc-row">
        {(jobs || []).map((j, i) =>
          <div key={i} className="jc">
            <div className="jc-top"><span className="jc-nm">{j.label}</span><span className={`st ${stCls(j.status)}`}>{stTxt(j.status)}</span></div>
            <div className="jc-meta">
              <div><span className="k">Last</span><span className="v mono">{j.last}</span></div>
              <div><span className="k">Next</span><span className="v mono">{j.next}</span></div>
              <div><span className="k">Duration</span><span className="v mono">{j.dur}</span></div>
            </div>
            <button className="jc-run" disabled={!!running[j.name]} onClick={() => onRun(j.name)}>{running[j.name] ? 'Running…' : 'Run now'}</button>
          </div>)}
      </div>

      <div className="jobs-2col">
        <div className="mt-card">
          <div className="card-head">
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <span className="card-head-t">Recent Runs</span>
              {pageCount > 1 &&
                <span className="mono" style={{ fontSize: 10.5, color: 'var(--mut)' }}>
                  <button className="tb-btn" style={{ padding: '1px 7px' }} disabled={page === 0} onClick={() => setPage(p => Math.max(0, p - 1))}>‹</button>
                  {' '}{page + 1}/{pageCount}{' '}
                  <button className="tb-btn" style={{ padding: '1px 7px' }} disabled={page >= pageCount - 1} onClick={() => setPage(p => Math.min(pageCount - 1, p + 1))}>›</button>
                </span>}
            </div>
            <span className="card-head-c">{list.length} total</span>
          </div>
          <div className="rr-scroll">
            {shown.length === 0 && <div className="rp-empty">No runs yet</div>}
            {shown.map(r =>
              <div key={r.id} className="rr" onClick={() => onRunClick(r)}>
                <div className="rr-top">
                  <span className="rr-job">{String(r.job_name || '').replace(/_/g, ' ')}</span>
                  <span className={`st ${stCls(r.status)}`}>{stTxt(r.status)}</span>
                </div>
                <div className="rr-meta mono">{fmtDatetime(r.started_at)} · {r.duration_s != null ? r.duration_s.toFixed(1) + 's' : '—'} · {r.signals_found != null ? r.signals_found + ' sig' : '—'}</div>
              </div>)}
          </div>
        </div>

        <div className="mt-card">
          <div className="card-head"><span className="card-head-t">Console</span><span className="card-head-c">live</span></div>
          <div className="cons">
            {(log || []).length === 0 && <div className="cons-ln muted">No activity yet…</div>}
            {(log || []).map((l, i) => <div key={i} className={`cons-ln ${l.includes('ERROR') ? 'err' : ''}`}>{l}</div>)}
          </div>
        </div>
      </div>
    </div>
  );
}

/* ═══════════════════════ HELP DRAWER (FAQ) ═══════════════════════ */
function HelpDrawer({ onClose, tab }) {
  return (
    <div className="hd-bg" onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="hd">
        <div className="hd-head"><span className="hd-t">Help & Reference</span><button className="hd-x" onClick={onClose}>×</button></div>
        {tab === 'us' ? <window.UsHelp /> : tab === 'dividend' ? <window.DividendHelp /> : tab === 'strong' ? <window.StrongHelp /> : <div className="hd-body">
          <div className="hd-sec">
            <h3>Schedule</h3>
            <div className="hd-kv"><span>Intraday scan</span><span className="mono">every 15 min · 10:30–16:15</span></div>
            <div className="hd-kv"><span>Fakeout review</span><span className="mono">16:25</span></div>
            <div className="hd-kv"><span>EOD scan</span><span className="mono">16:45</span></div>
            <div className="hd-kv"><span>Backtest</span><span className="mono">17:40</span></div>
            <p className="hd-note">All times BKK (UTC+7), Mon–Fri. Scheduled runs send Discord notifications; manual “Run now” does not.</p>
          </div>
          <div className="hd-sec">
            <h3>Signal criteria</h3>
            <div className="hd-crit"><span className="bg P">Prime</span> Proj RVol ≥ 2.0× · RSM ≥ 80 · STR ≤ 4.0×</div>
            <div className="hd-crit"><span className="bg RV">RVOL</span> Volume strong, momentum below threshold</div>
            <div className="hd-crit"><span className="bg RS">RSM</span> Momentum strong, volume below threshold</div>
            <div className="hd-crit"><span className="bg ST">STR</span> Overextended (stretch &gt; 4.0×)</div>
            <div className="hd-crit"><span className="bg S5">SMA50</span> Baseline filter, no high-conviction trigger</div>
          </div>
          <div className="hd-sec">
            <h3>Money management</h3>
            <div className="hd-kv"><span>Stop loss</span><span className="mono">2 × ATR below entry</span></div>
            <div className="hd-kv"><span>TP1</span><span className="mono">+2 ATR · sell 30%</span></div>
            <div className="hd-kv"><span>TP2</span><span className="mono">+4 ATR · sell 30%</span></div>
            <div className="hd-kv"><span>Trail</span><span className="mono">exit rest below SMA50</span></div>
            <div className="hd-kv"><span>Max risk</span><span className="mono">0.5% capital / position</span></div>
          </div>
          <div className="hd-sec">
            <h3>Does it make money?</h3>
            <p className="hd-note">In a test of these rules on past prices, it made about 19% in the year to December 2026, while the TDEX fund (SET50) made 25%. Over the 10 years to then it lost about 38% in total, while the fund gained about 38%. It made money in only 2 of the 10 years.</p>
          </div>
          <div className="hd-sec">
            <h3>How the Backtest tab works</h3>
            <p className="hd-note">It runs the paper-trading rules one day at a time with one cash account, on every stock that traded enough on the day, also the ones that are weak now. Breakouts that fail the same day count too.</p>
            <p className="hd-note">The old version of this tab bought at the breakout price, but only on days that closed strong on high volume. Nobody knows that until the close, so its profit was too high.</p>
            <p className="hd-note">Daily prices cannot show the exact minute of a buy, so it uses a price halfway between the breakout and the close. At the best price of the day the 10-year loss is still about 15%.</p>
          </div>
        </div>}
      </div>
    </div>
  );
}

/* ═══════════════════════ RUN DETAIL MODAL ═══════════════════════ */
function RunModal({ run, onClose }) {
  if (!run) return null;
  let result = {};
  try { result = run.result_json ? JSON.parse(run.result_json) : {}; } catch {}
  const stdout = String(result.stdout || '').trim();
  const stderr = String(result.stderr || '').trim();
  const logText = stdout || stderr ? `STDOUT:\n${stdout || '(empty)'}\n\nSTDERR:\n${stderr || '(empty)'}` : '';
  const stCls = (s) => ({ running: 'rn', completed: 'ok', failed: 'fl' })[s] || 'never';

  return (
    <div className="modal-bg" onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal">
        <div className="modal-h">
          <span className="nm">{String(run.job_name || '').replace(/_/g, ' ')}</span>
          <button className="modal-x" onClick={onClose}>×</button>
        </div>
        <div className="modal-b">
          <div className="kv"><span className="k">Status</span><span className={`st ${stCls(run.status)}`}>{run.status}</span></div>
          <div className="kv"><span className="k">Started</span><span className="v mono">{fmtDatetime(run.started_at)}</span></div>
          <div className="kv"><span className="k">Finished</span><span className="v mono">{run.finished_at ? fmtDatetime(run.finished_at) : '—'}</span></div>
          <div className="kv"><span className="k">Duration</span><span className="v mono">{run.duration_s != null ? run.duration_s.toFixed(1) + 's' : '—'}</span></div>
          <div className="kv"><span className="k">Stocks scanned</span><span className="v mono">{run.stocks_scanned ?? '—'}</span></div>
          <div className="kv" style={{ borderBottom: 'none' }}><span className="k">Signals found</span><span className="v mono">{run.signals_found ?? '—'}</span></div>
          {logText && <><div className="term-lbl">Job output</div><pre className="term">{logText}</pre></>}
          {run.error && <><div className="term-lbl">Error</div><pre className="term err">{run.error}</pre></>}
        </div>
      </div>
    </div>
  );
}

Object.assign(window, {
  Topbar, NavRail, BREAKOUT_PAGES, BreakoutTabs, ChartWorkspace, RightPanel, BacktestView, PortfolioView, JobsView, HelpDrawer, RunModal,
});
