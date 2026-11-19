from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date
from statistics import pstdev
from typing import Any


CALCULATION_VERSION = "buy-and-hold-1"
ENGINE_VERSION = "pure-python-1"
FLOAT_REL_TOLERANCE = 1e-12
FLOAT_ABS_TOLERANCE = 1e-12
METRIC_DESCRIPTIONS = {
    "final_investment_value": "Cash plus retained holdings at the final selected close.",
    "profit_loss": "Final investment value minus starting cash.",
    "percentage_return": "Full-period return; not annualised.",
    "maximum_drawdown": "Largest peak-to-trough loss magnitude, including starting cash as the initial peak.",
    "daily_volatility": "Population standard deviation of daily portfolio returns (ddof=0), including the first selected day's return from starting cash.",
    "total_fees": "Fees actually charged; the fixed fee is zero per cent.",
    "number_of_transactions": "Executed purchases and sales; the initial purchase counts as one.",
}


class SimulationInputError(ValueError):
    pass


@dataclass(frozen=True)
class InvestmentValue:
    trading_date: str
    cash: float
    quantity: float
    holdings_value: float
    investment_value: float


@dataclass(frozen=True)
class Transaction:
    execution_date: str
    action: str
    quantity: float
    execution_price: float
    transaction_value: float
    fee: float


@dataclass(frozen=True)
class SimulationResult:
    strategy: str
    starting_balance: float
    buy_percentage: float
    fee_percentage: float
    remaining_cash: float
    quantity: float
    daily_values: tuple[InvestmentValue, ...]
    transactions: tuple[Transaction, ...]
    metrics: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "starting_balance": self.starting_balance,
            "buy_percentage": self.buy_percentage,
            "fee_percentage": self.fee_percentage,
            "remaining_cash": self.remaining_cash,
            "quantity": self.quantity,
            "daily_values": [asdict(value) for value in self.daily_values],
            "transactions": [asdict(transaction) for transaction in self.transactions],
            "metrics": self.metrics.copy(),
        }


def _finite_number(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SimulationInputError(f"{field_name} must be a number.")
    try:
        number = float(value)
    except OverflowError as error:
        raise SimulationInputError(f"{field_name} is outside the supported numeric range.") from error
    if not math.isfinite(number):
        raise SimulationInputError(f"{field_name} must be finite.")
    return number


def _checked(value: float, field_name: str) -> float:
    if not math.isfinite(value):
        raise SimulationInputError(f"{field_name} is outside the supported numeric range.")
    return value


def simulate_buy_and_hold(
    starting_balance: Any,
    buy_percentage: Any,
    records: list[dict[str, Any]] | tuple[dict[str, Any], ...],
) -> SimulationResult:
    balance = _finite_number(starting_balance, "Starting balance")
    percentage = _finite_number(buy_percentage, "Buy percentage")
    if balance <= 0:
        raise SimulationInputError("Starting balance must be greater than zero.")
    if not 0 < percentage <= 100:
        raise SimulationInputError("Buy percentage must be greater than 0 and at most 100.")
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
        opening_price = _finite_number(record.get("open"), f"Opening price on {record['date']}")
        closing_price = _finite_number(record.get("close"), f"Closing price on {record['date']}")
        if opening_price <= 0 or closing_price <= 0:
            raise SimulationInputError("Selected opening and closing prices must be greater than zero.")
        selected.append((record["date"], opening_price, closing_price))

    first_date, opening_price, _first_close = selected[0]
    buy_value = _checked(balance * percentage / 100.0, "Purchase value")
    quantity = _checked(buy_value / opening_price, "Purchase quantity")
    purchase_value = _checked(quantity * opening_price, "Purchase value")
    cash = _checked(balance - purchase_value, "Remaining cash")
    tolerance = FLOAT_ABS_TOLERANCE + FLOAT_REL_TOLERANCE * max(1.0, abs(balance), abs(purchase_value))
    if cash < -tolerance or not math.isclose(purchase_value, buy_value, rel_tol=FLOAT_REL_TOLERANCE, abs_tol=FLOAT_ABS_TOLERANCE):
        raise SimulationInputError("The purchase does not reconcile to the selected allocation.")
    if cash < 0:
        cash = 0.0

    daily_values: list[InvestmentValue] = []
    for trading_date, _open, closing_price in selected:
        holdings_value = _checked(quantity * closing_price, f"Holdings value on {trading_date}")
        investment_value = _checked(cash + holdings_value, f"Investment value on {trading_date}")
        daily_values.append(InvestmentValue(trading_date, cash, quantity, holdings_value, investment_value))

    returns = [daily_values[0].investment_value / balance - 1.0]
    for previous, current in zip(daily_values, daily_values[1:]):
        if previous.investment_value <= 0:
            raise SimulationInputError("Daily portfolio return is undefined because prior investment value is not positive.")
        returns.append(current.investment_value / previous.investment_value - 1.0)
    if not all(math.isfinite(value) for value in returns):
        raise SimulationInputError("Daily portfolio returns are outside the supported numeric range.")

    peak = balance
    drawdown = 0.0
    for value in daily_values:
        peak = max(peak, value.investment_value)
        drawdown = max(drawdown, 1.0 - value.investment_value / peak)
    final_value = daily_values[-1].investment_value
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
        "total_fees": 0.0,
        "number_of_transactions": 1.0,
    }
    for metric_name, value in metrics.items():
        _checked(value, metric_name)

    transaction = Transaction(first_date, "buy", quantity, opening_price, purchase_value, 0.0)
    return SimulationResult("buy_and_hold", balance, percentage, 0.0, cash, quantity, tuple(daily_values), (transaction,), metrics)
