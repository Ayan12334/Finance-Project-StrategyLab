from __future__ import annotations

import math
from typing import Any

from .buy_and_hold import SimulationInputError
from .portfolio import simulate_portfolio


CALCULATION_VERSION = "moving-average-crossover-1"
ENGINE_VERSION = "pure-python-events-2"


def _window(value: Any, name: str, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SimulationInputError(f"{name} must be a positive whole number of trading records.")
    if not 1 <= value <= maximum:
        raise SimulationInputError(f"{name} must be from 1 to {maximum}, the available records through the selected end date.")
    return value


def simulate_moving_average_crossover(
    starting_balance: Any,
    buy_percentage: Any,
    sell_percentage: Any,
    short_window: Any,
    long_window: Any,
    prior_records: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    selected_records: list[dict[str, Any]] | tuple[dict[str, Any], ...],
) -> dict[str, Any]:
    """Generate close signals from prior and selected history; execute only at selected opens."""
    if not isinstance(prior_records, (list, tuple)) or not isinstance(selected_records, (list, tuple)):
        raise SimulationInputError("Trading history must be a list of validated records.")
    if len(selected_records) < 2:
        raise SimulationInputError("Choose at least two selected trading records.")
    selected_start = selected_records[0].get("date") if isinstance(selected_records[0], dict) else None
    selected_end = selected_records[-1].get("date") if isinstance(selected_records[-1], dict) else None
    prior = [row for row in prior_records if isinstance(row, dict) and isinstance(row.get("date"), str) and row["date"] < selected_start]
    selected = [row for row in selected_records if isinstance(row, dict) and isinstance(row.get("date"), str) and row["date"] <= selected_end]
    history = prior + selected
    if len(history) < 1:
        raise SimulationInputError("No earlier or selected trading records are available for the averages.")
    if any(not isinstance(row.get("close"), (int, float)) or isinstance(row.get("close"), bool) or not math.isfinite(row["close"]) or row["close"] <= 0 for row in history):
        raise SimulationInputError("Moving averages require finite, positive closing prices.")

    maximum = len(history)
    short = _window(short_window, "Short average length", maximum)
    long = _window(long_window, "Long average length", maximum)
    if short >= long:
        raise SimulationInputError("Short average length must be lower than long average length.")

    selected_dates = {row["date"] for row in selected}
    if len(selected_dates) != len(selected) or len(selected_dates) < 2:
        raise SimulationInputError("Selected trading dates must be unique and include at least two records.")
    if any(left["date"] >= right["date"] for left, right in zip(history, history[1:])):
        raise SimulationInputError("Trading dates must be unique and chronological.")

    prior_closes = [float(row["close"]) for row in prior]
    selected_closes = [float(row["close"]) for row in selected]
    closes = prior_closes.copy()
    signals: dict[str, list[tuple[str, str | None]]] = {}
    first_ready_date: str | None = prior[-1]["date"] if len(prior_closes) >= long and prior else None
    first_selected_date = selected[0]["date"]
    selected_index = {row["date"]: index for index, row in enumerate(selected)}
    final_signal: str | None = None
    initial_ready_above = False
    previous_averages: tuple[float, float] | None = None
    if len(prior_closes) >= long:
        previous_averages = (sum(prior_closes[-short:]) / short, sum(prior_closes[-long:]) / long)
        initial_ready_above = previous_averages[0] > previous_averages[1]
        if initial_ready_above:
            signals.setdefault(first_selected_date, []).append(("buy", None))
    for index, (row, close) in enumerate(zip(selected, selected_closes)):
        closes.append(close)
        if len(closes) < long:
            continue
        short_average = sum(closes[-short:]) / short
        long_average = sum(closes[-long:]) / long
        if first_ready_date is None:
            first_ready_date = row["date"]
            if short_average > long_average:
                if index + 1 < len(selected):
                    signals.setdefault(selected[index + 1]["date"], []).append(("buy", row["date"]))
                else:
                    final_signal = "buy"
        elif previous_averages is not None:
            previous_short, previous_long = previous_averages
            action = None
            if previous_short <= previous_long and short_average > long_average:
                action = "buy"
            elif previous_short >= previous_long and short_average < long_average:
                action = "sell"
            if action and index + 1 < len(selected):
                signals.setdefault(selected[index + 1]["date"], []).append((action, row["date"]))
            elif action:
                final_signal = action
        previous_averages = (short_average, long_average)

    if first_ready_date is None:
        raise SimulationInputError("The averages cannot become ready by the selected end date with these lengths.")

    warnings: list[str] = []
    if first_ready_date >= first_selected_date:
        warnings.append(f"Initial waiting period: indicators first became ready on {first_ready_date}; earlier selected days remain in the full-period results.")
    elif previous_averages is not None and not initial_ready_above:
        warnings.append("At the first selected opening the short average was not above the long average; the strategy waits in cash for an upward crossover.")
    if not signals:
        warnings.append("The averages became ready, but no executable crossover occurred within the selected period; the portfolio remains in cash.")
    elif not any(action for entries in signals.values() for action, _date in entries):
        warnings.append("No crossover execution occurred within the selected period; the portfolio remains in cash.")
    if final_signal:
        warnings.append(f"A {final_signal} signal occurred on the final selected day and was left unexecuted because there was no following selected opening.")
    result = simulate_portfolio(
        "moving_average_crossover", starting_balance, buy_percentage, sell_percentage,
        selected, signals,
        {"short_window": short, "long_window": long, "calculation_version": CALCULATION_VERSION, "engine_version": ENGINE_VERSION},
        warnings,
    )
    if not result["transactions"]:
        result["warnings"].append("No transaction could be executed within the selected period; the starting balance remained in cash.")
    return result
