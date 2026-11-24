import test from "node:test";
import assert from "node:assert/strict";
import {
  bind_period_inputs,
  create_period_selection,
  format_display_date,
  format_period_summary,
  parse_display_date,
  sync_period_input_intent,
} from "../../src/strategylab/frontend/static/js/period_selection.js";
import { bind_experiment_navigation, restore_setup_draft } from "../../src/strategylab/frontend/static/js/experiment_state.js";

const full_period = {
  start_date: "2020-01-02",
  end_date: "2024-12-31",
  trading_record_count: 1262,
};
const fixture_dates = ["2020-01-02", "2020-01-03", "2020-01-06", "2024-12-31"];

class FakeInput {
  constructor(value) {
    this.value = value;
    this.oninput = null;
    this.onchange = null;
  }

  type(value) {
    this.value = value;
    this.dispatch("input", true);
    this.dispatch("change", true);
  }

  type_without_change(value) {
    this.value = value;
    this.dispatch("input", true);
  }

  dispatch(type, is_trusted) {
    const handler = type === "input" ? this.oninput : this.onchange;
    handler?.({ currentTarget: this, isTrusted: is_trusted });
  }
}

function make_picker() {
  const listeners = {};
  return {
    config: { onChange: [] },
    calendarContainer: {
      addEventListener(type, callback) { listeners[type] = callback; },
      dispatch(type, event) { listeners[type]?.(event); },
    },
    setDate(value) { this.value = value; },
    dispatch_calendar_selection(input, date, display_value) {
      input.value = display_value;
      this.calendarContainer.dispatch("mousedown", {
        target: {
          closest: (selector) => selector === ".flatpickr-day"
            ? { classList: { contains: () => false } }
            : null,
        },
      });
      // Flatpickr 4.6.13 calls each onChange hook in its callback array, then
      // dispatches an untrusted native change followed by input on its input.
      for (let index = 0; this.config.onChange[index] && index < this.config.onChange.length; index += 1) {
        this.config.onChange[index]([date], display_value, this);
      }
      input.dispatch("change", false);
      input.dispatch("input", false);
    },
  };
}

function make_controls(end_value = "31/12/2024") {
  return {
    start_input: new FakeInput("02/01/2020"),
    end_input: new FakeInput(end_value),
    start_picker: make_picker(),
    end_picker: make_picker(),
  };
}

function make_selection(validate_period, on_state_change) {
  return create_period_selection(full_period, validate_period, on_state_change);
}

function validation_result(candidate) {
  const records = fixture_dates.filter((day) => day >= candidate.start_date && day <= candidate.end_date);
  if (candidate.start_date > candidate.end_date || records.length < 2) throw new Error("Choose a period containing at least two trading records.");
  return { ...candidate, trading_record_count: records.length };
}

function bind_dates(controls, period_selection) {
  bind_period_inputs({
    ...controls,
    select_date: (field, value) => period_selection.select(field, value),
  });
}

function bind_navigation(period_selection, begin_setup, missing = [], controls = null) {
  const test_button = { addEventListener(_name, callback) { this.click = callback; } };
  const compare_button = { addEventListener(_name, callback) { this.click = callback; } };
  let available = true;
  bind_experiment_navigation({
    test_button,
    compare_button,
    get_selection: () => available ? period_selection.snapshot().accepted_period : null,
    await_valid_period: async () => {
      if (controls) sync_period_input_intent(period_selection, {
        start: controls.start_input.value,
        end: controls.end_input.value,
      }, (field, value) => period_selection.select(field, value), (value) => fixture_dates.includes(value));
      const state = await period_selection.when_settled();
      return state.valid && Boolean(available);
    },
    begin_setup,
    show_missing_dataset: (mode) => missing.push(mode),
  });
  return { test_button, compare_button, set_available: (value) => { available = value; } };
}

test("calendar end-only selection keeps the 02/01/2020 start and Test awaits the three-record period", async () => {
  let resolve_validation;
  const period_selection = make_selection((candidate) => new Promise((resolve) => {
    resolve_validation = () => resolve(validation_result(candidate));
  }));
  const controls = make_controls();
  bind_dates(controls, period_selection);
  const setup_calls = [];
  const navigation = bind_navigation(period_selection, async (mode) => {
    setup_calls.push({ mode, period: period_selection.snapshot().accepted_period });
  });

  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 6), "06/01/2020");
  const clicking_test = navigation.test_button.click();
  await Promise.resolve();
  assert.deepEqual(setup_calls, [], "Test waits while the calendar period is being validated");
  resolve_validation();
  await clicking_test;

  assert.deepEqual(setup_calls, [{
    mode: "single",
    period: { start_date: "2020-01-02", end_date: "2020-01-06", trading_record_count: 3 },
  }]);
  assert.match(format_period_summary(setup_calls[0].period), /Selected period: 02\/01\/2020 to 06\/01\/2020 · 3 trading records · GBP/);
  assert.equal(controls.start_input.value, "02/01/2020");
  assert.equal(controls.end_input.value, "06/01/2020");
});

