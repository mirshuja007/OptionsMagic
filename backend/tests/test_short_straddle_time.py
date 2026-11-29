from app.analytics.short_straddle_time import ENTRY_TIME, EXIT_TIME, atm_strike


def test_entry_before_exit():
    assert ENTRY_TIME < EXIT_TIME


def test_atm_strike_rounds_to_nearest_step():
    assert atm_strike(24037.0, 50.0) == 24050.0
    assert atm_strike(24012.0, 50.0) == 24000.0
