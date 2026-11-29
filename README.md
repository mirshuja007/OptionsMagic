# Custom-Mojo — Intelligent Option Strategy Synthesis & Execution Suite

An Indian options analytics and constraint-solving strategy discovery platform.
Primary focus: **Nifty, Sensex, MCX Crude Oil options, and MCX Gold options** —
plus BankNifty/FinNifty/MidcpNifty and a slice of liquid F&O stocks. Two
modes: **Research Mode** (option chain, Max Pain, PCR, OI/Smart OI, IV skew,
Greeks, straddle decay) and **Strategy Command Mode** (the constraint-solving
multi-leg strategy engine and backtesting).

Current scope is **strategy discovery and analytics, not automated order
execution** — the platform tells you what to trade and lets you paper-test it;
placing the actual order is a manual step you take in your broker. See
"Next steps not yet built" if that changes.

## Architecture

```
backend/          FastAPI + Python — analytics, constraint solver, margin, backtest, execution
frontend/          Next.js (App Router) + TypeScript + Tailwind — Research & Strategy Command UI
streamlit_app.py  Alternate frontend for Streamlit Community Cloud — see "Deploying to
streamlit_pages/  Streamlit Community Cloud" below. Same backend/app/* code, different UI.
```

### Backend (`backend/app`)

| Module | Responsibility |
|---|---|
| `core/black_scholes.py` | Pricing, Greeks (Δ Γ Θ V ρ), implied-vol solver (Newton-Raphson + bisection) — also doubles as Black-76 for options-on-futures when called with `q=r` (see "Index & equity options vs. commodity options" below) |
| `core/pop.py` | Probability of Profit — delta-approximation heuristic and GBM Monte Carlo |
| `data/instruments.py` | Per-underlying specs (lot size, strike step, Kite symbol mapping) and `is_index`/`is_commodity` flags driving margin sizing and pricing convention |
| `data/mock_feed.py` | **Simulated** option-chain feed, on by default (see "Market data providers" below) |
| `data/kite_feed.py` | **Live** option-chain feed via Zerodha Kite Connect |
| `data/feed.py` | Facade that picks mock vs. Kite via `MARKET_DATA_PROVIDER` — the only module the rest of the app imports from |
| `analytics/` | Max Pain, PCR, OI/Smart-OI/buildup classification, Gamma Exposure (GEX), IV grid/skew/IV-HV, straddle & premium decay |
| `strategy/legs.py` | Generic multi-leg payoff, mark-to-market, portfolio Greeks, defined/undefined-risk detection |
| `strategy/generator.py` | Combinatorial generation: credit spreads, iron condors, iron flies, ratio spreads |
| `strategy/solver.py` | **The Constraint-Solving Strategy Discovery Engine** — screens every candidate against PoP/yield/max-profit/max-loss/margin constraints and ranks survivors by expected value |
| `margin/span.py` | Simplified SPAN-style price/vol scanning + exposure margin estimator |
| `broker/` | Broker-agnostic execution interface (`base.py`) + in-memory `PaperBroker` |
| `risk/automation.py` | Take-profit / stop-loss / delta-hedge trigger evaluation |
| `backtest/replay.py` | Minute-by-minute replay of an open strategy over a simulated session |
| `api/` | FastAPI routers + Pydantic schemas exposing all of the above over HTTP |

### Frontend (`frontend/`)

- `/research` — Research Mode: intraday spot-price chart, spot/Max Pain/PCR/ATM
  IV tiles, Smart OI & GEX, multi-strike OI chart, IV skew chart, straddle
  decay chart, full option chain table with Greeks.
- `/strategy` — Strategy Command Mode: constraint input form (PoP, yield, max
  profit/loss, margin cap) → calls the solver → ranked strategy cards with
  legs, margin breakdown, payoff, PoP, EV, Sharpe, and a "Verify Real Margin
  (Kite)" button per card for a live, read-only broker margin check.

## Index & equity options vs. commodity options

Nifty/Sensex/stock options are options on a spot index or equity. MCX Crude
Oil and Gold options are **options on futures contracts** — a structurally
different instrument, priced with a different convention:

- **Underlying price**: for indices/stocks it's the live spot LTP. For
  commodities there's no single continuous spot price — `kite_feed.py`
  resolves the futures contract each options expiry actually references
  (the nearest one expiring on/after the options expiry) and uses *that*
  contract's LTP.
- **Pricing model**: options on futures are priced with Black-76, not plain
  Black-Scholes. Rather than a separate implementation, this reuses
  `core/black_scholes.py` with its carry/dividend-yield parameter `q` set
  equal to `r` — that's mathematically exactly Black-76 (see
  `tests/test_commodity_pricing.py` for the derivation check). Every
  `Leg` carries its own `q`, set from `Instrument.pricing_carry_rate_equals_risk_free`
  wherever a leg is constructed (`generator.py`, `converters.py`), so margin
  scanning, backtest replay, and risk automation all reprice commodity
  positions consistently.
- **Margin**: commodities get a wider SPAN price-scan range (9% vs. 3.5%
  for indices) — crude oil in particular moves far more than an equity
  index (it went briefly negative in April 2020).
