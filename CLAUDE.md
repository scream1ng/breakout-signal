# Breakout Signal — Swing Trading System for Thai SET

Automated breakout scanner for Thai SET market.

Scans all SET stocks for horizontal/trendline breakouts, filters by RS Momentum + projected volume, publishes alerts to **Discord**, and status to the **web dashboard**. No paper trading. No LINE notifications.

> See [OPERATIONS.md](OPERATIONS.md) for complete guide: scripts, schedule, monitoring.

---

## HOW IT WORKS — END TO END

```
TradingView universe
      │
      ▼
app/core/scanner.py     ← fetch ~600 SET stocks via TradingView API
      │
      ▼
app/core/data.py        ← download OHLCV + cache to disk (SETTRADE API → yfinance fallback)
      │
      ▼
app/core/entry.py       ← detect horizontal + trendline breakout pivots
app/core/rsm.py         ← calculate RS Momentum vs ^SET.BK benchmark
      │
      ▼
main.py (EOD)           ← rank, filter, classify (Prime/RVOL/RSM/STR/SMA50)
intraday.py (live)      ← check watchlist every 15 min against live prices
      │
       ├─► output/chart_combined.py  ← generate frontend/chart.html (interactive chart)
       └─► output/notifications.py   ← Discord alerts only
             └─ Discord → intraday / fakeout / EOD alerts
      │
      ▼
app/scheduler/runner.py ← APScheduler calls main.py + intraday.py on schedule
      │                    writes JobRun row to DB on every execution
      ▼
main_app.py             ← FastAPI serves web dashboard + REST API
      │
      ▼
Browser: http://localhost:8080
  └── /              → the whole site: Signal, Portfolio, Backtest, Macro, FAQ (old links open it too)
```

---

## PROJECT STRUCTURE

```text
breakout-signal/
├── main.py                 ← EOD scan CLI (unchanged — called by scheduler + directly)
├── intraday.py             ← Intraday scan CLI (unchanged)
├── backtest_optimize.py    ← Parameter optimizer (standalone tool)
├── main_app.py             ← FastAPI entry point (replaces server.py)
├── config.py               ← Global trade settings (edit this)
├── requirements.txt
├── Procfile                ← Railway: uvicorn main_app:app
├── .env                    ← Secrets — NEVER commit
│
├── app/
│   ├── config.py           ← Centralised env loader (reads .env once)
│   │
│   ├── core/               ← All trading logic
│   │   ├── data.py         ← Price download + daily cache
│   │   ├── settrade_client.py ← SETTRADE OpenAPI session
│   │   ├── entry.py        ← Pivot detection (Hz + trendline)
│   │   ├── exit.py         ← Backtest simulator (SL/TP/BE/EMA10)
│   │   ├── portfolio.py    ← Cash-aware backtest portfolio
│   │   ├── rsm.py          ← RS Momentum vs benchmark
│   │   └── scanner.py      ← TradingView pre-screen
│   │
│   ├── notifications/
│   │   └── discord.py      ← Job failure + system alert helpers
│   │
│   ├── scheduler/
│   │   ├── jobs.py         ← Job definitions (eod_scan, intraday_scan, review)
│   │   └── runner.py       ← APScheduler + JobRun DB tracking
│   │
│   ├── api/
│   │   ├── system.py       ← GET /api/system
│   │   ├── portfolio.py    ← GET /api/portfolio
│   │   ├── signals.py      ← GET /api/signals
│   │   └── trades.py       ← POST /api/trades/close
│   │
│   ├── storage/
│   │   ├── models.py       ← SQLAlchemy models (JobRun)
│   │   └── db.py           ← DB session (Postgres → SQLite fallback)
│   │
│   └── logs/               ← Structured job logs (future use)
│
├── frontend/               ← Web dashboard SPA
│   ├── markets.html        ← The page shell
│   └── static/
│       ├── markets.js      ← All pages, plain JavaScript
│       ├── markets.css     ← Colours and layout, light and dark
│       ├── theme.js        ← Light or dark switch
│       └── world.json      ← Country outlines for the Macro map
│
├── output/                 ← Chart generation (unchanged)
│   ├── chart_interactive.py
│   ├── chart_combined.py
│   ├── report.py
│   └── notifications.py    ← Legacy — Discord + LINE (still used by CLI scripts)
│
├── tests/
│   ├── test_notifications.py
│   └── test_settrade.py
│
└── data/
    ├── watchlist.json
    ├── alert_state.json
    ├── paper_portfolio.json   ← Paper trade state (fallback, no Postgres)
    └── notification_outbox.jsonl
```

