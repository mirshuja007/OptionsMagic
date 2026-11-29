"""Backtest *and* live paper-trading engine for the fixed-time short
straddle (``app.analytics.short_straddle_time``): sell ATM CE + ATM PE at
``ENTRY_TIME``, exit both at ``EXIT_TIME``, same strike, same lot count,
every day, across any supported index.

Same dual-mode design as every other backtest engine in this app: one
``simulate_day``, fed a complete day's bars for a backtest, or *today's
bars so far* for the live page — one rule engine, so the two can't drift
apart.

Known simplifications, documented rather than hidden:
  * No real historical option premium for the exact entry moment — every
    premium (entry and every later mark, including the live Greeks) is a
    Black-Scholes reprice of the underlying's real/simulated minute
    path, same convention as the custom-strategy / VIX+Gap Ratio engines.
  * Position Greeks (delta/gamma/theta/vega) are derived from this same
    Black-Scholes model, not sourced from a live option-chain quote —
    live mode uses the real chain's solved IV at the ATM strike as the
    model's volatility input (see ``live_status``), same asymmetry as
    ``custom_strategy_backtest``.
  * No stop-loss or profit target — holds the full entry-to-exit window
    regardless of intervening P&L, since none was requested.
  * Expiry is resolved by the same cadence formula
    ``app.data.mock_feed._default_expiry`` already uses (and is tested
    against) for every instrument's weekly/monthly expiry rules — not a
    real listed-contract lookup, since a backtest replay has no reason to
    care which exact contract traded, only how many days remained to
    expiry (see that module's and the VIX+Gap Ratio engine's docstrings
    for why Black-Scholes reprice makes the exact contract moot anyway).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time

from app.analytics.short_straddle_time import ENTRY_TIME, EXIT_TIME, atm_strike
from app.core.black_scholes import Greeks, OptionType, greeks as bs_greeks, price as bs_price

MinuteBar = tuple[datetime, float, float, float, float, int]
RISK_FREE_RATE = 0.065
_COMPLETE_DAY_CUTOFF = time(15, 25)  # a day's last bar at/after this is treated as "a full session happened"


def _find_bar_at_or_after(bars: list[MinuteBar], target: time) -> int | None:
    for i, bar in enumerate(bars):
        if bar[0].time() >= target:
            return i
    return None


@dataclass(frozen=True)
class LegMark:
    option_type: OptionType
    entry_premium: float
    current_premium: float  # live mark while open; frozen at the exit price once closed
    delta: float
    gamma: float
    theta: float
    vega: float


@dataclass(frozen=True)
class TradeResult:
    day: date
    strike: float
    lots: int
    entry_time: datetime
    exit_time: datetime | None
    call: LegMark
    put: LegMark
    exit_reason: str  # "exit_time" | "eod" | "open"
    pnl_rupees: float

    @property
    def is_open(self) -> bool:
        return self.exit_reason == "open"

    @property
    def position_delta(self) -> float:
        return -(self.call.delta + self.put.delta)  # short both legs

    @property
    def position_gamma(self) -> float:
        return -(self.call.gamma + self.put.gamma)

    @property
    def position_theta(self) -> float:
        return -(self.call.theta + self.put.theta)

    @property
    def position_vega(self) -> float:
        return -(self.call.vega + self.put.vega)


@dataclass(frozen=True)
class DaySkip:
    day: date
    reason: str  # "no_data" | "entry_time_not_in_bars"


@dataclass(frozen=True)
class BacktestSummary:
    trades: list[TradeResult]
    skipped_days: list[DaySkip] = field(default_factory=list)

    @property
    def total_trades(self) -> int:
        return len(self.trades)

    @property
    def wins(self) -> int:
        return sum(1 for t in self.trades if t.pnl_rupees > 0)

    @property
    def losses(self) -> int:
        return sum(1 for t in self.trades if t.pnl_rupees <= 0)

    @property
    def win_rate(self) -> float:
        return self.wins / self.total_trades if self.total_trades else 0.0

    @property
    def total_pnl(self) -> float:
        return round(sum(t.pnl_rupees for t in self.trades), 2)

    @property
    def avg_pnl(self) -> float:
        return round(self.total_pnl / self.total_trades, 2) if self.total_trades else 0.0

    @property
    def equity_curve(self) -> list[float]:
        curve, running = [], 0.0
        for t in self.trades:
            running += t.pnl_rupees
            curve.append(round(running, 2))
        return curve

    @property
    def max_drawdown(self) -> float:
        curve = self.equity_curve
        if not curve:
            return 0.0
        peak, worst = float("-inf"), 0.0
        for v in curve:
            peak = max(peak, v)
            worst = min(worst, v - peak)
        return round(worst, 2)


def simulate_day(
    bars: list[MinuteBar],
    expiry_dt: datetime,
    iv_proxy: float,
    lots: int,
    day: date,
    lot_size: int,
    strike_step: float,
) -> TradeResult | None:
    """Pure function: no feed calls. Fed a full day's bars this always
    resolves to a closed trade (or ``None`` if ``ENTRY_TIME`` never
    occurs in ``bars`` at all); fed only *part* of a day's bars (today,
    so far), the returned ``TradeResult`` may still be ``is_open`` —
    the live paper-tracker's exact state at the moment the bars run out.
    """
    if not bars:
        return None

    entry_idx = _find_bar_at_or_after(bars, ENTRY_TIME)
    if entry_idx is None:
        return None

    entry_ts, spot_entry = bars[entry_idx][0], bars[entry_idx][4]
    strike = atm_strike(spot_entry, strike_step)

    def _mark(spot: float, ts: datetime) -> tuple[float, float, Greeks, Greeks]:
        t = max((expiry_dt - ts).total_seconds() / (365.0 * 24 * 3600), 1e-6)
        call_premium = bs_price(spot, strike, t, RISK_FREE_RATE, iv_proxy, OptionType.CALL)
        put_premium = bs_price(spot, strike, t, RISK_FREE_RATE, iv_proxy, OptionType.PUT)
        call_g = bs_greeks(spot, strike, t, RISK_FREE_RATE, iv_proxy, OptionType.CALL)
        put_g = bs_greeks(spot, strike, t, RISK_FREE_RATE, iv_proxy, OptionType.PUT)
        return call_premium, put_premium, call_g, put_g

    call_entry_premium, put_entry_premium, call_g, put_g = _mark(spot_entry, entry_ts)
    call_current_premium, put_current_premium = call_entry_premium, put_entry_premium
    exit_time: datetime | None = None
    exit_reason = "open"

    for ts, _o, _h, _l, c, _v in bars[entry_idx + 1:]:
        call_current_premium, put_current_premium, call_g, put_g = _mark(c, ts)
        if ts.time() >= EXIT_TIME:
            exit_time, exit_reason = ts, "exit_time"
            break
    else:
        if bars[-1][0].time() >= _COMPLETE_DAY_CUTOFF:
            exit_time, exit_reason = bars[-1][0], "eod"  # a full session with no exact EXIT_TIME bar (gap/holiday-shortened data)

    entry_credit = call_entry_premium + put_entry_premium
    current_debit = call_current_premium + put_current_premium
    pnl_rupees = round((entry_credit - current_debit) * lot_size * lots, 2)

    return TradeResult(
        day=day, strike=strike, lots=lots, entry_time=entry_ts, exit_time=exit_time,
        call=LegMark(OptionType.CALL, round(call_entry_premium, 2), round(call_current_premium, 2),
                     call_g.delta, call_g.gamma, call_g.theta, call_g.vega),
        put=LegMark(OptionType.PUT, round(put_entry_premium, 2), round(put_current_premium, 2),
                    put_g.delta, put_g.gamma, put_g.theta, put_g.vega),
        exit_reason=exit_reason, pnl_rupees=pnl_rupees,
    )


def run_backtest(symbol: str, lots: int = 1, lookback_trading_days: int = 20, as_of: date | None = None) -> BacktestSummary:
    """Backtest over the last ``lookback_trading_days`` completed trading
    days before ``as_of`` (default today). Uses the instrument's static
    ``base_iv`` as the IV proxy (see module docstring).
    """
    from app.analytics.opening_volume_breakout import prior_trading_days
    from app.data.feed import minute_ohlc_series
    from app.data.instruments import get_instrument
    from app.data.mock_feed import _default_expiry

    instrument = get_instrument(symbol)
    as_of = as_of or date.today()
    days = prior_trading_days(as_of, n=lookback_trading_days)

    trades: list[TradeResult] = []
    skipped: list[DaySkip] = []

    for day in days:
        try:
            bars = minute_ohlc_series(symbol, session_date=day)
        except Exception:  # noqa: BLE001 — a failed fetch skips the day, not a crash
            bars = []
        if not bars:
            skipped.append(DaySkip(day, "no_data"))
            continue

        expiry_dt = datetime.combine(_default_expiry(instrument, day), instrument.session_end)
        trade = simulate_day(bars, expiry_dt, instrument.base_iv, lots, day, instrument.lot_size, instrument.strike_step)
        (trades if trade is not None else skipped).append(trade if trade is not None else DaySkip(day, "entry_time_not_in_bars"))

    return BacktestSummary(trades=trades, skipped_days=skipped)


def live_status(symbol: str, lots: int = 1, as_of: date | None = None) -> tuple[TradeResult | None, str | None]:
    """Today's status, freshly re-evaluated every call: ``(trade, reason)``.
    Fed through the exact same ``simulate_day`` a backtest uses, just with
    today's bars so far. Uses the real live chain's solved IV at the ATM
    strike where available (not the backtest's ``base_iv`` proxy).
    """
    from app.data.feed import generate_option_chain, minute_ohlc_series
    from app.data.instruments import get_instrument
    from app.data.mock_feed import _default_expiry

    today = as_of or date.today()
    instrument = get_instrument(symbol)

    try:
        bars = minute_ohlc_series(symbol, session_date=today)
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    if not bars:
        return None, "no price data yet today"

    entry_idx = _find_bar_at_or_after(bars, ENTRY_TIME)
    if entry_idx is None:
        return None, f"entry time ({ENTRY_TIME.strftime('%H:%M')}) hasn't been reached yet today"

    expiry_dt = datetime.combine(_default_expiry(instrument, today), instrument.session_end)
    spot_entry = bars[entry_idx][4]
    strike = atm_strike(spot_entry, instrument.strike_step)

    try:
        chain = generate_option_chain(symbol)
        row = min(chain.rows, key=lambda r: abs(r.strike - strike))
        iv_proxy = (row.call.iv + row.put.iv) / 2.0
    except Exception:  # noqa: BLE001 — fall back to the backtest proxy if the live chain isn't available
        iv_proxy = instrument.base_iv

    trade = simulate_day(bars, expiry_dt, iv_proxy, lots, today, instrument.lot_size, instrument.strike_step)
    return (trade, None) if trade is not None else (None, f"entry time ({ENTRY_TIME.strftime('%H:%M')}) hasn't been reached yet today")