- **Option chain strike coverage**: when no explicit `num_strikes` is
  requested, the chain covers a default band around spot — 5% either way
  for equity/index underlyings, 10% either way for commodities (same
  higher-volatility reasoning as the margin range above). See
  `Instrument.strike_range_pct`.
- **Expiry cadence**: NSE/BSE have changed weekly-expiry rules twice in the
  last two years (SEBI consolidated each exchange to one weekly-expiry
  index, then shifted the day). As of the last time this was verified
  (rules effective Aug/Sep 2025): only **Nifty 50** (NSE, Tuesday) and
  **Sensex** (BSE, Thursday) still get weekly options — BankNifty, FinNifty,
  MidcpNifty, and single-stock F&O are monthly-only, last Tuesday of the
  month. MCX commodity options run their own monthly cycles that vary per
  commodity and aren't tied to a fixed weekday at all.
  **`kite_feed.py` doesn't hardcode any of this** — it always picks from
  whatever expiries Kite's instrument dump actually lists, so it's correct
  regardless of the next rule change. Only the *simulated* mock feed needs
  an assumed default, via `Instrument.expiry_cadence`/`expiry_weekday`
  (`app/data/instruments.py`) — if NSE/BSE change the rules again, that's
  the one place to update; re-verify against a current NSE/BSE circular
  before trusting it, the same way `kite_feed.py`'s symbol mappings need
  periodic verification.
- **Contract specs**: `CRUDEOIL`/`GOLD` lot size, strike step, and base
  price in `app/data/instruments.py` are **illustrative placeholders** —
  MCX revises these periodically and lot size directly scales P&L/margin.
  Verify against a live `kite.instruments("MCX")` pull before trusting any
  number the solver produces for them.

## What's simulated vs. real

This is a fully runnable, self-contained build with **no external
credentials required** out of the box — `MARKET_DATA_PROVIDER=mock` (the
default) generates realistic option chains (Black-Scholes priced, with a
volatility skew/smirk, OI/volume distributed around the ATM strike) and
minute-by-minute underlying paths, no broker needed.

What's still a documented stand-in even with `MARKET_DATA_PROVIDER=kite`:

- **`app/broker/paper.py`** fills orders at the mid price with no slippage —
  and is the *only* execution path this platform currently has, by design
  (see "Current scope" above). Run it against the live Kite feed
  (`MARKET_DATA_PROVIDER=kite` + `PaperBroker`) to sanity-check a discovered
  strategy against real prices without placing anything.
- **`app/margin/span.py`** approximates NSE's SPAN methodology (price/vol
  scanning + exposure margin) rather than calling the exchange's proprietary
  SPAN engine — used for the solver's bulk sweep across hundreds of
  candidates, where calling Kite's margin API per-candidate would blow
  through its rate limits. **`app/margin/kite_margin.py`** gets the broker's
  real, hedge-benefit-aware number via `basket_order_margins()` (read-only,
  no order placed) for one candidate at a time — that's the "Verify Real
  Margin" button in Strategy Command Mode / `POST /api/margin/live`. Its
  response-shape parsing hasn't been exercised against a live account from
  this environment (see the module docstring); sanity-check your first few
  real calls.
- **Smart OI** (`app/analytics/oi.py`) is a documented heuristic (OI-change
  weighted by proximity to ATM) standing in for NSE's separate FII/DII
  participant-wise open-interest bulletin.
- **`kite_feed.py`'s `oi_change`** is always 0 — Kite's quote API returns
  point-in-time OI, not the change from the previous session; that needs a
  daily OI snapshot cache this doesn't have yet.
- Backtest replay holds each leg's IV fixed at entry (no historical IV
  surface), regardless of which price feed is active.
- **VWAP** (shown on the Research Mode intraday chart and stat tile) is
  computed the same way regardless of feed — cumulative(price × volume) /
  cumulative(volume) across the session (`app/analytics/vwap.py`) — but the
  volume feeding it differs: simulated (a U-shaped intraday profile) on
  `mock`, real per-minute traded volume from Kite's Historical Data API on
  `kite`.
- The expiry selector's date list (`GET /api/expiries/{symbol}`) is the real
  listed set on `kite`; on `mock` it's a plausible cadence-based projection
  (`mock_feed.available_expiries`), not verified listed dates.

Everything else — Black-Scholes pricing, Greeks, PoP (delta-approx and Monte
Carlo), the combinatorial strategy generator, the constraint solver, payoff
math, and risk-automation logic — is real, tested computation, not
placeholders.

## Market data providers

Set `MARKET_DATA_PROVIDER` (in `backend/.env`, copy from `.env.example`):

| Value | Behavior |
|---|---|
| `mock` (default) | Simulated feed, no credentials, safe for dev/tests |
| `kite` | Live Zerodha Kite Connect — requires setup below |

`GET /health` and `GET /api/data-provider` report which one is active — check
this before trusting anything Research Mode shows.

### Going live with Zerodha Kite Connect

