from datetime import date, datetime

from app.backtest.short_straddle_time_backtest import (
    BacktestSummary,
    TradeResult,
    live_status,
    run_backtest,
    simulate_day,
)
from app.core.black_scholes import OptionType, price as bs_price

DAY = date(2026, 1, 5)
SPOT = 24000.0
STEP = 50.0
EXPIRY_DT = datetime(2026, 2, 5, 15, 30)  # ~31 days out


def _bar(hour, minute, close):
    return (datetime(2026, 1, 5, hour, minute), close, close, close, close, 1000)


def _full_day(spot_path=None):
    """One bar per minute, 9:15 through 15:29 (375 bars) -- a complete
    trading day. ``spot_path`` optionally overrides the close at specific
    (hour, minute) points; everything else stays flat at SPOT.
    """
    spot_path = spot_path or {}
    bars = []
    for h, m in _minutes():
        close = spot_path.get((h, m), SPOT)
        bars.append(_bar(h, m, close))
    return bars


def _minutes():
    h, m = 9, 15
    for _ in range(375):
        yield h, m
        m += 1
        if m == 60:
            m = 0
            h += 1


def test_simulate_day_returns_none_when_entry_time_never_occurs():
    bars = [_bar(9, 15 + i, SPOT) for i in range(5)]  # only the first few minutes, nowhere near 2:30pm
    trade = simulate_day(bars, EXPIRY_DT, iv_proxy=0.14, lots=1, day=DAY, lot_size=75, strike_step=STEP)
    assert trade is None


def test_simulate_day_enters_at_entry_time_and_exits_at_exit_time():
    bars = _full_day()
    trade = simulate_day(bars, EXPIRY_DT, iv_proxy=0.14, lots=1, day=DAY, lot_size=75, strike_step=STEP)
    assert trade is not None
    assert trade.entry_time == datetime(2026, 1, 5, 14, 30)
    assert trade.exit_time == datetime(2026, 1, 5, 15, 28)
    assert trade.exit_reason == "exit_time"
    assert trade.is_open is False
    assert trade.strike == round(SPOT / STEP) * STEP


def test_simulate_day_entry_premiums_match_black_scholes():
    bars = _full_day()
    trade = simulate_day(bars, EXPIRY_DT, iv_proxy=0.14, lots=1, day=DAY, lot_size=75, strike_step=STEP)
    entry_ts = datetime(2026, 1, 5, 14, 30)
    t = (EXPIRY_DT - entry_ts).total_seconds() / (365.0 * 24 * 3600)
    expected_call = bs_price(SPOT, trade.strike, t, 0.065, 0.14, OptionType.CALL)
    expected_put = bs_price(SPOT, trade.strike, t, 0.065, 0.14, OptionType.PUT)
    assert trade.call.entry_premium == pytest_approx(expected_call)
    assert trade.put.entry_premium == pytest_approx(expected_put)


def pytest_approx(expected):
    import pytest

    return pytest.approx(expected, abs=0.01)


def test_simulate_day_profits_when_both_premiums_fall_by_exit():
    # Flat underlying -> pure time decay between 2:30 and 3:28 shrinks both premiums -> short straddle profits.
    bars = _full_day()
    trade = simulate_day(bars, EXPIRY_DT, iv_proxy=0.14, lots=1, day=DAY, lot_size=75, strike_step=STEP)
    assert trade.pnl_rupees > 0
    assert trade.call.current_premium < trade.call.entry_premium
    assert trade.put.current_premium < trade.put.entry_premium


def test_simulate_day_loses_on_a_sharp_rally_into_exit():
    spot_path = {(h, m): SPOT * 1.08 for h, m in _minutes() if (h, m) >= (14, 31)}
    bars = _full_day(spot_path)
    trade = simulate_day(bars, EXPIRY_DT, iv_proxy=0.14, lots=1, day=DAY, lot_size=75, strike_step=STEP)
    assert trade.pnl_rupees < 0


def test_simulate_day_still_open_when_bars_run_out_before_exit_time():
    bars = [_bar(h, m, SPOT) for h, m in _minutes() if (h, m) <= (14, 45)]
    trade = simulate_day(bars, EXPIRY_DT, iv_proxy=0.14, lots=1, day=DAY, lot_size=75, strike_step=STEP)
    assert trade.is_open is True
    assert trade.exit_time is None
    assert trade.exit_reason == "open"


def test_simulate_day_position_greeks_are_short_both_legs():
    bars = _full_day()
    trade = simulate_day(bars, EXPIRY_DT, iv_proxy=0.14, lots=1, day=DAY, lot_size=75, strike_step=STEP)
    assert trade.position_delta == -(trade.call.delta + trade.put.delta)
    assert trade.position_gamma == -(trade.call.gamma + trade.put.gamma)
    assert trade.position_theta == -(trade.call.theta + trade.put.theta)
    assert trade.position_vega == -(trade.call.vega + trade.put.vega)
    assert trade.position_gamma < 0  # short gamma
    assert trade.position_theta > 0  # collecting time decay
    assert trade.position_vega < 0  # short vega


def test_backtest_summary_aggregation():
    from app.backtest.short_straddle_time_backtest import LegMark

    leg = LegMark(OptionType.CALL, 10.0, 8.0, 0.1, 0.001, -1.0, 5.0)
    mk = lambda pnl: TradeResult(
        DAY, 24500.0, 1, datetime(2026, 1, 5, 14, 30), datetime(2026, 1, 5, 15, 28), leg, leg, "exit_time", pnl,
    )
    summary = BacktestSummary(trades=[mk(1000.0), mk(-400.0)])
    assert summary.total_trades == 2
    assert (summary.wins, summary.losses) == (1, 1)
    assert summary.total_pnl == 600.0
    assert summary.equity_curve == [1000.0, 600.0]


def test_backtest_summary_empty_is_all_zeros():
    summary = BacktestSummary(trades=[])
    assert (summary.total_trades, summary.win_rate, summary.total_pnl, summary.max_drawdown) == (0, 0.0, 0.0, 0.0)


def test_run_backtest_against_mock_feed_for_a_weekly_index(monkeypatch):
    monkeypatch.setenv("MARKET_DATA_PROVIDER", "mock")
    summary = run_backtest("NIFTY", lots=1, lookback_trading_days=8, as_of=date(2026, 6, 15))
    assert isinstance(summary, BacktestSummary)
    trade_days = {t.day for t in summary.trades}
    skip_days = {s.day for s in summary.skipped_days}
    assert trade_days.isdisjoint(skip_days)
    assert len(trade_days | skip_days) == 8


def test_run_backtest_against_mock_feed_for_a_monthly_index(monkeypatch):
    monkeypatch.setenv("MARKET_DATA_PROVIDER", "mock")
    summary = run_backtest("BANKNIFTY", lots=1, lookback_trading_days=8, as_of=date(2026, 6, 15))
    assert isinstance(summary, BacktestSummary)
    assert summary.total_trades + len(summary.skipped_days) == 8


def test_live_status_against_mock_feed(monkeypatch):
    monkeypatch.setenv("MARKET_DATA_PROVIDER", "mock")
    trade, reason = live_status("NIFTY", lots=1, as_of=date(2026, 6, 15))
    assert trade is not None
    assert reason is None
