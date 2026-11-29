"""Fixed-time short straddle: sell ATM CE + ATM PE at a fixed clock time
every day, exit both legs at a fixed later clock time (or end of day,
whichever comes first) — a deliberately simple, two-leg, time-triggered
strategy. Distinct from everything else in ``app.analytics``: there is
no entry/exit *condition* here at all (see ``app.analytics.conditions``
for that toolkit) — just two clock times, confirmed exactly as given
("SELL ATM PE & CE at 2:30pm and exit at 3:28pm every day"). Distinct
from ``app.analytics.custom_strategy`` too: this is always exactly two
legs (short call + short put, same strike, same lot count), never a
single leg.

Confirmed/assumed rule set:
  * Strike: ATM at the moment of entry (nearest strike to spot at
    exactly 2:30pm), not re-selected later in the day.
  * No stop-loss or profit target — holds for the full 2:30-3:28pm
    window regardless of intervening P&L, since none was requested;
    flagged here rather than silently invented.
  * Works across any of this platform's listed indices (NIFTY,
    BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX) per the explicit "choice
    of index" request — not NIFTY-only like the VIX+Gap Ratio strategy.
"""
from __future__ import annotations

from datetime import time

ENTRY_TIME = time(14, 30)
EXIT_TIME = time(15, 28)


def atm_strike(spot: float, strike_step: float) -> float:
    return round(spot / strike_step) * strike_step