1. Register an app at [developers.kite.trade](https://developers.kite.trade/apps)
   (₹2,000/month subscription; +₹2,000/month for the separate Historical
   Data API if you want real backtesting instead of simulated minute paths).
   Register an **Algo ID** too — SEBI's algo-trading framework requires one
   for any order placed via API, even for a personal account.
2. `cp backend/.env.example backend/.env` and set `KITE_API_KEY` and
   `MARKET_DATA_PROVIDER=kite`.
3. Every trading day, refresh the access token (it expires ~6 AM IST daily).
   Run this from **your own machine** — it's a live session against your
   real broker account either way, and shouldn't run from a shared/cloud
   environment:
   ```bash
   cd backend
   export KITE_API_KEY=...      # from step 1
   export KITE_API_SECRET=...   # never put this in .env or commit it
   python scripts/kite_login.py
   ```
   This walks you through the browser login and writes `KITE_ACCESS_TOKEN`
   into `backend/.env` for you. Restart the backend afterward. There's also
   an `--auto` mode that skips the browser using your user ID/password/TOTP
   secret directly — see the script's docstring for the tradeoffs before
   using it; it's opt-in for a reason.
4. **Verify the symbol mapping before trusting any output.** `Instrument`
   entries in `app/data/instruments.py` carry `kite_underlying_name`,
   `kite_spot_tradingsymbol`, etc. — index tradingsymbols and MCX commodity
   contract specs in particular aren't guaranteed stable. Confirm them
   against a live `kite.instruments("NFO")` / `kite.instruments("NSE")` /
   `kite.instruments("MCX")` pull; a mismatch raises a clear `KiteFeedError`
   rather than returning wrong data, but it's worth checking once up front.

### Next steps not yet built

Order execution is intentionally out of scope right now (this platform
discovers and analyzes strategies; you place the trade yourself). If that
changes later:

- A `KiteBroker` implementing `app/broker/base.py` for real order placement
  (no atomic basket order in Kite's API — legs go in sequentially, so this
  needs its own legging-risk handling), plus a registered Algo ID (see
  above) since SEBI requires one for any API-placed order.
- Persistence — positions/orders currently live in memory only
  (`PaperBroker`); nothing survives a process restart.
- An always-on worker for the risk-automation loop (`app/risk/automation.py`)
  — nothing currently calls `evaluate()` outside of backtests.
- A daily OI snapshot cache so `kite_feed.py` can report real OI *change*
  (currently always 0 — see "What's simulated vs. real" above).

## Running locally

### Backend

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

API docs at `http://localhost:8000/docs`. Run the test suite:

```bash
pytest -q   # 158 tests
```

### Frontend

```bash
cd frontend
npm install
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api npm run dev
```

Open `http://localhost:3000` (redirects to `/research`).

## Deploying to Streamlit Community Cloud

The FastAPI backend + Next.js frontend above is two processes, which
Streamlit Community Cloud can't host (it runs exactly one Python script).
`streamlit_app.py` (repo root) is a from-scratch **alternate frontend** for
exactly that situation: it re-implements Research Mode and Strategy Command
Mode as a Streamlit app that imports the backend's `app.*` modules directly
in-process — same analytics/solver/margin code as the Next.js app, calling
Python functions instead of HTTP endpoints, so there's no separate backend
service to stand up. It's a genuinely different UI (Streamlit's own widgets,
not the Tailwind design), not a proxy in front of the Next.js one.

Strategy Command Mode has two modes, toggled at the top of the page:
**Discover** (the constraint solver — same as the Next.js app's `/strategy`)
and **Manual Builder**, which lets you assemble a strategy leg by leg (pick
strike/type/side/lots, Add Position) and see payoff, Greeks, PoP, margin,
and breakevens update live via `app.strategy.solver.evaluate_strategy()`.
Its "Suggest Improvements" button (`optimize_legs()`) searches nearby
strikes for a variant of the same strategy shape with a higher max profit
at no worse max loss or margin, which you can apply with one click. This
mode isn't in the Next.js frontend yet.

Research Mode also has an **Options Sell Strategy (DSRD)** section, shown
only for NIFTY/SENSEX (the weekly-expiry index-options case it's built
for). DSRD = Direction / Support / Resistance / Delta: dual-timeframe RSI
picks a bias off a documented 5-row strategy matrix ("Strong Bullish" ->
sell a bull put credit spread, etc.), multi-timeframe (daily/weekly/monthly)
swing-pivot support/resistance gives each timeframe's floor/ceiling and a
directional target, and a delta-0.07-0.15 short strike is shortlisted from
the live option chain and flagged for whether it clears the relevant
weekly S/R level. A documented (not statistically validated) point system
combines ADX trend strength, Bollinger squeeze/breakout, RSI divergence,
and candlestick reversal patterns at a support/resistance level into a
High/Moderate/Low/Avoid-Wait conviction tier, with every contributing
factor shown alongside its raw reading. See `app.analytics.technicals`
(RSI/Bollinger/ADX/pivots/divergence/candlesticks — all standard formulas)
and `app.analytics.dsrd` (the framework itself) for the full account,
including what it deliberately does *not* compute: the credit spread's
hedge/long leg, whose distance is a risk-sizing choice the source material
doesn't specify a rule for. Real support/resistance and RSI need daily
history from Kite's Historical Data API (`app.data.kite_feed.daily_series`)
— in mock mode this falls back to a simulated multi-year daily walk,
captioned as such on the page so it's never mistaken for a real level.

A third page, **Futures Monitor**, shows live NIFTY and SENSEX index-futures
readings — current price, change vs. previous close, and the session's
high/low range (`app.data.kite_feed.futures_snapshot` / `mock_feed`'s
simulated equivalent, dispatched through the usual `app.data.feed` facade).

This page replaced an earlier "CAS Monitor" that tracked ~49 individual
stocks' prices relative to their own SEBI Closing Auction Session (live on
NSE/BSE from Aug 3, 2026) 3:00-3:15pm reference price. That measure had a
real blind spot, hit live on 2026-09-03: SENSEX fell as much as ~1600
points intraday before recovering to close down ~400, and because most
stocks' reference prices got set only after most of the drop had already
happened, the late recovery read as "upward" on the old signal even
though the day was still deeply negative overall — it was answering "how
did the last 20 minutes go relative to a baseline set near the bottom,"
not "how did today go." Index futures avoid that blind spot entirely — no
reference-window baseline to distort the read, and the day's high/low
range alone shows a swing like that at a glance. Worth being clear-eyed
about one thing: NIFTY/SENSEX futures don't go through CAS at all — CAS is
a per-stock mechanism for F&O-eligible stocks only — so this is a better
*index-direction* gauge, just not itself a CAS-specific reading. See
`streamlit_pages/cas.py`'s module docstring for the full account.