test("typed dates use strict DD/MM/YYYY input and preserve canonical ISO state", async () => {
  const sent = [];
  const period_selection = make_selection(async (candidate) => {
    sent.push(candidate);
    return validation_result(candidate);
  });
  const controls = make_controls();
  bind_dates(controls, period_selection);
  controls.end_input.type("06/01/2020");
  assert.equal((await period_selection.when_settled()).valid, true);
  assert.deepEqual(sent, [{ start_date: "2020-01-02", end_date: "2020-01-06" }]);
  assert.deepEqual(period_selection.snapshot().accepted_period, {
    start_date: "2020-01-02", end_date: "2020-01-06", trading_record_count: 3,
  });
  assert.equal(parse_display_date("02/01/2020"), "2020-01-02");
  assert.equal(parse_display_date("01/02/2020"), "2020-02-01");
  assert.equal(parse_display_date("2020-01-02"), null);
  assert.equal(parse_display_date("2/1/2020"), null);
  assert.equal(parse_display_date("31/02/2020"), null);
  assert.equal(format_display_date("2020-01-06"), "06/01/2020");
});

test("the Flatpickr onChange callback array applies the newest repeated calendar selection", async () => {
  const sent = [];
  const period_selection = make_selection(async (candidate) => {
    sent.push(candidate);
    return validation_result(candidate);
  });
  const controls = make_controls();
  bind_dates(controls, period_selection);

  assert.equal(Array.isArray(controls.end_picker.config.onChange), true);
  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 6), "06/01/2020");
  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 8), "08/01/2020");
  assert.equal((await period_selection.when_settled()).valid, true);
  assert.deepEqual(period_selection.snapshot().accepted_period, {
    start_date: "2020-01-02", end_date: "2020-01-08", trading_record_count: 3,
  });
  assert.equal(controls.end_input.value, "08/01/2020");
  assert.deepEqual(sent.at(-1), { start_date: "2020-01-02", end_date: "2020-01-08" });
});

test("calendar selection supersedes unfinished typed input and ignores Flatpickr synthetic input", async () => {
  const sent = [];
  const period_selection = make_selection(async (candidate) => {
    sent.push(candidate);
    return validation_result(candidate);
  });
  const controls = make_controls();
  bind_dates(controls, period_selection);

  controls.end_input.type_without_change("06/01/2020");
  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 8), "08/01/2020");
  assert.equal((await period_selection.when_settled()).valid, true);
  assert.deepEqual(period_selection.snapshot().accepted_period, {
    start_date: "2020-01-02", end_date: "2020-01-08", trading_record_count: 3,
  });
  assert.deepEqual(sent, [{ start_date: "2020-01-02", end_date: "2020-01-08" }]);
});

test("typing after a calendar selection is parsed as typed input, not as a stale picker event", async () => {
  const sent = [];
  const period_selection = make_selection(async (candidate) => {
    sent.push(candidate);
    return validation_result(candidate);
  });
  const controls = make_controls();
  bind_dates(controls, period_selection);

  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 6), "06/01/2020");
  controls.end_input.type("08/01/2020");
  assert.equal((await period_selection.when_settled()).valid, true);
  assert.deepEqual(period_selection.snapshot().accepted_period, {
    start_date: "2020-01-02", end_date: "2020-01-08", trading_record_count: 3,
  });
  assert.deepEqual(sent, [
    { start_date: "2020-01-02", end_date: "2020-01-06" },
    { start_date: "2020-01-02", end_date: "2020-01-08" },
  ]);
});

test("rapid start and end edits validate the combined latest intent and ignore late responses", async () => {
  const requests = [];
  const period_selection = make_selection((candidate) => new Promise((resolve, reject) => {
    requests.push({ candidate, resolve, reject });
  }));
  const controls = make_controls();
  bind_dates(controls, period_selection);

  controls.start_picker.dispatch_calendar_selection(controls.start_input, new Date(2020, 0, 3), "03/01/2020");
  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 6), "06/01/2020");
  assert.deepEqual(requests.map((request) => request.candidate), [
    { start_date: "2020-01-03", end_date: "2024-12-31" },
    { start_date: "2020-01-03", end_date: "2020-01-06" },
  ]);

  requests[1].resolve(validation_result(requests[1].candidate));
  await period_selection.when_settled();
  requests[0].resolve(validation_result(requests[0].candidate));
  await Promise.resolve();
  assert.deepEqual(period_selection.snapshot().accepted_period, {
    start_date: "2020-01-03", end_date: "2020-01-06", trading_record_count: 2,
  });
});

