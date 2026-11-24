import test from "node:test";
import assert from "node:assert/strict";
import {
  apply_if_current,
  draft_mode_requires_confirmation,
  restore_setup_draft,
  setup_action_for_mode,
  switch_workspace,
} from "../../src/strategylab/frontend/static/js/experiment_state.js";

const identity = { token: "account-a", generation: 4, experiment_id: 12, view: "results" };

test("late response cannot update a different account after awaiting", async () => {
  const context = { ...identity, session_current: true };
  const response = Promise.resolve("old account response");
  const value = await response;
  context.token = "account-b";
  let rendered = null;
  const applied = apply_if_current(identity, context, () => { rendered = value; });
  assert.equal(applied, false);
  assert.equal(rendered, null);
});

test("late result cannot replace a newer workspace or selected experiment", () => {
  const context = { ...identity, session_current: true, generation: 5, experiment_id: 13, view: "setup" };
  let stored = false;
  assert.equal(apply_if_current(identity, context, () => { stored = true; }), false);
  assert.equal(stored, false);
});

test("single versus comparison draft switch requires confirmation", () => {
  assert.equal(draft_mode_requires_confirmation("single", "comparison"), true);
  assert.equal(draft_mode_requires_confirmation("comparison", "single"), true);
  assert.equal(draft_mode_requires_confirmation("comparison", "comparison"), false);
});

test("workspace switching leaves only the active view visible and supports returning to chart", () => {
  let scheduled = null;
  const scroll_calls = [];
  const workspaces = {
    chart: { hidden: false },
    setup: { hidden: false },
    results: { hidden: false, scrollIntoView: (options) => scroll_calls.push(options) },
  };

  assert.equal(switch_workspace("results", "setup", workspaces, (callback) => { scheduled = callback; }), "results");
  assert.deepEqual(Object.fromEntries(Object.entries(workspaces).map(([name, node]) => [name, node.hidden])), {
    chart: true,
    setup: true,
    results: false,
  });
  assert.deepEqual(scroll_calls, [], "scrolling waits until the browser lays out the newly active results section");
  scheduled();
  assert.deepEqual(scroll_calls, [{ block: "start" }]);

  assert.equal(switch_workspace("chart", "results", workspaces, (callback) => { scheduled = callback; }), "chart");
  assert.deepEqual(Object.fromEntries(Object.entries(workspaces).map(([name, node]) => [name, node.hidden])), {
    chart: false,
    setup: true,
    results: true,
  });
});

test("reopening a same-mode draft from the chart restores it instead of starting fresh", () => {
  const singleDraft = {
    experiment_type: "single",
    experiment_name: "Crossover draft",
    starting_balance: "1200",
    buy_percentage: "60",
    strategy: "moving_average_crossover",
    sell_percentage: "40",
    short_window: "5",
    long_window: "18",
  };
  assert.equal(setup_action_for_mode("single", singleDraft, "chart"), "restore");

  const controls = Object.fromEntries([
    "name", "balance", "percentage", "strategy", "sell_percentage", "short_window", "long_window",
    "strategy_a", "strategy_b", "shared_sell", "short_window_a", "long_window_a", "short_window_b", "long_window_b",
  ].map((key) => [key, { value: "" }]));
  assert.equal(restore_setup_draft(singleDraft, controls), false);
  assert.deepEqual({
    name: controls.name.value,
    balance: controls.balance.value,
    percentage: controls.percentage.value,
    strategy: controls.strategy.value,
    sell: controls.sell_percentage.value,
    short: controls.short_window.value,
    long: controls.long_window.value,
  }, {
    name: "Crossover draft",
    balance: "1200",
    percentage: "60",
    strategy: "moving_average_crossover",
    sell: "40",
    short: "5",
    long: "18",
  });
});

test("comparison draft settings restore and mode changes preserve confirmation rules", () => {
  const comparisonDraft = {
    experiment_type: "comparison",
    experiment_name: "A/B draft",
    starting_balance: "2500",
    buy_percentage: "75",
    strategy_a: "moving_average_crossover",
    strategy_b: "buy_and_hold",
    sell_percentage: "25",
    short_window_a: "7",
    long_window_a: "24",
    short_window_b: "9",
    long_window_b: "35",
  };
  assert.equal(setup_action_for_mode("comparison", comparisonDraft, "chart"), "restore");
  assert.equal(setup_action_for_mode("single", comparisonDraft, "chart"), "confirm");
  assert.equal(setup_action_for_mode("comparison", comparisonDraft, "setup"), "confirm");
  assert.equal(setup_action_for_mode("single", null, "chart"), "fresh");

  const controls = Object.fromEntries([
    "name", "balance", "percentage", "strategy", "sell_percentage", "short_window", "long_window",
    "strategy_a", "strategy_b", "shared_sell", "short_window_a", "long_window_a", "short_window_b", "long_window_b",
  ].map((key) => [key, { value: "" }]));
  assert.equal(restore_setup_draft(comparisonDraft, controls), true);
  assert.deepEqual({
    name: controls.name.value,
    balance: controls.balance.value,
    percentage: controls.percentage.value,
    strategyA: controls.strategy_a.value,
    strategyB: controls.strategy_b.value,
    sell: controls.shared_sell.value,
    shortA: controls.short_window_a.value,
    longA: controls.long_window_a.value,
    shortB: controls.short_window_b.value,
    longB: controls.long_window_b.value,
  }, {
    name: "A/B draft",
    balance: "2500",
    percentage: "75",
    strategyA: "moving_average_crossover",
    strategyB: "buy_and_hold",
    sell: "25",
    shortA: "7",
    longA: "24",
    shortB: "9",
    longB: "35",
  });
});