A fourth page, **Strangle Windows**, is a live paper-tracking dashboard for
the "2 Hour Trading Strategy" from a separate rule-based-trading webinar
(Darshan Rathod / Multyfi) — 4 fixed-window NIFTY/SENSEX short strangles
(NIFTY D1111 09:30-10:30 OTM2, NIFTY D5HJ 13:30-14:30 ATM, SENSEX A5X
13:30-14:30 ATM, SENSEX A6X 14:30-15:28 ATM), each with an independent
per-leg % stop-loss and one allowed re-entry. Every ambiguous rule in the
source material (what "SL 60%" is a percentage *of*, what "re-entry at
cost" means as an actual order, whether "every weekday" or the DTE 0-2
gate governs when a strategy actually fires) was asked about explicitly
and confirmed rather than assumed — see `app.analytics.strangle_system`'s
module docstring for the full account of each. This page resolves today's
DTE eligibility and strikes and shows live premiums, but places no
orders and runs no backtest: you mark your own fills, and it tracks each
leg's stop and re-entry from there. All four legs are naked short options
(no hedge leg, no portfolio-level stop) — the source system's own explicit,
accepted risk, surfaced with a warning banner on the page rather than
softened.

D5HJ and A5X deliberately have **no DTE gate** (D1111 and A6X keep theirs).
Checked against the real, current NSE/BSE weekly expiry calendar (NIFTY
Tuesday, SENSEX Thursday), strict DTE 0-2/0-1 gating on all four would make
NIFTY's eligible days (Fri/Mon/Tue) and SENSEX's (Wed/Thu) structurally
disjoint — the source material's own claimed 1:30-2:30 daily overlap
between D5HJ and A5X could never happen under that reading. Told about the
conflict, the call was to keep the stated overlap real over the stated DTE
numbers for just those two.

A fifth page, **Opening Volume Breakout**, is System 1 from the same
webinar deck — trade only when the first 5-minute candle (9:15-9:20)
beats each of the last 3 days' opening-candle volumes individually, then
trade the break of its high or low, gated by a market-wide (NIFTY)
opening-bias filter and capped at 2 completed trades per symbol per day.
Covers NIFTY plus a default liquid F&O stock watchlist (RELIANCE,
HDFCBANK, ICICIBANK, TCS, INFY, SBIN, AXISBANK, KOTAKBANK, LT,
BHARTIARTL). Two more confirmed-not-assumed calls, in
`app.analytics.opening_volume_breakout`'s module docstring: the deck
defines the bias filter only for "below -0.4%" and "positive" opening
moves, leaving the -0.4%-to-0% band undefined — resolved as folding into
the "positive" (both-directions) zone — and the 2-trades/day limit applies
per symbol, not across the whole watchlist combined. Needed a real
per-minute OHLC series (not just closes) for the opening candle's actual
high/low, so `app.data.kite_feed`/`mock_feed`/`feed` gained
`minute_ohlc_series` alongside the existing close-only
`generate_minute_series`.

A sixth page, **Greeks Scenario Calculator**, is a what-if sizing aid rather
than a tracker: pick a strike/side from any symbol's live chain, dial in a
hypothetical index move plus a volatility regime (Calm/Normal/Panic), and
see the modeled premium reaction, split into its spot-driven and
vol-driven parts, plus the rupee P&L for a seller — at full size versus
split across several tranches. Built in direct response to a real
sudden-crash loss: a modest index move can produce an outsized premium
spike because implied vol expands sharply alongside it, not just because
of delta. There's no live India VIX feed wired into this platform, so the
volatility-regime presets in `app.analytics.greeks_scenario` are explicit,
documented rule-of-thumb IV-reaction points per 1% move (asymmetric by
direction, since down moves spike IV harder than up moves cool it) —
labeled as illustrative, not calibrated, and overridable by hand if you're
watching VIX yourself. Repricing reuses the same shocked-spot/shocked-IV
Black-Scholes technique `app.margin.span` already uses for margin scenario
scanning, rather than a linear Taylor approximation, so the displayed
spot/vol split sums exactly to the total premium change.