test("failed validation restores the accepted dates and reports an error without losing draft settings", async () => {
  const states = [];
  const period_selection = make_selection(async () => { throw new Error("Choose a period containing at least two trading records."); }, (state) => states.push(state));
  const controls = make_controls();
  bind_dates(controls, period_selection);
  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 2), "02/01/2020");
  const state = await period_selection.when_settled();
  assert.equal(state.valid, false);
  assert.equal(state.error.message, "Choose a period containing at least two trading records.");
  assert.deepEqual(state.period, full_period);
  assert.equal(states.at(-1).error.field, "end");

  const controls_draft = Object.fromEntries([
    "name", "balance", "percentage", "strategy", "sell_percentage", "short_window", "long_window",
    "strategy_a", "strategy_b", "shared_sell", "short_window_a", "long_window_a", "short_window_b", "long_window_b",
  ].map((key) => [key, { value: "" }]));
  const draft = { experiment_type: "single", experiment_name: "Keep me", starting_balance: "1000", buy_percentage: "50", strategy: "moving_average_crossover", sell_percentage: "40", short_window: "10", long_window: "30" };
  restore_setup_draft(draft, controls_draft);
  assert.equal(controls_draft.name.value, "Keep me");
  assert.equal(controls_draft.strategy.value, "moving_average_crossover");
  assert.equal(controls_draft.long_window.value, "30");
});

test("same-mode draft restoration keeps settings while setup dates follow the accepted chart period", async () => {
  const period_selection = make_selection(async (candidate) => validation_result(candidate));
  const controls = make_controls();
  bind_dates(controls, period_selection);
  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 6), "06/01/2020");
  const state = await period_selection.when_settled();
  assert.equal(state.valid, true);

  const draft_controls = Object.fromEntries([
    "name", "balance", "percentage", "strategy", "sell_percentage", "short_window", "long_window",
    "strategy_a", "strategy_b", "shared_sell", "short_window_a", "long_window_a", "short_window_b", "long_window_b",
  ].map((key) => [key, { value: "" }]));
  restore_setup_draft({ experiment_type: "single", experiment_name: "Preserve settings", starting_balance: "1000", buy_percentage: "50", strategy: "moving_average_crossover", short_window: "10", long_window: "30" }, draft_controls);
  const setup_dates = {
    start: format_display_date(state.period.start_date),
    end: format_display_date(state.period.end_date),
  };
  assert.equal(draft_controls.name.value, "Preserve settings");
  assert.equal(draft_controls.balance.value, "1000");
  assert.deepEqual(setup_dates, { start: "02/01/2020", end: "06/01/2020" });
});

test("Test and Compare navigation each await the current period and issue one missing-data warning", async () => {
  let resolve_validation;
  const period_selection = make_selection((candidate) => new Promise((resolve) => { resolve_validation = () => resolve(validation_result(candidate)); }));
  const controls = make_controls();
  bind_dates(controls, period_selection);
  const opened = [];
  const warnings = [];
  const navigation = bind_navigation(period_selection, async (mode) => opened.push(mode), warnings, controls);
  controls.end_picker.dispatch_calendar_selection(controls.end_input, new Date(2020, 0, 6), "06/01/2020");
  const clicking_compare = navigation.compare_button.click();
  await Promise.resolve();
  assert.deepEqual(opened, []);
  resolve_validation();
  await clicking_compare;
  assert.deepEqual(opened, ["comparison"]);

  navigation.set_available(false);
  const unavailable_navigation = bind_navigation(period_selection, async (mode) => opened.push(mode), warnings, controls);
  unavailable_navigation.set_available(false);
  await unavailable_navigation.compare_button.click();
  assert.deepEqual(warnings, ["comparison"]);
});

test("Test reconciles a typed input immediately even if its change event has not fired", async () => {
  let resolve_validation;
  const period_selection = make_selection((candidate) => new Promise((resolve) => {
    resolve_validation = () => resolve(validation_result(candidate));
  }));
  const controls = make_controls();
  bind_dates(controls, period_selection);
  controls.end_input.value = "06/01/2020";
  const submitted = [];
  const navigation = bind_navigation(period_selection, async (_mode) => submitted.push(period_selection.snapshot().accepted_period), [], controls);
  const clicking_test = navigation.test_button.click();
  await Promise.resolve();
  assert.deepEqual(submitted, []);
  resolve_validation();
  await clicking_test;
  assert.deepEqual(submitted, [{ start_date: "2020-01-02", end_date: "2020-01-06", trading_record_count: 3 }]);
});
