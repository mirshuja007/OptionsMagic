from app.analytics.greek_explainer import explain_position_greeks


def test_returns_all_four_greeks_in_order():
    rows = explain_position_greeks(
        delta=-0.1, gamma=-0.0008, theta=13.0, vega=-54.0, lot_size=75, lots=1, index_label="NIFTY",
    )
    assert [r.name for r in rows] == ["Delta", "Gamma", "Theta", "Vega"]


def test_rupee_values_scale_by_lot_size_and_lots():
    rows = explain_position_greeks(
        delta=-0.1, gamma=-0.0008, theta=13.0, vega=-54.0, lot_size=75, lots=2, index_label="NIFTY",
    )
    delta_row = next(r for r in rows if r.name == "Delta")
    assert delta_row.rupee_per_unit_move == -0.1 * 75 * 2


def test_negative_gamma_explanation_calls_out_short_options_risk():
    rows = explain_position_greeks(
        delta=0.0, gamma=-0.0008, theta=13.0, vega=-54.0, lot_size=75, lots=1, index_label="BANKNIFTY",
    )
    gamma_row = next(r for r in rows if r.name == "Gamma")
    assert "short-options position" in gamma_row.explanation


def test_positive_theta_reads_as_gaining_from_decay():
    rows = explain_position_greeks(
        delta=0.0, gamma=-0.0008, theta=13.0, vega=-54.0, lot_size=75, lots=1, index_label="NIFTY",
    )
    theta_row = next(r for r in rows if r.name == "Theta")
    assert "gaining" in theta_row.explanation


def test_negative_vega_reads_as_costing_on_iv_rise():
    rows = explain_position_greeks(
        delta=0.0, gamma=-0.0008, theta=13.0, vega=-54.0, lot_size=75, lots=1, index_label="NIFTY",
    )
    vega_row = next(r for r in rows if r.name == "Vega")
    assert "costs you" in vega_row.explanation