A Position toggle (Sold / Bought) switches the P&L framing throughout —
everything up to that point (the chain snapshot, the chart, the scenario
math) is the same regardless of which side you're on; only the sign and
wording of the final P&L section and sweep-table column change
(`app.analytics.greeks_scenario.seller_pnl` / `buyer_pnl`, exact mirrors of
each other). Added after noticing every strategy this platform had built
so far (Strangle Windows, Opening Volume Breakout) was selling-side only,
while this calculator itself has no reason to assume a seller.

Days-to-expiry affects that premium reaction twice over, and the page
handles both. Feeding the real time-to-expiry into every reprice already
gets Black-Scholes's own gamma/vega/theta scaling right for free. What it
can't do on its own is capture that a given spot move tends to swing a
near-expiry contract's *IV* by more percentage points than it swings a
far-dated one's — too little time value left to absorb a shock. The
volatility-regime presets are additionally scaled by
`dte_reaction_multiplier` (`sqrt(7 / days-to-expiry)`, pegged at 1.0x for a
7-day/weekly option), with the scaled numbers shown directly in the UI
rather than left implicit.

Each selected strike/side also gets its own intraday candlestick + volume
chart (`app.data.{kite_feed,mock_feed,feed}.option_minute_ohlc_series`) —
the same per-contract view a broker charting tool like TradingView gives a
single option, but reachable for any strike the Strike/Side selectors
choose, not just whichever one you happen to search for. In live (Kite)
mode these are real minute candles for that exact contract via the
Historical Data API. In mock mode there's no stored per-strike tick
history to draw on, so the chart reprices the underlying's own simulated
minute-OHLC path through Black-Scholes at the option's current IV/DTE —
open/close reprice the underlying's open/close, and high/low take the
max/min premium across all four of the underlying bar's own OHLC values
(so a put's premium high correctly comes from the underlying's low, not
its high, with no separate sign-case logic needed) — clearly captioned as
simulated rather than passed off as real tick data.

A seventh page, **Backtest Lab**, is the first systematic (multi-day)
backtester in the platform — every other page only ever evaluates "what
does today look like"; this one replays a strategy's own entry/exit rules
across many historical trading days and tallies win rate, total/average
P&L, and max drawdown. Opening Volume Breakout is the first strategy
wired in (`app.backtest.ovb_backtest`), built entirely from that system's
already-confirmed rules — no new thresholds invented, only backtest-
specific mechanics the live page never had to decide because it only
ever looks at the live moment: a conservative same-bar stop/target
tie-break (stop wins if a single minute bar touches both), entry filling
exactly at the opening candle's trigger level (matching the live page's
own documented convention), and a forced end-of-day close as a safety net
if a trade is somehow still open past the flat-by rule. That flat-by
time (the deck ties "no fresh entries after" and "force-close by" to the
same clock time, default 3:15pm, preserved as the default) is a Backtest
Lab picker, not a hardcoded constant, matching the same fix already made
for the Custom strategy's own flat-by/entry-time/expiry choices below.
The date
range is "the last N completed trading days before today" rather than a
free-form start/end pair, since both `daily_series` and
`minute_ohlc_series` are anchored to "now" looking backward (mock mode
rescales its simulated walk to land on today's live spot; Kite mode
fetches real history ending today) — an arbitrary historical start date
has no natural meaning here without first fixing that reference point.
Each symbol/day's minute bars are cached per backtest run, since a day
gets fetched once as "today" and up to three more times as a "prior day"
for the volume filter, and Kite's Historical Data API is both rate-limited
and billed per call.

