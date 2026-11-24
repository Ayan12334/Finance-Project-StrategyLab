from __future__ import annotations

import pytest

from strategylab.backend.simulation.buy_and_hold import SimulationInputError
from strategylab.backend.simulation.moving_average import simulate_moving_average_crossover


def row(day, opening, close):
    return {"date": day, "open": opening, "close": close}


def simulate(prior, selected, short=1, long=2, buy=50, sell=50):
    return simulate_moving_average_crossover(1000, buy, sell, short, long, prior, selected)


def test_initial_above_long_buys_at_first_selected_open_using_all_prior_records():
    prior = [row("2019-01-01", 4, 5), row("2019-01-02", 5, 7), row("2019-01-03", 7, 10)]
    selected = [row("2020-01-06", 20, 12), row("2020-01-07", 22, 13)]
    result = simulate(prior, selected)
    assert [(item["execution_date"], item["action"], item["execution_price"]) for item in result["transactions"]] == [
        ("2020-01-06", "buy", 20),
    ]
    assert len(result["daily_values"]) == 2


def test_equal_previous_averages_allow_upward_crossing_and_execute_next_selected_open():
    prior = [row("2020-01-02", 1, 4), row("2020-01-03", 1, 4)]
    selected = [row("2020-01-06", 10, 5), row("2020-01-07", 13, 6), row("2020-01-08", 14, 8)]
    result = simulate(prior, selected)
    assert [(item["execution_date"], item["decision_date"], item["action"]) for item in result["transactions"]] == [
        ("2020-01-07", "2020-01-06", "buy"),
    ]


def test_downward_crossing_sells_fraction_of_owned_shares_on_next_open():
    prior = [row("2020-01-02", 1, 4), row("2020-01-03", 1, 5)]
    selected = [row("2020-01-06", 10, 3), row("2020-01-07", 8, 2)]
    result = simulate(prior, selected, sell=40)
    assert [item["action"] for item in result["transactions"]] == ["buy", "sell"]
    assert result["transactions"][1]["execution_date"] == "2020-01-07"
    assert result["transactions"][1]["decision_date"] == "2020-01-06"
    assert result["transactions"][1]["quantity"] == pytest.approx(result["transactions"][0]["quantity"] * 0.4)


def test_equality_downward_crossing_and_later_buy_use_current_shares_and_remaining_cash():
    prior = [row("2020-01-02", 1, 4), row("2020-01-03", 1, 4)]
    selected = [
        row("2020-01-06", 10, 5),
        row("2020-01-07", 11, 5),  # Equal averages: no downward crossing yet.
        row("2020-01-08", 12, 4),  # Previous short == long permits the downward crossing.
        row("2020-01-09", 8, 4),
        row("2020-01-12", 7, 5),
        row("2020-01-13", 9, 6),
    ]
    result = simulate(prior, selected, buy=50, sell=40)
    transactions = result["transactions"]
    assert [(item["execution_date"], item["action"]) for item in transactions] == [
        ("2020-01-07", "buy"), ("2020-01-09", "sell"), ("2020-01-13", "buy"),
    ]
    assert transactions[1]["decision_date"] == "2020-01-08"
    assert transactions[1]["quantity"] == pytest.approx(transactions[0]["quantity"] * 0.4)
    expected_later_buy = (1000 - transactions[0]["transaction_value"] + transactions[1]["transaction_value"]) * 0.5
    assert transactions[2]["transaction_value"] == pytest.approx(expected_later_buy)


def test_first_readiness_on_final_day_is_valid_zero_transaction_result():
    prior = [row("2020-01-02", 1, 10)]
    selected = [row("2020-01-06", 1, 5), row("2020-01-07", 1, 20)]
    result = simulate(prior, selected, short=1, long=3)
    assert result["transactions"] == []
    assert result["remaining_cash"] == 1000
    assert result["metrics"]["number_of_transactions"] == 0
    assert result["metrics"]["percentage_return"] == 0
    assert any("final selected day" in warning for warning in result["warnings"])


def test_final_day_signal_is_not_executed_outside_selected_period():
    prior = [row("2020-01-02", 1, 4), row("2020-01-03", 1, 4)]
    selected = [row("2020-01-06", 9, 4), row("2020-01-07", 99, 6)]
    result = simulate(prior, selected)
    assert result["transactions"] == []
    assert result["daily_values"][-1]["trading_date"] == "2020-01-07"
    assert any("final selected day" in warning for warning in result["warnings"])


def test_future_rows_do_not_affect_indicators_or_results():
    prior = [row("2020-01-02", 1, 4), row("2020-01-03", 1, 4)]
    selected = [row("2020-01-06", 10, 5), row("2020-01-07", 11, 6)]
    future = [row("2020-01-08", 1, 100000), row("2020-01-09", 1, 0.01)]
    base = simulate(prior, selected)
    with_future_in_wrong_input = simulate(prior + future, selected)
    assert with_future_in_wrong_input["transactions"] == base["transactions"]
    assert with_future_in_wrong_input["daily_values"] == base["daily_values"]
    assert with_future_in_wrong_input["metrics"] == base["metrics"]


@pytest.mark.parametrize("short,long", [(True, 30), (1.0, 30), (0, 30), (3, 3), (1, 999)])
def test_invalid_windows_are_rejected(short, long):
    prior = [row("2020-01-02", 1, 4), row("2020-01-03", 1, 5)]
    selected = [row("2020-01-06", 10, 3), row("2020-01-07", 8, 2)]
    with pytest.raises(SimulationInputError):
        simulate(prior, selected, short=short, long=long)
