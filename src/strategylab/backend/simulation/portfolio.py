from __future__ import annotations

import math
from datetime import date
from statistics import pstdev
from typing import Any

from .buy_and_hold import (
    FLOAT_ABS_TOLERANCE,
    FLOAT_REL_TOLERANCE,
    METRIC_DESCRIPTIONS,
    SimulationInputError,
    _checked,
    _finite_number,
)


def simulate_portfolio(
    strategy: str,
    starting_balance: Any,
    buy_percentage: Any,
    sell_percentage: Any,
    records: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    executions: dict[str, list[tuple[str, str | None]]] | None = None,
    settings: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Apply dated opening executions and value one independent cash/share portfolio."""
    balance = _finite_number(starting_balance, "Starting balance")
    buy_pct = _finite_number(buy_percentage, "Buy percentage")
    sell_pct = _finite_number(sell_percentage, "Sell percentage")
    if balance <= 0:
        raise SimulationInputError("Starting balance must be greater than zero.")
    if not 0 < buy_pct <= 100 or not 0 < sell_pct <= 100:
        raise SimulationInputError("Buy and sell percentages must be greater than 0 and at most 100.")
    if not isinstance(records, (list, tuple)) or len(records) < 2:
        raise SimulationInputError("Choose at least two selected trading records.")

    selected: list[tuple[str, float, float]] = []
    previous_day: date | None = None
    for index, record in enumerate(records):
        if not isinstance(record, dict) or not isinstance(record.get("date"), str):
            raise SimulationInputError(f"Trading record {index} has an invalid date.")
        try:
            trading_day = date.fromisoformat(record["date"])
        except ValueError as error:
            raise SimulationInputError(f"Trading record {index} has an invalid date.") from error
        if trading_day.isoformat() != record["date"] or (previous_day and trading_day <= previous_day):
            raise SimulationInputError("Trading dates must be ISO-formatted, unique, and chronological.")
        previous_day = trading_day
        opening = _finite_number(record.get("open"), f"Opening price on {record['date']}")
        closing = _finite_number(record.get("close"), f"Closing price on {record['date']}")
        if opening <= 0 or closing <= 0:
            raise SimulationInputError("Selected opening and closing prices must be greater than zero.")
        selected.append((record["date"], opening, closing))

    actions_by_date = executions or {}
    cash = balance
    quantity = 0.0
    fees = 0.0
    transactions: list[dict[str, Any]] = []
    daily_values: list[dict[str, Any]] = []
    for trading_date, opening, closing in selected:
        for action, decision_date in actions_by_date.get(trading_date, []):
            if action == "buy" and cash > 0:
                spend = _checked(cash * buy_pct / 100.0, "Purchase value")
                purchased = _checked(spend / opening, "Purchase quantity")
                value = _checked(purchased * opening, "Purchase value")
                if purchased > 0 and value > 0:
                    next_cash = _checked(cash - value, "Remaining cash")
                    tolerance = FLOAT_ABS_TOLERANCE + FLOAT_REL_TOLERANCE * max(1.0, abs(cash), abs(value))
                    if next_cash < -tolerance or not math.isclose(value, spend, rel_tol=FLOAT_REL_TOLERANCE, abs_tol=FLOAT_ABS_TOLERANCE):
                        raise SimulationInputError("The purchase does not reconcile to the selected allocation.")
                    cash = max(0.0, next_cash)
                    quantity = _checked(quantity + purchased, "Owned quantity")
                    transaction = {"execution_date": trading_date, "action": "buy", "quantity": purchased, "execution_price": opening, "transaction_value": value, "fee": 0.0}
                    if decision_date is not None:
                        transaction["decision_date"] = decision_date
                    transactions.append(transaction)
            elif action == "sell" and quantity > 0:
                sold = _checked(quantity * sell_pct / 100.0, "Sale quantity")
                value = _checked(sold * opening, "Sale value")
                if sold > 0 and value > 0:
                    quantity = max(0.0, quantity - sold)
                    cash = _checked(cash + value, "Remaining cash")
                    transaction = {"execution_date": trading_date, "action": "sell", "quantity": sold, "execution_price": opening, "transaction_value": value, "fee": 0.0}
                    if decision_date is not None:
                        transaction["decision_date"] = decision_date
                    transactions.append(transaction)
        holdings_value = _checked(quantity * closing, f"Holdings value on {trading_date}")
        investment_value = _checked(cash + holdings_value, f"Investment value on {trading_date}")
        daily_values.append({"trading_date": trading_date, "cash": cash, "quantity": quantity, "holdings_value": holdings_value, "investment_value": investment_value})

    returns = [daily_values[0]["investment_value"] / balance - 1.0]
    for previous, current in zip(daily_values, daily_values[1:]):
        if previous["investment_value"] <= 0:
            raise SimulationInputError("Daily portfolio return is undefined because prior investment value is not positive.")
        returns.append(current["investment_value"] / previous["investment_value"] - 1.0)
    if not all(math.isfinite(value) for value in returns):
        raise SimulationInputError("Daily portfolio returns are outside the supported numeric range.")

    peak = balance
    drawdown = 0.0
    for item in daily_values:
        peak = max(peak, item["investment_value"])
        drawdown = max(drawdown, 1.0 - item["investment_value"] / peak)
    final_value = daily_values[-1]["investment_value"]
    try:
        volatility = 100.0 * pstdev(returns)
    except (OverflowError, ValueError) as error:
        raise SimulationInputError("Daily volatility is outside the supported numeric range.") from error
    metrics = {
        "final_investment_value": final_value,
        "profit_loss": final_value - balance,
        "percentage_return": 100.0 * (final_value / balance - 1.0),
        "maximum_drawdown": 100.0 * max(0.0, drawdown),
        "daily_volatility": volatility,
        "total_fees": fees,
        "number_of_transactions": float(len(transactions)),
    }
    for key, value in metrics.items():
        _checked(value, key)
    return {
        "strategy": strategy,
        "starting_balance": balance,
        "buy_percentage": buy_pct,
        "sell_percentage": sell_pct if strategy == "moving_average_crossover" else None,
        "fee_percentage": 0.0,
        "remaining_cash": cash,
        "quantity": quantity,
        "daily_values": daily_values,
        "transactions": transactions,
        "metrics": metrics,
        "settings": dict(settings or {}),
        "warnings": list(warnings or []),
        "metric_descriptions": METRIC_DESCRIPTIONS.copy(),
    }