**A third, user-designed strategy**: a VIX + opening-gap filtered put/call
ratio structure on NIFTY weekly options (`app.analytics.vix_gap_ratio`),
not from any webinar — confirmed interactively, rule by rule, the same way
every other strategy in this app was. Entry gate: India VIX > 15 and the
opening-candle gap is between 0% and 0.5% in either direction. On a gap
down: sell 3 lots OTM PE ~2 SD below spot, buy 1 lot OTM PE ~1 SD below
spot (the hedge), sell 1 lot OTM CE ~1.5 SD above spot — a gap up is the
exact mirror image. "1 SD" here is NIFTY's own *realized* volatility
(standard deviation of daily log-returns over the last 30 closes), scaled
by sqrt(trading days to expiry) — not implied vol, a deliberate and
explicitly confirmed choice. The naked short (the lone leg opposite the
gap) stops out when its own premium doubles; the covered group (the
3-short/1-long side on the gap's own side) stops as a whole when the *net*
cost to close it doubles, the hedge's value netted out first; a
30%-of-total-premium profit target closes everything early; same-day
only, flattened at end of day otherwise. India VIX itself wasn't wired
into this platform at all before this — `app.data.feed` gained
`india_vix()` (mock: a simulated, date-seeded stand-in; Kite: the real
`NSE:INDIA VIX` quote).

`app.backtest.vix_gap_ratio_backtest` is both the backtester *and* the
live paper-tracker for this strategy — the same `simulate_day` function
drives both, fed a complete historical day for a backtest or just *today's
bars so far* (re-run on every refresh) for the live page, so the two can
never quietly drift apart the way two independently-written
implementations could. A real finding this backtest surfaced before any
money was involved: with these confirmed SD distances (1 SD hedge vs 2 SD
shorts, 3:1 lots), the "covered group" routinely prices as a net *debit*
under a normal vol surface — the single closer-to-the-money hedge often
costs more than 3x the farther-out shorts combined — which means (a) the
"stop when the net credit doubles" rule has no credit to double and
correctly never fires from that side, and (b) time decay can *hurt* this
structure instead of helping it, since the net-debit long leg can decay
faster than the short legs gain. Both are flagged, not hidden, in the
module's own docstring and covered by tests. Because option premiums for
an already-expired weekly contract generally aren't resolvable even via
Kite (its instrument dump only lists currently-listed contracts), every
premium here — entry and every intraday mark — is a Black-Scholes reprice
of the underlying's real/simulated price path using this strategy's own
realized-volatility figure as a stand-in IV, the same kind of
no-historical-IV-surface limitation `app.backtest.replay` already
documents for its own (different) backtest. Stops/target are checked at
each minute bar's close only, not intrabar extremes. Still explicitly
undecided: what happens on a day outside the VIX/gap trigger band — not
invented here, left for a future confirmed answer. Reachable from
**Backtest Lab** (as a second strategy option) and a dedicated **VIX + Gap
Ratio (Live)** page — the latter asks for no manual confirmation clicks,
per explicit request, unlike Strangle Windows/Opening Volume Breakout.

**A general condition toolkit for building custom algo strategies**
(`app.analytics.conditions`, `app.analytics.greek_bias`) — requested as a
"masterclass" generalization rather than another one-off strategy:
composable AND/OR/NOT predicates (gap direction/size, VIX level, ATM
straddle-as-%-of-spot, an option's own premium % change from a chosen
reference, raw Greek thresholds, IV-rich/cheap regime) that any future
strategy can assemble, rather than each new idea getting its own
hand-written entry-gate function. A `PremiumChangeCondition` serves as
*either* an entry screener (reference = today's open or yesterday's close)
*or* an exit rule on an open position (reference = your own entry price)
— same condition type, different reference point, confirmed explicitly
rather than building two separate things. `greek_bias` is a
requested-but-not-specified piece of judgment, built as an explicit,
labeled heuristic rather than invented silently: it combines the existing
IV-rich/cheap read with a gamma-vs-theta risk ratio (how many days' worth
of theta a given % move would cost via gamma convexity alone) into a
plain-language sell-premium/buy-premium/neutral lean with stated reasons
— there's no single settled industry threshold for this, so the cutoffs
are clearly marked illustrative, not calibrated.

**The custom strategy engine** (`app.analytics.custom_strategy`,
`app.backtest.custom_strategy_backtest`) is what actually trades on these
conditions: pick one option leg (ATM / OTM-by-points / OTM-by-SD strike,
call/put, buy/sell, lot count) to enter once an arbitrary entry condition
tree fires, closed by an arbitrary exit condition tree or the 3:15pm
flat-by cutoff, whichever comes first — confirmed as deliberately
single-leg for this first version (per-condition "I'll specify each test
myself" rather than a fixed multi-leg default); multi-leg custom combos
are a real but not-yet-built extension. Same dual-mode design as the VIX
+ Gap Ratio engine: one `simulate_day` drives both backtest and live.
The IV input differs by mode on purpose — backtest has no historical IV
surface to replay, so it uses the traded instrument's static `base_iv` as
a stand-in, deliberately distinct from the day's realized volatility so
`IvRegimeCondition` is actually comparing two independent numbers; live
mode uses the real option chain's solved IV at the selected strike
instead, since that genuinely exists. Reachable from **Backtest Lab** (as
a third strategy option, "Custom (Condition Builder)") and a dedicated
**Custom Strategy (Live)** page, both built on a shared row-editor
(`streamlit_pages/condition_builder.py`) — add a condition row, pick its
type and parameters from a dropdown, combine multiple rows with a single
AND/OR choice per entry/exit side (a flat list + one combinator, not a
nested expression-tree editor, matching what was actually asked for).

Entry time and expiry are both explicit choices on this engine, not
hardcoded assumptions (flagged and fixed after being asked about
directly): **entry time** is a clock time you pick (default 9:19am, the
opening candle's close — this module's original fixed behavior,
preserved as the default so nothing changes if you don't touch it), not
locked to the market open; the entry condition is still checked exactly
once, at that moment, same screener-not-trigger behavior as before.
**Expiry** is picked from the symbol's real available expiry dates
(`app.data.feed.available_expiries`) rather than a silent "always
nearest weekly" assumption that was actually wrong for every
monthly-only instrument (BANKNIFTY/FINNIFTY/MIDCPNIFTY, every stock) —
backtests take an `expiry_index` (0 = nearest, 1 = the one after that,
...) re-resolved fresh *per replayed day* via the same cadence formula
`app.data.mock_feed.available_expiries`/`_default_expiry` already use
and are tested against for every instrument's real weekly/monthly
rules; live mode instead takes one concrete calendar date, since live
only ever evaluates today. **Exit/flat-by time** got the same fix right
after, for the same reason (the force-close cutoff was silently fixed
at 3:15pm): now a chosen clock time (`flat_by`, default 3:15pm,
preserved as the default) instead of a hardcoded constant — whatever's
still open at that time closes there regardless of the exit condition,
same behavior as before, just no longer locked to one specific time.

**A fixed-time short straddle** (`app.analytics.short_straddle_time`,
`app.backtest.short_straddle_time_backtest`) — a separate, deliberately
simple strategy confirmed exactly as given: sell ATM CE + ATM PE at
2:30pm, exit both at 3:28pm, every day, no stop-loss or profit target
(holds the full window regardless of P&L, since none was requested),
choice of any listed index (NIFTY/BANKNIFTY/FINNIFTY/MIDCPNIFTY/SENSEX —
weekly *and* monthly expiry cadences both handled, via the same
`mock_feed._default_expiry` cadence formula the expiry-calendar tests
already verify). Built as its own dedicated two-leg engine rather than
forced into the single-leg custom-strategy engine or the condition
toolkit (there's no entry/exit *condition* here at all, just two clock
times) — same precedent as VIX+Gap Ratio getting its own engine instead
of being bent to fit something that doesn't match its shape. Same
dual-mode `simulate_day` design as everywhere else. The live page is
also where `app.analytics.greek_explainer` debuts: rather than showing
raw delta/gamma/theta/vega numbers and leaving the reader to interpret
them, it turns the position's *signed* Greeks (short both legs, so
position Greeks are the negative of the raw per-contract ones — short
gamma, short vega, positive/collecting theta) into plain-language
sentences about how the position reacts to the next move in the
underlying, each paired with its ₹-per-unit-move figure. Reachable from
**Backtest Lab** (as a fourth strategy option) and a dedicated **Short
Straddle (Live)** page.

```
streamlit_app.py          entry point — page nav, secrets sync, provider badge
streamlit_pages/research.py   Research Mode (option chain, analytics, commentary)
streamlit_pages/strategy.py   Strategy Command Mode (constraint form + solver)
streamlit_pages/cas.py        Futures Monitor (live NIFTY/SENSEX futures — see module docstring for the name)
streamlit_pages/strangle_system.py  Strangle Windows (2 Hour Trading Strategy paper-tracker)
streamlit_pages/opening_volume_breakout.py  Opening Volume Breakout (System 1 paper-tracker)
streamlit_pages/greeks_scenario.py  Greeks Scenario Calculator (Greeks + volatility what-if sizing aid)
streamlit_pages/backtest_lab.py  Backtest Lab (multi-day systematic backtester: OVB, VIX+Gap Ratio, Custom, Short Straddle)
streamlit_pages/vix_gap_ratio_live.py  VIX + Gap Ratio (Live) — automated paper-tracker, no manual confirmation
streamlit_pages/custom_strategy_live.py  Custom Strategy (Live) — automated paper-tracker for the condition-built engine
streamlit_pages/short_straddle_time_live.py  Short Straddle (Live) — fixed-time straddle paper-tracker + live Greeks explanations
streamlit_pages/condition_builder.py  shared "add a condition row" widget, used by Backtest Lab's Custom strategy + its live page
streamlit_pages/kite_login.py In-app "Login with Kite" panel (Research Mode) — see below
streamlit_pages/common.py     sys.path setup, Secrets->env sync, formatting helpers
requirements.txt (repo root)  what Streamlit Cloud installs — NOT backend/requirements.txt
.streamlit/config.toml        dark theme matching the Next.js palette
```

**To deploy:** on [share.streamlit.io](https://share.streamlit.io), point a
new app at this repo/branch with main file path `streamlit_app.py` (repo
root — not inside `backend/` or `streamlit_pages/`).

**Secrets** (Settings → Secrets, TOML format) — all optional, mirroring
`backend/.env.example`:

```toml
MARKET_DATA_PROVIDER = "mock"   # or "kite" for live data — see caveat below
KITE_API_KEY = ""
KITE_ACCESS_TOKEN = ""
KITE_API_SECRET = ""            # only needed to use the in-app "Login with Kite" panel below
KITE_TOTP_SECRET = ""           # optional — see "Login with Kite" below
```

Leaving these unset defaults to `mock`, same as running the backend locally
with no `.env`.

**Live refresh:** Research Mode has a "Live refresh (15s)" toggle (on by
default) that re-polls the chain and re-renders on a timer via
`st.fragment(run_every=...)` — the same 15-second polling cadence the
Next.js frontend uses, not a Kite Ticker websocket subscription (Streamlit
Cloud has no server-push mechanism for that). With `MARKET_DATA_PROVIDER=kite`
this means the numbers you see are genuinely current as of the last poll;
turn the toggle off to freeze on one snapshot (e.g. while reading the
commentary) without fighting a moving option chain.

**Kite Connect on a public app — read this before setting `MARKET_DATA_PROVIDER=kite`:**
Streamlit Community Cloud apps are public URLs by default (no built-in
per-user access control on the free tier). Two things follow from that:

1. **The daily token refresh doesn't happen on its own.** Kite access
   tokens expire every day (~6 AM IST). Research Mode has a "🔑 Login with
   Kite" panel (expander at the top of the page) that does this refresh
   in-app, without leaving the browser tab: click a Kite login link, log
   in yourself in your own browser, then paste back the resulting
   redirect URL/`request_token`. Only that short-lived, single-use code
   ever reaches the app — never your password. The token exchange itself
   calls Kite Connect's official, documented API endpoint.

   (An earlier version of this panel also offered an "Auto login" mode —
   User ID/password/TOTP submitted directly, no browser round trip. It
   was removed: that mode called Zerodha's *undocumented* login
   endpoints, which consistently 403'd when the request came from
   Streamlit Cloud's datacenter IP, so on this app's actual deployment it
   never worked — only added a dead-end option. The same automated-login
   approach still exists and still works for local, non-Cloud use via
   `backend/scripts/kite_login.py --auto`, run from your own machine.)

   A successful login updates *this running app process's* in-memory
   session and caches the access token to a small local file, dated to
   today (IST) — the next time the panel loads with no active session but
   that same-day cache still present (a script rerun, or a fresh browser
   tab reconnecting to the same running app), a "Use cached session"
   button appears so you don't have to repeat the login. Neither the
   in-memory session nor the cache can rewrite Streamlit Cloud's platform
   Secrets, and Streamlit Cloud doesn't promise the local filesystem
   survives a container restart (redeploys and idle sleep/wake cycles
   both reset it) — so a Cloud reboot or redeploy may still need a fresh
   login through the panel regardless, and a new trading day always does
   too, since Kite tokens expire daily no matter what.

   You can also skip the in-app panel entirely: run `kite_login.py`
   locally each trading morning and paste the fresh `KITE_ACCESS_TOKEN`
   into the app's Secrets panel. Whichever way, forgetting to refresh just
   means live mode goes stale (raises `KiteAuthError`, surfaced as a clean
   `st.error`, not a crash) until you do.
2. **Anyone with the app's URL can drive it against your live Kite quotes
   and read-only margin lookups** (option chain, Greeks, the "Verify Real
   Margin" button) using your API key/token — there's no order-placement
   path anywhere in this app (`PaperBroker` is simulated), so the actual
   exposure is API-quota consumption and letting strangers poke around
   your research tool, not account compromise. Still, default to `mock`
   unless you specifically want that and have thought it through.

## Key API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/instruments` | Supported indices, commodities (MCX), & F&O stocks |
| GET | `/api/data-provider` | Which feed is active — `mock` or `kite` |
| GET | `/api/expiries/{symbol}` | Expiry dates for the frontend's expiry selector (real listed dates on `kite`, illustrative cadence on `mock`) |
| GET | `/api/option-chain/{symbol}` | Option chain (mock or live Kite, per `MARKET_DATA_PROVIDER`); accepts `?expiry=YYYY-MM-DD` |
| GET | `/api/analytics/intraday/{symbol}` | Today's minute-by-minute spot price, volume, and running VWAP (powers the Research Mode chart) |
| GET | `/api/analytics/max-pain/{symbol}` | Max Pain strike & payout curve; accepts `?expiry=YYYY-MM-DD` |
| GET | `/api/analytics/pcr/{symbol}` | Put-Call Ratio (OI & volume); accepts `?expiry=YYYY-MM-DD` |
| GET | `/api/analytics/oi/{symbol}` | Per-strike OI, buildup, Smart OI, GEX; accepts `?expiry=YYYY-MM-DD` |
| GET | `/api/analytics/volatility/{symbol}` | IV grid, ATM IV, 25-delta skew; accepts `?expiry=YYYY-MM-DD` |
| GET | `/api/analytics/straddle/{symbol}` | ATM/multi-strike straddle, decay curve; accepts `?expiry=YYYY-MM-DD` |
| POST | `/api/strategy/discover` | Run the constraint solver, get top 3 strategies; accepts `"expiry"` in the request body |
| POST | `/api/backtest/run` | Minute-by-minute replay of a leg set |
| POST | `/api/execution/place-basket` | Paper-fill a multi-leg basket order |
| POST | `/api/execution/square-off` | Paper-close a basket |
| GET | `/api/execution/positions` / `/margin` | Paper broker state |
| POST | `/api/margin/live` | Real, read-only Kite margin for a leg set (no order placed) |

## Example: discovering strategies

```bash
curl -X POST http://localhost:8000/api/strategy/discover \
  -H 'Content-Type: application/json' \
  -d '{
    "symbol": "NIFTY",
    "constraints": {
      "min_probability_of_profit": 0.8,
      "min_yield_pct": 0.01,
      "max_profit_cap": 5000,
      "max_loss_cap": 3000,
      "margin_cap": 500000
    }
  }'
```

This mirrors the spec's worked example: ≥80% PoP, ≥1% yield on margin
blocked, ≤₹5,000 max profit, ≤₹3,000 max loss, ≤₹5,00,000 margin — filtered
and ranked by expected value.