---

## SIGNAL CRITERIA

| Label | Condition | Discord alert | Paper trade |
|---|---|---|---|
| **Prime** | proj_rvol ≥ 2× **and** RSM ≥ 80 **and** stretch ≤ 4 | ✓ Intraday/EOD alert | ✓ Opens position |
| **RVOL** | proj_rvol ≥ 2×, RSM below threshold | ✓ Intraday/EOD alert | — |
| **RSM** | RSM ≥ 80, proj_rvol below threshold | ✓ EOD alert | — |
| **SMA50** | Above SMA50 only | ✓ EOD alert | — |
| **STR** | stretch > 4 (overextended) | ✓ Intraday/EOD alert | — |

> Intraday uses **projected RVol** — full-day volume projected from time elapsed in SET session (10:00–12:30 + 14:00–16:30 = 300 min total).
> Intraday Discord table shows **Proj RVol** (current RVOL fallback only).
> EOD is a fresh full-market close scan. An intraday fire from yesterday's watchlist should appear in today's EOD results only if it still qualifies on the final daily close. EOD shows all close-qualified signals, not every intraday touch.

---

## PAPER TRADE LOGIC (v2 — evidence in `backtest_research.py`)

**Entry:** the 15-min intraday scan decides at that moment and buys at the live price when a watchlist
level breaks with RSM ≥ 80, stretch ≤ 4 (Prime or RSM label; volume not required) and the last EOD scan
saw SET above a **rising** SMA50 (higher than 20 days ago). Discord 🟢 BUY lines == paper buys; ⚪ watch lines show why not bought.
Fakeouts are held (no 16:25 fakeout exit — the 2×ATR stop handles them).
Size formula: `capital × paper_risk_pct (0.5%) / (ATR × paper_sl_atr_mult (2))`; cash includes realized P/L.

**Exits:** checked once a day at the 16:25 review (not every 15 min); each sell is posted to Discord.

| Exit | Trigger | Action |
|---|---|---|
| **TP1** | close ≥ entry + 2×ATR | Sell 30% |
| **TP2** | close ≥ entry + 4×ATR | Sell ~30% of remaining |
| **SMA50 trail** | close < SMA50 | Exit remaining |
| **SL** | close ≤ entry − 2×ATR | Exit all |

Reset: `python -m app.core.paper_trader --reset` (archives to `paper_trades_archive_<date>`).

---

## THREE MARKETS (`app/core/markets.py`)

**Thailand is the only trade signal.** Australia and the US are paper lists for information. Two Discord channels: `th` (Thai orders) and `news` (everything else).
Three separate paper accounts, decided after the close, filled at the next open.
Thai practice orders use the live SETTRADE bids and offers from 10:01 (`fill` in `markets.py`, `order_book.py`): buys pay the offers, sells take the bids, and an order can be filled in part. If SETTRADE does not answer, the opening price plus a small cost is used. Nothing is ever sent to a broker.
State is one JSON row per market (`DailyState` keys `market_th`, `market_au`, `market_us`).

| Market | Checked | Buy | Sell | No buys while |
|---|---|---|---|---|
| **TH** ฿1,000,000 | every trading day | close at a new 2-year high, 10 places | close 15% below the highest close | SET50 fund < SMA200 |
| **AU** A$100,000, information only | 10th trading day of the month | top 15 by close ÷ SMA200, smaller in volatile stocks | outside the top quarter, or 30% below the highest close (daily) | (always buys) |
| **US** US$100,000, information only | 10th trading day of the month | same as AU, from the 500 most traded | outside the top quarter | S&P 500 fund < SMA200 |

- Real limits: 100-share lots (TH), A$500 minimum order (AU), minimum broker fees, never more than the cash or 1% of a stock's daily trading.
- The Australian and US lists are renewed every week, but bought and sold from only once a month.
- Late prices: no orders are made and the later time slots try again. The page shows a warning.
- Stock list: Yahoo, then TradingView, then the last saved list.
- Test a channel: `POST /api/notify/test/th` (or `news`).

