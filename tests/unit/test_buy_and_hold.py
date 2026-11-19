from __future__ import annotations

import math

import pytest

from strategylab.backend.simulation.buy_and_hold import SimulationInputError, simulate_buy_and_hold


def test_partial_buy_uses_open_keeps_cash_and_marks_holdings_to_each_close():
    result = simulate_buy_and_hold(
        1000,
        50,
        [
            {"date": "2024-01-02", "open": 10, "close": 12},
            {"date": "2024-01-03", "open": 11, "close": 11},
            {"date": "2024-01-04", "open": 13, "close": 15},
        ],
    )

    assert result.quantity == 50
    assert result.remaining_cash == 500
    assert [item.investment_value for item in result.daily_values] == [1100, 1050, 1250]
    assert [item.holdings_value for item in result.daily_values] == [600, 550, 750]
    assert len(result.transactions) == 1
    assert result.transactions[0].execution_date == "2024-01-02"
    assert result.transactions[0].action == "buy"
    assert result.transactions[0].execution_price == 10
    assert result.transactions[0].transaction_value == 500
    assert result.transactions[0].fee == 0


def test_metrics_use_initial_cash_first_day_return_and_population_volatility():
    result = simulate_buy_and_hold(
        1000,
        50,
        [
            {"date": "2024-01-02", "open": 10, "close": 12},
            {"date": "2024-01-03", "open": 11, "close": 11},
            {"date": "2024-01-04", "open": 13, "close": 15},
        ],
    )
    # Independent hand calculation: E=[1100,1050,1250], r=[0.1,-1/22,4/21-1].
    daily_returns = [0.1, 1050 / 1100 - 1, 1250 / 1050 - 1]
    mean_return = sum(daily_returns) / 3
    expected_volatility = 100 * math.sqrt(sum((value - mean_return) ** 2 for value in daily_returns) / 3)

    assert result.metrics["final_investment_value"] == 1250
    assert result.metrics["profit_loss"] == 250
    assert result.metrics["percentage_return"] == 25
    assert result.metrics["maximum_drawdown"] == pytest.approx(100 * (1 - 1050 / 1100))
    assert result.metrics["daily_volatility"] == pytest.approx(expected_volatility)
    assert result.metrics["total_fees"] == 0
    assert result.metrics["number_of_transactions"] == 1


def test_full_allocation_fractional_shares_gap_down_and_retained_holding():
    result = simulate_buy_and_hold(
        1000,
        100,
        [
            {"date": "2024-01-02", "open": 3, "close": 2.4},
            {"date": "2024-01-03", "open": 2.2, "close": 1.5},
        ],
    )
    assert result.quantity == pytest.approx(1000 / 3)
    assert result.remaining_cash == 0
    assert result.daily_values[0].investment_value == pytest.approx(800)
    assert result.daily_values[1].investment_value == pytest.approx(500)
    assert result.transactions[0].execution_price == 3
    assert len(result.transactions) == 1  # No terminal liquidation event.
    assert result.metrics["maximum_drawdown"] == pytest.approx(50)


def test_flat_prices_have_zero_portfolio_return_and_volatility():
    result = simulate_buy_and_hold(
        75,
        25,
        [
            {"date": "2024-02-01", "open": 5, "close": 5},
            {"date": "2024-02-02", "open": 9, "close": 5},
        ],
    )
    assert result.daily_values[0].investment_value == 75
    assert result.metrics["percentage_return"] == 0
    assert result.metrics["daily_volatility"] == 0
    assert result.metrics["maximum_drawdown"] == 0


@pytest.mark.parametrize(
    ("balance", "percentage"),
    [
        (0, 50),
        (-1, 50),
        (math.inf, 50),
        (True, 50),
        (100, 0),
        (100, 100.01),
        (100, math.nan),
        (100, False),
    ],
)
def test_invalid_balance_or_allocation_is_rejected(balance, percentage):
    with pytest.raises(SimulationInputError):
        simulate_buy_and_hold(balance, percentage, [{"date": "2024-01-01", "open": 1, "close": 1}] * 2)


@pytest.mark.parametrize("bad_open", [None, 0, -1, math.nan, math.inf, True])
def test_invalid_prices_are_rejected(bad_open):
    with pytest.raises(SimulationInputError):
        simulate_buy_and_hold(
            100,
            50,
            [
                {"date": "2024-01-02", "open": bad_open, "close": 1},
                {"date": "2024-01-03", "open": 1, "close": 1},
            ],
        )


def test_duplicate_or_unsorted_dates_and_context_records_are_not_silently_used():
    records = [
        {"date": "2019-12-31", "open": 1, "close": 100},
        {"date": "2020-01-02", "open": 10, "close": 11},
        {"date": "2020-01-03", "open": 11, "close": 12},
    ]
    selected = records[1:]
    result = simulate_buy_and_hold(100, 50, selected)
    assert len(result.daily_values) == 2
    assert result.transactions[0].execution_date == "2020-01-02"
    assert result.daily_values[0].investment_value == pytest.approx(105)
    with pytest.raises(SimulationInputError, match="chronological"):
        simulate_buy_and_hold(100, 50, [selected[1], selected[0]])
    with pytest.raises(SimulationInputError, match="chronological"):
        simulate_buy_and_hold(100, 50, [selected[0], selected[0]])


def test_future_records_outside_selected_interval_are_excluded_by_period_selection():
    selected = [
        {"date": "2024-01-02", "open": 10, "close": 11},
        {"date": "2024-01-03", "open": 12, "close": 13},
    ]
    all_records = selected + [{"date": "2024-01-04", "open": 200, "close": 500}]
    selected_period = [record for record in all_records if "2024-01-02" <= record["date"] <= "2024-01-03"]
    expected = simulate_buy_and_hold(100, 40, selected)
    actual = simulate_buy_and_hold(100, 40, selected_period)
    assert actual.daily_values == expected.daily_values
    assert actual.metrics == expected.metrics

