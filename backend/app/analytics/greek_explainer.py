"""Plain-language Greek explanations for a live options position — not
just the raw delta/gamma/theta/vega numbers, but what each one means for
how the position reacts to the next move in the underlying. Requested
explicitly ("how the option reacts according to the underlying index
movement"), not left as bare numbers for the user to interpret alone.

Works on *position* Greeks — already signed and scaled for the actual
side/quantity held (short vs long, lot_size x lots) — not raw
per-contract Black-Scholes Greeks, since "you gain/lose ₹X" only makes
sense once the side is baked in. ``app.backtest.short_straddle_time_backtest``
computes the signed position Greeks for its short-call/short-put
straddle and passes them in here.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GreekExplanation:
    name: str
    value: float  # position Greek, already signed (short = negative of the raw per-contract Greek)
    rupee_per_unit_move: float  # value * lot_size * lots
    unit_move_label: str
    explanation: str


def explain_position_greeks(
    delta: float, gamma: float, theta: float, vega: float, lot_size: int, lots: int, index_label: str,
) -> list[GreekExplanation]:
    """``delta``/``gamma``/``theta``/``vega`` are the *position's* Greeks
    (e.g. ``TradeResult.position_delta`` etc. for a short straddle) —
    already net of both legs and signed for the side actually held.
    """
    qty = lot_size * lots
    delta_rupees = delta * qty
    gamma_rupees = gamma * qty
    theta_rupees = theta * qty
    vega_rupees = vega * qty

    delta_dir = "gain" if delta_rupees >= 0 else "lose"
    theta_dir = "gaining" if theta_rupees >= 0 else "losing"
    vega_dir = "costs" if vega_rupees < 0 else "benefits"

    if gamma_rupees < 0:
        gamma_text = (
            f"Gamma is negative ({gamma:+.5f}) — the signature risk of a short-options position. As "
            f"{index_label} moves away from the strike in *either* direction, delta itself shifts by about "
            f"{abs(gamma):.5f} per 1-point move, so losses accelerate the farther the index runs. This "
            "position wants the index to stay roughly where it is, not trend."
        )
    else:
        gamma_text = (
            f"Gamma is {gamma:+.5f} — delta (above) shifts by about this much for every 1-point move in "
            f"{index_label}, i.e. how fast the position's directional exposure itself changes as the index moves."
        )

    return [
        GreekExplanation(
            "Delta", delta, delta_rupees, f"1-point move in {index_label}",
            f"Net position delta is {delta:+.5f} — a 1-point move in {index_label} would currently {delta_dir} "
            f"you about ₹{abs(delta_rupees):,.0f}. Near zero means the position is roughly direction-neutral "
            "right now; an ATM short straddle starts this way and drifts off-neutral as the index moves away "
            "from the strike (see Gamma).",
        ),
        GreekExplanation("Gamma", gamma, gamma_rupees, f"1-point move in {index_label}", gamma_text),
        GreekExplanation(
            "Theta", theta, theta_rupees, "1 day of time passing",
            f"Theta is {theta:+.5f}/day (₹{theta_rupees:,.0f}/day) — holding one more day, nothing else "
            f"changing, means {theta_dir} roughly ₹{abs(theta_rupees):,.0f} from time decay alone. This is the "
            "main reason a short straddle is held at all: you collected the premium, and it erodes in your favor "
            "every day that passes.",
        ),
        GreekExplanation(
            "Vega", vega, vega_rupees, "1 percentage point change in implied volatility",
            f"Vega is {vega:+.5f} (₹{vega_rupees:,.0f} per 1-point IV move) — a 1 percentage point *rise* in "
            f"implied volatility {vega_dir} you about ₹{abs(vega_rupees):,.0f}; a 1-point *fall* does the "
            "opposite. Selling premium is a bet that IV falls or holds steady, not that it spikes.",
        ),
    ]