### Notifications on phones and computers (`app/core/push.py`)
The bell at the top of the site turns them on for one device. iPhone and iPad need the site on the Home Screen first. Discord stays as it is.
Each device has a switch for Thailand, USA, Australia, Gold and Bitcoin (all off at first). Switching one on turns notifications on.
Sent: Thai orders in the evening and again at 09:45 on the day, late Thai prices, the USA and Australia orders after their check, and a changed call for gold or Bitcoin. A quiet day sends nothing.
Saved in `DailyState`: `push_keys` (the site's own signing key, made on first use, never shown) and `push_devices`. Deleting `push_keys` turns every device off.

### News calls and the record (`app/core/news.py`)
Every morning at 08:05 Bangkok: one call (Buy, Hold, Sell, Wait) each for the USA, Australia, gold and Bitcoin. The site and Discord show Hold and Wait as "no orders".
Discord gets a summary on Saturday, and a message on the day a call changes.

| Market | Rule |
|---|---|
| USA, Australia | always Hold the index fund: selling in falls made less in tests |
| Gold | own it while the price is higher than 12 months ago, checked once a month |
| Bitcoin | buy 3% above the 200-day average, sell 3% below |

- `DailyState` key `signal_log` keeps every call of every market (Thai orders too) with the price move after 1 week, 1 month and 3 months.
- AI access over `/mcp`: `get_market_news`, `get_signal_log`, `get_ai_log`. Read-only, except `send_test_notification` (one test message to Discord, only when the user asks).
- **Before changing any rule, read `AI_LOG.md`. After testing an idea, add an entry there, also when it failed.**
- The Backtest page reads `frontend/static/markets-results.json`, a fixed 10-year backtest.

---

## Notification Routing

Discord only. No LINE.
The scheduled breakout scans below no longer send messages (turned off 2026-12-29, replaced by the `th` and `news` channels). They still run and save their results. `--discord` on the command line still sends.

| Notification | Trigger | Type |
|---|---|---|
| **Intraday breakout** | Live break during session (Prime/RVOL) | Discord table alert |
| **Fakeout warning** | 16:25 review | Discord fakeout alert |
| **EOD summary** | 16:45 scan | Discord summary table |

---

## RUNNING LOCALLY

**First time setup:**
```bash
uv venv
uv pip install -r requirements.txt
cp .env.example .env   # fill in your keys
```

**Start web app + scheduler:**
```bash
.venv\Scripts\uvicorn main_app:app --reload --port 8080
# Open http://localhost:8080
```

**Run scans manually (CLI — no web app needed):**
```bash
# EOD scan — generate chart + watchlist + Discord alert + LINE paper-trade summary
.venv\Scripts\python main.py

# Intraday scan — check watchlist against live prices + Discord alerts + LINE trade updates
.venv\Scripts\python intraday.py

# Fakeout review
.venv\Scripts\python intraday.py --review

# View interactive chart in browser
.venv\Scripts\python main.py --view

# Backtest optimizer
.venv\Scripts\python backtest_optimize.py --top 10 --workers 4

# Clear price cache
.venv\Scripts\python main.py --clear-cache
```

**Override config temporarily:**
```bash
.venv\Scripts\python main.py --period 2y --capital 200000 --rsm 60
```

**Automated API/workflow smoke tests:**
```bash
.venv\Scripts\python -m pytest -q tests/test_api_smoke.py
```

**Manual notification/API connectivity checks:**
```bash
.venv\Scripts\python -m tests.test_notifications
.venv\Scripts\python -m tests.test_settrade
```

---

## WEB DASHBOARD

Open `http://localhost:8080` after starting app.

| Tab | URL | Content |
|---|---|---|
| **Main** | `/` | Signal, Portfolio, Backtest, Macro, FAQ, with a market switch for TH, US, AU, Gold, BTC. On a computer the market switch is at the top right of the page, and clicking a stock opens its price chart on the right. The FAQ is not in the main menu: it is the "?" next to the bell at the top on a phone, and at the bottom of the side menu. A quiet market always says "No orders"; only Buy and Sell get a badge. Amounts are always % of the account, never shares or money (`frontend/markets.html`) |
| **Macro** | `/#macro` | World map and lists: how strong each market is against the world fund |
| **Status** | `/#status` | Did every job run. Not in the menu, linked at the end of the FAQ |

The old breakout pages, US Top 20, Dividend 20 and Strong 10 were taken off the site on 2026-12-29. The breakout scans still run. The other three no longer run on a schedule and send nothing; their code and saved data are kept. All data from REST API:

| Endpoint | Returns |
|---|---|
| `GET /api/markets` | The three paper accounts |
| `GET /api/market-chart/{market}/{code}` | 3 years of daily prices, only for a stock on the page |
| `GET /api/market-moves/{market}` | Last day, 1 month, 3 months and strength (1 to 99 against the market fund) of the stocks on the page. Information only, kept for 10 minutes |
| `GET /api/macro` | World markets, commodities, crypto and currencies |
| `GET /api/push/key`, `POST /api/push/on`, `POST /api/push/off` | Notifications for one device |
| `GET /api/news` | Today's calls for USA, Australia, gold, Bitcoin |
| `GET /api/signal-log` | The record of every call and its result |
| `GET /api/system` | Scheduler running, next run times, job run history |
| `GET /api/portfolio` | Positions, equity, win rate, recent closed trades |
| `GET /api/signals` | Watchlist + today's triggered breaks |
| `POST /api/trades/close` | Manually close position (paper mode only) |

---

## RAILWAY DEPLOYMENT

1. Push branch to GitHub → open PR → merge to `main`
2. Railway → **New** → **Deploy from GitHub repo** (auto-deploys on push to `main`)
3. Set **Variables** in Railway dashboard:

```ini
# Recommended
DATABASE_URL=postgresql://...         # Postgres add-on in Railway
APP_BASE_URL=https://your-app.up.railway.app

# Discord alerts
DISCORD_WEBHOOK=https://discord.com/api/webhooks/...
DISCORD_WEBHOOK_TH=https://discord.com/api/webhooks/...
DISCORD_WEBHOOK_NEWS=https://discord.com/api/webhooks/...

# SETTRADE OpenAPI (live price data)
SETTRADE_APP_ID=...
SETTRADE_APP_SECRET=...
SETTRADE_BROKER_ID=...
SETTRADE_APP_CODE=...
```

4. Railway → **Settings → Networking → Generate Domain**

**Production preflight (must pass before replacing existing service):**
```bash
# 1) Syntax safety
py -m compileall app main_app.py output

# 2) Automated API/workflow smoke checks
py -m pytest -q tests/test_api_smoke.py

# 3) Optional manual notification/settrade checks
py -m tests.test_notifications
py -m tests.test_settrade
```

**Automated schedule (APScheduler, runs inside web process):**

| Time (BKK) | UTC | Job |
|---|---|---|
| 10:30–12:30, 14:00–16:15 every 15 min | 03:30–05:30, 07:00–09:15 | `intraday_scan` |
| 16:25 | 09:25 | `review_scan` (fakeout check) |
| 16:45 | 09:45 | `eod_scan` |
| 17:40 | 10:40 | `live_backtest` (Backtest tab: the paper rules, day by day) |
| 18:10, 19:40, 21:10 Bangkok | | `market_th` |
| 10:01, 10:10, 10:25 Bangkok | | `fill_th` (Thai practice orders against live bids and offers) |
| 09:45 Bangkok | | `remind_th` (notification on a day with Thai orders) |
| 17:40, 19:10, 20:40 Sydney | | `market_au` |
| 18:20, 19:50, 21:20 New York | | `market_us` |
| 08:05, 09:35 every day | 01:05, 02:35 | `news` |

Every job writes `JobRun` row to DB — visible on the Status page (`/#status`).

---

## .ENV FILE

```ini
# Discord alerts
DISCORD_WEBHOOK="https://discord.com/api/webhooks/..."
DISCORD_WEBHOOK_TH="https://discord.com/api/webhooks/..."
DISCORD_WEBHOOK_NEWS="https://discord.com/api/webhooks/..."

# Web app public URL (used in notification links)
APP_BASE_URL="https://your-service.up.railway.app"

# Postgres (Railway — persistent job history)
DATABASE_URL="postgresql://..."

# SETTRADE OpenAPI
SETTRADE_APP_ID="your_app_id"
SETTRADE_APP_SECRET="your_app_secret"
SETTRADE_BROKER_ID="your_broker_id"
SETTRADE_APP_CODE="your_app_code"
```
