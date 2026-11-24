from __future__ import annotations

import math
from dataclasses import asdict, dataclass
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
    from .portfolio import simulate_portfolio

    if not records:
        raise SimulationInputError("Choose at least two selected trading records.")
    result = simulate_portfolio(
        "buy_and_hold", starting_balance, buy_percentage, 100,
        records, {records[0].get("date"): [("buy", None)]},
    )
    values = tuple(InvestmentValue(**row) for row in result["daily_values"])
    transactions = tuple(Transaction(**row) for row in result["transactions"])
    return SimulationResult(
        "buy_and_hold", result["starting_balance"], result["buy_percentage"], 0.0,
        result["remaining_cash"], result["quantity"], values, transactions,
        result["metrics"],
    )
