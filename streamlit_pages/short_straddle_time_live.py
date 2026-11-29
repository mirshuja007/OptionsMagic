"""Short Straddle (Live): the automated paper-tracker for the fixed-time
short straddle (``app.analytics.short_straddle_time`` /
``app.backtest.short_straddle_time_backtest``) — sell ATM CE + ATM PE at
2:30pm, exit both at 3:28pm, every day, choice of index.

Unlike every other live page in this app, the point here isn't just the
position's status/P&L — it's the live Greeks, each explained in plain
language ("how the option reacts to the next move in the underlying"),
per the explicit request. ``app.analytics.greek_explainer`` turns the
position's signed delta/gamma/theta/vega into that explanation; this
page only renders it.

Same automated, no-manual-click design as every other live page here:
``short_straddle_time_backtest.live_status`` runs the exact same
``simulate_day`` a backtest uses, fed today's bars so far.
"""
from __future__ import annotations

import streamlit as st

from streamlit_pages.common import fmt_currency, safe_call

POLL_SECONDS = 20


def render() -> None:
    from app.data.instruments import INDICES

    st.title("Short Straddle (Live)")
    st.caption(
        "Automated paper-tracker for the fixed-time short straddle: sells ATM CE + ATM PE at 2:30pm, exits "
        "both at 3:28pm, every day, no manual confirmation — re-evaluated from live (or simulated) data on "
        "every refresh."
    )
    st.warning(
        "Paper only — nothing here places a real order. Known simplifications (see "
        "app.backtest.short_straddle_time_backtest's module docstring): option premiums and Greeks come "
        "from a Black-Scholes reprice, not real-time option-chain ticks between refreshes; no stop-loss or "
        "profit target — the position holds the full 2:30-3:28pm window regardless of P&L. Educational "
        "reference only, not investment advice."
    )

    col1, col2 = st.columns(2)
    symbol = col1.selectbox("Index", list(INDICES.keys()), key="sst_live_symbol")
    lots = col2.number_input("Lots", min_value=1, max_value=50, value=1, step=1, key="sst_live_lots")

    auto_refresh = st.toggle(f"Live refresh ({POLL_SECONDS}s)", value=True, key="sst_live_autorefresh")
    if auto_refresh:
        _live_panel(symbol, int(lots))
    else:
        _render(symbol, int(lots))


@st.fragment(run_every=f"{POLL_SECONDS}s")
def _live_panel(symbol: str, lots: int) -> None:
    _render(symbol, lots)


def _render(symbol: str, lots: int) -> None:
    from datetime import datetime

    from app.analytics.greek_explainer import explain_position_greeks
    from app.analytics.short_straddle_time import ENTRY_TIME, EXIT_TIME
    from app.core.timezone import IST
    from app.data.feed import get_active_provider
    from app.data.instruments import get_instrument

    live = get_active_provider() == "kite"
    badge = "\U0001f7e2 refreshing live" if live else "\U0001f7e0 refreshing (simulated data)"
    now = datetime.now(IST)
    st.caption(
        f"{badge} · now {now.strftime('%H:%M:%S')} IST · every {POLL_SECONDS}s · entry "
        f"{ENTRY_TIME.strftime('%H:%M')}, exit {EXIT_TIME.strftime('%H:%M')}"
    )

    from app.backtest.short_straddle_time_backtest import live_status

    try:
        trade, reason = live_status(symbol, lots=lots)
    except Exception as exc:  # noqa: BLE001 — surface any feed/auth error with context, not a raw traceback
        st.error(f"Couldn't evaluate today's setup: {exc}")
        return

    if trade is None:
        st.info(f"No position today — {reason}.")
        return

    instrument = get_instrument(symbol)

    st.divider()
    status_word = "OPEN" if trade.is_open else "CLOSED"
    st.markdown(f"**Today's position — short {trade.strike:.0f} straddle, {status_word}**")

    mcols = st.columns(3)
    mcols[0].metric("Entry time", trade.entry_time.strftime("%H:%M"))
    mcols[1].metric("Status", "Open" if trade.is_open else trade.exit_reason.replace("_", " ").title())
    mcols[2].metric("P&L", fmt_currency(trade.pnl_rupees), "live mark-to-market" if trade.is_open else "realized")

    lcols = st.columns(2)
    for col, label, leg in ((lcols[0], "Call (CE)", trade.call), (lcols[1], "Put (PE)", trade.put)):
        with col:
            with st.container(border=True):
                st.caption(label)
                ccol1, ccol2 = st.columns(2)
                ccol1.metric("Entry premium", f"{leg.entry_premium:.2f}")
                current_label = "Current premium" if trade.is_open else "Exit premium"
                ccol2.metric(current_label, f"{leg.current_premium:.2f}")

    st.divider()
    st.markdown("### Live Greeks — how this position reacts to the next move")
    explanations = explain_position_greeks(
        trade.position_delta, trade.position_gamma, trade.position_theta, trade.position_vega,
        instrument.lot_size, trade.lots, instrument.display_name,
    )
    gcols = st.columns(4)
    for col, exp in zip(gcols, explanations):
        col.metric(exp.name, f"{exp.value:+.5f}", f"₹{exp.rupee_per_unit_move:,.0f} / {exp.unit_move_label}")
    for exp in explanations:
        with st.container(border=True):
            st.markdown(f"**{exp.name}**")
            st.caption(exp.explanation)
