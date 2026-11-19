import { ApiError, delete_json, get_json, patch_json, send_json } from "./api.js";
import { dataset_selection, prepare_fresh_setup, reset_dataset_workspace, set_chart_experiment_title, show_saved_price_chart } from "./dataset_ui.js";
import { save_workspace, stored_workspace } from "./tab_ownership.js";

const RETENTION_TEXT = "Temporary calculated output is kept on this server for up to 15 minutes and at most 16 unsaved experiments. It is lost earlier if the server restarts or the cache fills. Retry saving before it expires; StrategyLab will not recalculate it.";
const METRIC_LABELS = {
  final_investment_value: "Final investment value",
  profit_loss: "Profit/loss",
  percentage_return: "Percentage return",
  maximum_drawdown: "Maximum drawdown",
  daily_volatility: "Daily volatility",
  total_fees: "Total fees",
  number_of_transactions: "Number of transactions",
};
const METRIC_DESCRIPTIONS = {
  final_investment_value: "Cash plus retained holdings at the final selected close.",
  profit_loss: "Final investment value minus starting cash.",
  percentage_return: "Full-period return; not annualised.",
  maximum_drawdown: "Largest peak-to-trough loss magnitude, including starting cash as the initial peak.",
  daily_volatility: "Population standard deviation (ddof=0) of portfolio daily returns, including the first selected day's return from starting cash.",
  total_fees: "Fees actually charged at the fixed 0% rate.",
  number_of_transactions: "Executed purchases and sales; the initial purchase counts once.",
};
const selectors = {
  price_workspace: document.querySelector("#price-workspace"),
  setup_workspace: document.querySelector("#setup-workspace"),
  results_workspace: document.querySelector("#results-workspace"),
  form: document.querySelector("#experiment-form"),
  name: document.querySelector("#experiment-name"),
  balance: document.querySelector("#starting-balance"),
  percentage: document.querySelector("#buy-percentage"),
  strategy: document.querySelector("#strategy-select"),
  run: document.querySelector("#run-experiment"),
  progress: document.querySelector("#run-progress"),
  setup_error: document.querySelector("#setup-error"),
  chart_title: document.querySelector("#chart-experiment-title"),
  rename_button: document.querySelector("#chart-rename"),
  view_button: document.querySelector("#chart-view-results"),
  history_list: document.querySelector("#history-list"),
  empty_history: document.querySelector("#empty-history"),
  rename_dialog: document.querySelector("#rename-dialog"),
  rename_input: document.querySelector("#rename-input"),
  rename_error: document.querySelector("#rename-error"),
  confirm_dialog: document.querySelector("#experiment-confirm-dialog"),
  confirm_text: document.querySelector("#experiment-confirm-text"),
};

let active_token = null;
let is_session_current = () => false;
let request_generation = 0;
let history_generation = 0;
let history_timer = null;
let workspace_view = "chart";
let draft = null;
let current_experiment = null;
let unsaved_output = null;
let pending_confirm = null;
let wired = false;
let running = false;
let uncertain_request = false;

function current() {
  return Boolean(active_token && is_session_current());
}

function operation_snapshot(experiment_id = current_experiment?.id ?? null) {
  return { token: active_token, generation: request_generation, experiment_id, view: workspace_view };
}

function operation_is_current(snapshot, { check_experiment = true, check_view = true } = {}) {
  return current() && snapshot.token === active_token && snapshot.generation === request_generation
    && (!check_experiment || snapshot.experiment_id === (current_experiment?.id ?? null))
    && (!check_view || snapshot.view === workspace_view);
}

function workspace_state() {
  return stored_workspace();
}

function save_state() {
  const state = workspace_state();
  state.experiment_view = workspace_view === "chart"
    ? (current_experiment ? "chart" : null)
    : workspace_view;
  state.experiment_draft = draft ? { ...draft } : null;
  state.saved_experiment_id = current_experiment?.id || null;
  state.run_pending = running;
  save_workspace(state);
}

function show_workspace(view) {
  workspace_view = view;
  selectors.price_workspace.hidden = view !== "chart";
  selectors.setup_workspace.hidden = view !== "setup";
  selectors.results_workspace.hidden = view !== "results";
  document.querySelector("#toggle-history").hidden = false;
}

function set_setup_error(message = "") {
  selectors.setup_error.textContent = message;
  selectors.setup_error.hidden = !message;
}

function can_run() {
  selectors.run.disabled = (running && !uncertain_request) || !selectors.name.value.trim();
  selectors.run.textContent = uncertain_request ? "Retry same request" : "Run experiment";
}

function set_draft_name(name) {
  if (!draft) draft = {};
  draft.experiment_name = name;
  selectors.name.value = name;
  set_chart_experiment_title(name);
  can_run();
  save_state();
}

function new_request_id() {
  return crypto.randomUUID();
}

function render_history(experiments, account_count) {
  selectors.history_list.replaceChildren();
  const has_query = Boolean(document.querySelector("#history-search").value || document.querySelector("#history-filter").value !== "all");
  selectors.empty_history.hidden = experiments.length > 0;
  selectors.empty_history.textContent = account_count === 0 ? "No saved experiments yet" : has_query ? "No experiment found" : "No saved experiments yet";
  for (const experiment of experiments) {
    const row = document.createElement("li");
    row.className = "history-row";
    const open_button = document.createElement("button");
    open_button.className = "history-open";
    open_button.type = "button";
    open_button.textContent = experiment.name;
    open_button.addEventListener("click", () => void open_history_experiment(experiment.id));
    const delete_button = document.createElement("button");
    delete_button.className = "history-delete";
    delete_button.type = "button";
    delete_button.textContent = "Delete";
    delete_button.addEventListener("click", () => void confirm_delete(experiment));
    row.append(open_button, delete_button);
    selectors.history_list.append(row);
  }
}

async function load_history() {
  if (!current()) return;
  const generation = ++history_generation;
  const token = active_token;
  const search = document.querySelector("#history-search").value;
  const category = document.querySelector("#history-filter").value;
  const sort = document.querySelector("#history-sort").value;
  try {
    const result = await get_json(`/api/experiments?search=${encodeURIComponent(search)}&filter=${encodeURIComponent(category)}&sort=${encodeURIComponent(sort)}`, token);
    if (!current() || generation !== history_generation) return;
    render_history(result.experiments, result.account_count);
  } catch (error) {
    if (!current() || generation !== history_generation) return;
    selectors.history_list.replaceChildren();
    selectors.empty_history.hidden = false;
    selectors.empty_history.textContent = error.message;
  }
}

async function check_pending_run(request_id, token, generation, attempts = 0) {
  if (!current() || token !== active_token || generation !== request_generation || attempts >= 600) return;
  try {
    const response = await get_json(`/api/experiments/requests/${encodeURIComponent(request_id)}`, token);
    if (!current() || token !== active_token || generation !== request_generation) return;
    if (response.status === "running") {
      window.setTimeout(() => void check_pending_run(request_id, token, generation, attempts + 1), 1500);
      return;
    }
    if (response.status === "completed") {
      await load_history();
      window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Experiment saved", message: "The experiment finished while this tab was refreshing. It is available in history and has not been reopened." } }));
    } else if (["interrupted", "calculation_failed", "save_failed"].includes(response.status)) {
      const message = response.status === "save_failed"
        ? "The experiment calculation finished but was not saved. Its temporary results were not restored after the refresh. Start a new experiment if you want to calculate again."
        : "The experiment did not finish successfully and no completed history entry was created.";
      window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Experiment not completed", message } }));
    }
  } catch {
    if (current() && token === active_token && generation === request_generation) {
      window.setTimeout(() => void check_pending_run(request_id, token, generation, attempts + 1), 3000);
    }
  }
}

function request_history_refresh() {
  window.clearTimeout(history_timer);
  history_timer = window.setTimeout(() => void load_history(), 120);
}

function show_chart_workspace() {
  show_workspace("chart");
  if (current_experiment) set_chart_experiment_title(current_experiment.name);
  else set_chart_experiment_title(draft?.experiment_name || "");
  selectors.rename_button.disabled = !current_experiment && !draft;
  selectors.view_button.disabled = !current_experiment && !unsaved_output;
  if (current_experiment) {
    selectors.rename_button.disabled = false;
    selectors.view_button.disabled = false;
  }
}

function show_setup_workspace() {
  show_workspace("setup");
  set_setup_error("");
  selectors.name.value = draft?.experiment_name || "";
  selectors.balance.value = draft?.starting_balance ?? "";
  selectors.percentage.value = draft?.buy_percentage ?? "";
  selectors.strategy.value = "buy_and_hold";
  refresh_setup_dataset_fields();
  can_run();
  save_state();
}

function refresh_setup_dataset_fields() {
  const selection = dataset_selection();
  document.querySelector("#setup-dataset").value = selection?.dataset_id || "IITU — unavailable";
  document.querySelector("#setup-version").value = selection?.dataset_version || "";
  document.querySelector("#setup-start").value = selection?.start_date || "";
  document.querySelector("#setup-end").value = selection?.end_date || "";
}

function format_money(value) {
  return Number(value).toLocaleString("en-GB", { style: "currency", currency: "GBP", minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function format_quantity(value) {
  const formatted = Number(value).toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
  return Number(value) > 0 && Number(formatted) === 0 ? "< 0.000000005" : formatted;
}

function result_fields(experiment, saved) {
  if (saved) {
    return {
      id: experiment.id,
      name: experiment.name,
      dataset_id: experiment.dataset_id,
      dataset_version: experiment.dataset_version,
      start_date: experiment.start_date,
      end_date: experiment.end_date,
      starting_balance: experiment.starting_balance,
      buy_percentage: experiment.buy_percentage,
      fee_percentage: experiment.fee_percentage,
      metrics: experiment.metrics,
      daily_values: experiment.daily_values.map((row) => ({ trading_date: row.trading_date, investment_value: row.investment_value })),
      transactions: experiment.transactions,
    };
  }
  return {
    ...experiment.settings,
    name: draft?.experiment_name || "Unsaved experiment",
    metrics: experiment.result.metrics,
    daily_values: experiment.result.daily_values,
    transactions: experiment.result.transactions,
  };
}

function render_investment_chart(experiment) {
  const element = document.querySelector("#investment-chart");
  const rows = experiment.daily_values;
  const trace = {
    x: rows.map((row) => row.trading_date),
    y: rows.map((row) => row.investment_value),
    type: "scatter",
    mode: "lines",
    line: { color: "#55d28a", width: 2.5 },
    name: "Strategy A — Buy and hold",
    hovertemplate: "%{x|%d %b %Y}<br>Investment value: £%{y:.2f}<extra></extra>",
  };
  const layout = {
    autosize: true,
    paper_bgcolor: "#141b16",
    plot_bgcolor: "#141b16",
    font: { family: '"Segoe UI", Arial, sans-serif', color: "#dce7df" },
    margin: { l: 75, r: 24, t: 24, b: 58 },
    hovermode: "x unified",
    xaxis: { type: "date", title: { text: "Selected trading date" }, gridcolor: "#29362e", linecolor: "#45564b" },
    yaxis: { title: { text: "Investment value (GBP)" }, tickprefix: "£", tickformat: ".2f", gridcolor: "#29362e", linecolor: "#45564b", zeroline: false },
  };
  const config = { responsive: true, scrollZoom: true, displaylogo: false, modeBarButtonsToRemove: ["select2d", "lasso2d", "autoScale2d", "sendChartToCloud"] };
  void window.Plotly.react(element, [trace], layout, config).then(() => window.Plotly.Plots.resize(element));
  document.querySelector("#strategy-line-visible").checked = true;
}

function render_results(experiment, saved) {
  const fields = result_fields(experiment, saved);
  document.querySelector("#results-name").textContent = fields.name;
  document.querySelector("#results-state").textContent = saved ? "Saved" : experiment.error ? `Not saved — ${experiment.error}` : "Not saved";
  document.querySelector("#results-state").hidden = false;
  document.querySelector("#results-summary").textContent = `${fields.dataset_id} · ${fields.dataset_version} · ${fields.start_date} to ${fields.end_date} · Starting balance ${format_money(fields.starting_balance)} · Buy and hold · ${fields.buy_percentage}% allocation · 0% fee`;
  const metrics = document.querySelector("#metrics-rows");
  metrics.replaceChildren();
  for (const [key, label] of Object.entries(METRIC_LABELS)) {
    const row = document.createElement("tr");
    const measure = document.createElement("th");
    measure.scope = "row";
    const title = document.createElement("strong");
    title.textContent = label;
    const explanation = document.createElement("small");
    explanation.textContent = METRIC_DESCRIPTIONS[key];
    measure.append(title, explanation);
    const value = document.createElement("td");
    const metric = Number(fields.metrics[key]);
    value.textContent = key === "final_investment_value" || key === "profit_loss" || key === "total_fees"
      ? format_money(metric)
      : key === "number_of_transactions" ? String(metric) : `${metric.toFixed(2)}%`;
    row.append(measure, value);
    metrics.append(row);
  }
  const transaction_rows = document.querySelector("#transaction-rows");
  transaction_rows.replaceChildren();
  for (const transaction of fields.transactions) {
    const row = document.createElement("tr");
    const values = [
      transaction.execution_date,
      transaction.action === "buy" ? "Buy" : "Sell",
      format_quantity(transaction.quantity),
      `£${Number(transaction.execution_price).toFixed(6).replace(/0+$/, "").replace(/\.$/, "")}`,
      format_money(transaction.transaction_value),
      format_money(transaction.fee),
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    transaction_rows.append(row);
  }
  render_investment_chart(fields);
  const retry = document.querySelector("#retry-save");
  const retention = document.querySelector("#unsaved-retention");
  retry.hidden = saved;
  retention.hidden = saved;
  if (!saved) {
    retention.textContent = `${RETENTION_TEXT} Time remaining: ${Math.ceil(experiment.retention_seconds / 60)} minute(s).`;
    retry.disabled = experiment.retention_seconds <= 0;
  }
  show_workspace("results");
  if (!saved) selectors.rename_button.disabled = false;
}

function show_unsaved_result(response) {
  unsaved_output = response;
  if (draft) draft.request_id = response.request_id;
  workspace_view = "results";
  const state = workspace_state();
  state.experiment_view = null;
  state.experiment_draft = null;
  state.saved_experiment_id = null;
  state.run_pending = false;
  save_workspace(state);
  render_results(response, false);
}

async function open_saved_experiment(experiment) {
  current_experiment = experiment;
  unsaved_output = null;
  draft = null;
  show_chart_workspace();
  set_chart_experiment_title(experiment.name);
  selectors.rename_button.disabled = false;
  selectors.view_button.disabled = false;
  const snapshot = operation_snapshot(experiment.id);
  await show_saved_price_chart(experiment, () => operation_is_current(snapshot)).catch((error) => {
    if (operation_is_current(snapshot)) document.querySelector("#dataset-status").textContent = error.message;
  });
  if (operation_is_current(snapshot)) save_state();
}

async function open_history_experiment(experiment_id) {
  if (!current()) return;
  if (draft) {
    const accepted = await ask_confirm("Discard this unfinished setup and open the saved experiment?");
    if (!accepted) return;
  }
  const token = active_token;
  const generation = ++request_generation;
  try {
    const response = await get_json(`/api/experiments/${experiment_id}`, token);
    if (!current() || generation !== request_generation) return;
    const experiment = response.experiment;
    current_experiment = experiment;
    draft = null;
    unsaved_output = null;
    render_results(experiment, true);
    save_state();
  } catch (error) {
    if (!current() || generation !== request_generation) return;
    window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Experiment unavailable", message: error.message } }));
    void load_history();
  }
}

function ask_confirm(message) {
  return new Promise((resolve) => {
    pending_confirm = resolve;
    selectors.confirm_text.textContent = message;
    selectors.confirm_dialog.showModal();
    document.querySelector("#experiment-confirm-cancel").focus();
  });
}

function finish_confirm(answer) {
  selectors.confirm_dialog.close();
  if (pending_confirm) pending_confirm(answer);
  pending_confirm = null;
}

async function confirm_delete(experiment) {
  const snapshot = operation_snapshot();
  const accepted = await ask_confirm(`Delete “${experiment.name}” and its saved results? This cannot be undone.`);
  if (!accepted || !operation_is_current(snapshot)) return;
  try {
    await delete_json(`/api/experiments/${experiment.id}`, snapshot.token);
    if (!operation_is_current(snapshot)) return;
    if (current_experiment?.id === experiment.id) {
      current_experiment = null;
      draft = null;
      unsaved_output = null;
      reset_dataset_workspace(true);
      show_chart_workspace();
      selectors.rename_button.disabled = true;
      selectors.view_button.disabled = true;
      document.querySelector("#available-etfs").value = "";
      const sidebar = document.querySelector("#history-sidebar");
      sidebar.hidden = true;
      document.querySelector(".dashboard-layout").classList.remove("sidebar-open");
      document.querySelector("#toggle-history").setAttribute("aria-expanded", "false");
      document.querySelector("#history-search").value = "";
      document.querySelector("#history-filter").value = "all";
      document.querySelector("#history-sort").value = "newest";
      document.querySelector("#chart-empty").hidden = false;
      document.querySelector("#price-chart").hidden = true;
      document.querySelector("#dataset-controls").hidden = true;
      set_chart_experiment_title("");
      save_state();
    }
    await load_history();
  } catch (error) {
    if (!operation_is_current(snapshot)) return;
    window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Could not delete experiment", message: error.message } }));
  }
}

function open_rename_dialog() {
  const name = current_experiment?.name || draft?.experiment_name || "";
  selectors.rename_input.value = name;
  selectors.rename_error.textContent = "";
  selectors.rename_dialog.showModal();
  selectors.rename_input.focus();
}

async function confirm_rename() {
  const name = selectors.rename_input.value;
  if (!name.trim()) {
    selectors.rename_error.textContent = "Enter an experiment name.";
    return;
  }
  if (name.length > 100) {
    selectors.rename_error.textContent = "Experiment name must be 100 characters or fewer.";
    return;
  }
  const snapshot = operation_snapshot();
  const target_experiment_id = current_experiment?.id ?? null;
  const target_draft = draft;
  try {
    if (current_experiment) {
      const response = await patch_json(`/api/experiments/${target_experiment_id}/name`, { name }, snapshot.token);
      if (!operation_is_current(snapshot) || current_experiment?.id !== target_experiment_id) return;
      current_experiment = response.experiment;
      set_chart_experiment_title(current_experiment.name);
      if (workspace_view === "results") {
        document.querySelector("#results-name").textContent = current_experiment.name;
      }
    } else {
      if (!operation_is_current(snapshot) || draft !== target_draft) return;
      if (!draft) draft = {};
      draft.experiment_name = name;
      if (workspace_view === "setup") selectors.name.value = name;
      set_chart_experiment_title(name);
      can_run();
    }
    selectors.rename_dialog.close();
    save_state();
    await load_history();
  } catch (error) {
    if (!operation_is_current(snapshot)) return;
    selectors.rename_error.textContent = error.message;
  }
}

async function retry_save() {
  if (!unsaved_output || !current()) return;
  const snapshot = operation_snapshot();
  const output = unsaved_output;
  const request_id = output.request_id;
  const button = document.querySelector("#retry-save");
  button.disabled = true;
  try {
    const response = await send_json(`/api/experiments/run/${request_id}/retry-save`, { experiment_name: draft?.experiment_name || output.settings.experiment_name }, snapshot.token);
    if (!operation_is_current(snapshot) || unsaved_output !== output || unsaved_output.request_id !== request_id) return;
    if (response.saved) {
      current_experiment = response.experiment;
      unsaved_output = null;
      draft = null;
      render_results(current_experiment, true);
      save_state();
      await load_history();
    }
  } catch (error) {
    if (!operation_is_current(snapshot) || unsaved_output !== output) return;
    if (error instanceof ApiError && error.status === 410) {
      document.querySelector("#results-state").textContent = "Not saved — temporary output expired";
      document.querySelector("#unsaved-retention").textContent = error.message;
      document.querySelector("#retry-save").hidden = true;
      document.querySelector("#unsaved-retention").hidden = false;
    } else {
      document.querySelector("#unsaved-retention").textContent = error.message;
      document.querySelector("#unsaved-retention").hidden = false;
    }
  } finally {
    if (operation_is_current(snapshot) && (unsaved_output === output || unsaved_output === null)) button.disabled = false;
  }
}

function validate_form() {
  const issues = [];
  const name = selectors.name.value;
  const balance_text = selectors.balance.value;
  const percentage_text = selectors.percentage.value;
  const balance = Number(balance_text);
  const percentage = Number(percentage_text);
  if (!name.trim()) issues.push("Enter an experiment name.");
  if (name.length > 100) issues.push("Experiment name must be 100 characters or fewer.");
  if (!balance_text || !Number.isFinite(balance) || balance <= 0) issues.push("Starting balance must be a positive finite GBP amount.");
  if (!percentage_text || !Number.isFinite(percentage) || percentage <= 0 || percentage > 100) issues.push("Buy percentage must be greater than 0 and at most 100.");
  if (selectors.strategy.value !== "buy_and_hold") issues.push("Choose Buy and hold only.");
  const selection = dataset_selection();
  if (!selection) issues.push("Select an available ETF and valid date range first.");
  return { issues, name, balance, percentage, selection };
}

function show_validation_issues(issues) {
  document.querySelector("#message-title").textContent = "Check your experiment";
  document.querySelector("#message-text").replaceChildren();
  const list = document.createElement("ul");
  for (const issue of issues) {
    const item = document.createElement("li");
    item.textContent = issue;
    list.append(item);
  }
  document.querySelector("#message-text").append(list);
  document.querySelector("#message-dialog").showModal();
}

async function submit_experiment(event) {
  event.preventDefault();
  if (running && !uncertain_request) return;
  const { issues, name, balance, percentage, selection } = validate_form();
  if (issues.length) {
    show_validation_issues(issues);
    return;
  }
  if (!current()) return;
  running = true;
  uncertain_request = false;
  const generation = ++request_generation;
  const request_id = draft?.request_id || new_request_id();
  draft = { experiment_name: name, starting_balance: String(balance), buy_percentage: String(percentage), request_id };
  selectors.progress.hidden = false;
  selectors.progress.textContent = "Computing your experiment. Please wait.";
  selectors.form.querySelectorAll("input, select, button").forEach((control) => { control.disabled = true; });
  document.querySelector("#setup-back").disabled = true;
  document.querySelector("#setup-cancel").disabled = true;
  document.querySelector("#compare-from-setup").disabled = true;
  document.body.classList.add("experiment-running");
  document.dispatchEvent(new CustomEvent("strategylab:run-state", { detail: { running: true } }));
  set_setup_error("");
  document.querySelectorAll(".topbar a, .topbar button, #toggle-history, #history-sidebar input, #history-sidebar select, #history-sidebar button").forEach((control) => { control.disabled = true; });
  document.querySelectorAll("#price-workspace button, #price-workspace select, #price-workspace input").forEach((control) => { control.disabled = true; });
  can_run();
  save_state();
  const request_payload = {
    request_id,
    experiment_name: name,
    strategy: "buy_and_hold",
    dataset_id: selection.dataset_id,
    dataset_version: selection.dataset_version,
    start_date: selection.start_date,
    end_date: selection.end_date,
    starting_balance: balance,
    buy_percentage: percentage,
  };
  try {
    const response = await send_json("/api/experiments/run", request_payload, active_token, true);
    if (!current() || generation !== request_generation) return;
    running = false;
    uncertain_request = false;
    document.body.classList.remove("experiment-running");
    document.dispatchEvent(new CustomEvent("strategylab:run-state", { detail: { running: false } }));
    selectors.progress.hidden = true;
    selectors.form.querySelectorAll("input, select, button").forEach((control) => { control.disabled = false; });
    document.querySelector("#setup-back").disabled = false;
    document.querySelector("#setup-cancel").disabled = false;
    document.querySelector("#compare-from-setup").disabled = false;
    document.querySelectorAll(".topbar a, .topbar button, #toggle-history, #history-sidebar input, #history-sidebar select, #history-sidebar button").forEach((control) => { control.disabled = false; });
    document.querySelectorAll("#price-workspace button, #price-workspace select, #price-workspace input").forEach((control) => { control.disabled = false; });
    if (response.saved) {
      current_experiment = response.experiment;
      draft = null;
      unsaved_output = null;
      show_chart_workspace();
      set_chart_experiment_title(current_experiment.name);
      selectors.rename_button.disabled = false;
      selectors.view_button.disabled = false;
      const saved_experiment = current_experiment;
      const snapshot = operation_snapshot(saved_experiment.id);
      await show_saved_price_chart(saved_experiment, () => operation_is_current(snapshot)).catch((error) => {
        if (operation_is_current(snapshot)) document.querySelector("#dataset-status").textContent = error.message;
      });
      if (!operation_is_current(snapshot)) return;
      save_state();
      await load_history();
    } else {
      show_unsaved_result(response);
    }
  } catch (error) {
    if (!current() || generation !== request_generation) return;
    if (error instanceof ApiError && error.status === 202) {
      uncertain_request = true;
      running = true;
      selectors.form.querySelectorAll("input, select").forEach((control) => { control.disabled = true; });
      selectors.form.querySelectorAll("button").forEach((control) => { control.disabled = control.id !== "run-experiment"; });
      can_run();
      selectors.progress.textContent = `${error.message} Retry the same request to check whether it has completed.`;
      save_state();
      return;
    }
    running = false;
    uncertain_request = false;
    document.body.classList.remove("experiment-running");
    document.dispatchEvent(new CustomEvent("strategylab:run-state", { detail: { running: false } }));
    selectors.progress.hidden = true;
    selectors.form.querySelectorAll("input, select, button").forEach((control) => { control.disabled = false; });
    document.querySelector("#setup-back").disabled = false;
    document.querySelector("#setup-cancel").disabled = false;
    document.querySelector("#compare-from-setup").disabled = false;
    document.querySelectorAll(".topbar a, .topbar button, #toggle-history, #history-sidebar input, #history-sidebar select, #history-sidebar button").forEach((control) => { control.disabled = false; });
    document.querySelectorAll("#price-workspace button, #price-workspace select, #price-workspace input").forEach((control) => { control.disabled = false; });
    save_state();
    if (error.status === 0) {
      uncertain_request = true;
      running = true;
      selectors.form.querySelectorAll("input, select").forEach((control) => { control.disabled = true; });
      selectors.form.querySelectorAll("button").forEach((control) => { control.disabled = control.id !== "run-experiment"; });
      document.querySelector("#setup-back").disabled = true;
      document.querySelector("#setup-cancel").disabled = true;
      document.querySelector("#compare-from-setup").disabled = true;
      document.querySelectorAll(".topbar a, .topbar button, #toggle-history, #history-sidebar input, #history-sidebar select, #history-sidebar button").forEach((control) => { control.disabled = true; });
      document.querySelectorAll("#price-workspace button, #price-workspace select, #price-workspace input").forEach((control) => { control.disabled = true; });
      can_run();
      selectors.progress.hidden = false;
      selectors.progress.textContent = "The connection ended before StrategyLab confirmed the outcome. Retry the same request to check or complete it; do not change its settings.";
      document.body.classList.add("experiment-running");
      document.dispatchEvent(new CustomEvent("strategylab:run-state", { detail: { running: true } }));
      save_state();
      return;
    }
    if (error instanceof ApiError && [400, 409, 503].includes(error.status) && draft) draft.request_id = null;
    if (error instanceof ApiError && [400, 409, 500, 503].includes(error.status) && draft) draft.request_id = null;
    set_setup_error(error.message);
    if (error instanceof ApiError && error.status === 409) await load_history();
  }
}

export async function confirm_experiment_navigation(route) {
  if (!current() || !draft || !["guide", "blank"].includes(route)) return true;
  const accepted = await ask_confirm("Discard this unfinished setup and return later to a blank workspace?");
  if (accepted) {
    draft = null;
    current_experiment = null;
    unsaved_output = null;
    workspace_view = "chart";
    reset_dataset_workspace();
    show_chart_workspace();
    set_chart_experiment_title("");
    save_state();
  }
  return accepted;
}

export function stop_experiment_ui() {
  request_generation += 1;
  history_generation += 1;
  active_token = null;
  is_session_current = () => false;
  running = false;
  uncertain_request = false;
  document.body.classList.remove("experiment-running");
  document.dispatchEvent(new CustomEvent("strategylab:run-state", { detail: { running: false } }));
  draft = null;
  current_experiment = null;
  unsaved_output = null;
  document.querySelector("#run-progress").hidden = true;
}

export function start_experiment_ui(session_token, session_is_current) {
  if (!wired) {
    wired = true;
    selectors.name.addEventListener("input", () => set_draft_name(selectors.name.value));
    document.addEventListener("strategylab:dataset-ready", () => { if (workspace_view === "setup") refresh_setup_dataset_fields(); });
    selectors.balance.addEventListener("input", () => { if (draft) draft.starting_balance = selectors.balance.value; save_state(); });
    selectors.percentage.addEventListener("input", () => { if (draft) draft.buy_percentage = selectors.percentage.value; save_state(); });
    selectors.form.addEventListener("submit", (event) => void submit_experiment(event));
    document.querySelector("#test-strategy").addEventListener("click", async () => {
      if (!dataset_selection()) {
        window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Select an ETF first", message: "Choose the available IITU dataset and a valid trading-date range before starting a test." } }));
        return;
      }
      if (draft && !unsaved_output) {
        show_setup_workspace();
        return;
      }
      if (unsaved_output && !await ask_confirm("Discard this unsaved result and start a fresh setup?")) return;
      const saved_context = current_experiment;
      current_experiment = null;
      unsaved_output = null;
      draft = { experiment_name: "", starting_balance: "", buy_percentage: "", request_id: null };
      prepare_fresh_setup(saved_context);
      show_setup_workspace();
    });
    document.querySelector("#setup-back").addEventListener("click", () => { show_chart_workspace(); save_state(); });
    document.querySelector("#setup-cancel").addEventListener("click", async () => {
      if (await ask_confirm("Discard this unfinished setup?")) {
        draft = null;
        show_chart_workspace();
        set_chart_experiment_title("");
        save_state();
      }
    });
    document.querySelector("#compare-from-setup").addEventListener("click", () => window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Comparison coming later", message: "The current setup is still available. Comparison mode will be added in a later stage." } })));
    document.querySelector("#chart-rename").addEventListener("click", open_rename_dialog);
    document.querySelector("#results-rename").addEventListener("click", open_rename_dialog);
    document.querySelector("#chart-view-results").addEventListener("click", () => {
      if (unsaved_output) render_results(unsaved_output, false);
      else if (current_experiment) void open_history_experiment(current_experiment.id);
    });
    document.querySelector("#results-back-chart").addEventListener("click", async () => {
      show_chart_workspace();
      if (!current_experiment) { save_state(); return; }
      const experiment = current_experiment;
      const snapshot = operation_snapshot(experiment.id);
      await show_saved_price_chart(experiment, () => operation_is_current(snapshot)).catch((error) => {
        if (operation_is_current(snapshot)) window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Price chart unavailable", message: error.message } }));
      });
      if (operation_is_current(snapshot)) save_state();
    });
    document.querySelector("#retry-save").addEventListener("click", () => void retry_save());
    document.querySelector("#strategy-line-visible").addEventListener("change", (event) => window.Plotly.restyle(document.querySelector("#investment-chart"), { visible: event.currentTarget.checked }, [0]));
    document.querySelector("#rename-cancel").addEventListener("click", () => selectors.rename_dialog.close());
    document.querySelector("#rename-confirm").addEventListener("click", () => void confirm_rename());
    selectors.rename_dialog.addEventListener("cancel", (event) => event.preventDefault());
    selectors.confirm_dialog.addEventListener("cancel", (event) => event.preventDefault());
    document.querySelector("#experiment-confirm-cancel").addEventListener("click", () => finish_confirm(false));
    document.querySelector("#experiment-confirm-accept").addEventListener("click", () => finish_confirm(true));
    document.querySelector("#history-search").addEventListener("input", request_history_refresh);
    document.querySelector("#history-filter").addEventListener("change", request_history_refresh);
    document.querySelector("#history-sort").addEventListener("change", request_history_refresh);
    document.querySelector("#clear-history-filters").addEventListener("click", () => {
      document.querySelector("#history-search").value = "";
      document.querySelector("#history-filter").value = "all";
      document.querySelector("#history-sort").value = "newest";
      void load_history();
    });
    window.addEventListener("strategylab:message", (event) => {
      document.querySelector("#message-title").textContent = event.detail.title || "Message";
      document.querySelector("#message-text").textContent = event.detail.message || "";
      document.querySelector("#message-dialog").showModal();
    });
    window.addEventListener("beforeunload", (event) => {
      if (!unsaved_output) return;
      event.preventDefault();
      event.returnValue = "";
    });
  }

  if (active_token === session_token) return;
  stop_experiment_ui();
  active_token = session_token;
  is_session_current = session_is_current;
  const state = workspace_state();
  let pending_request_id = null;
  if (state.run_pending) {
    pending_request_id = state.experiment_draft?.request_id || null;
    draft = null;
    current_experiment = null;
    unsaved_output = null;
    document.querySelector("#available-etfs").value = "";
    reset_dataset_workspace();
    show_workspace("chart");
    save_workspace({ sidebar_open: false, search: "", filter: "all", sort: "newest", experiment_view: null, experiment_draft: null, saved_experiment_id: null, run_pending: false });
  } else {
    draft = state.experiment_draft || null;
    if (state.saved_experiment_id) {
      const token = active_token;
      const generation = ++request_generation;
      void get_json(`/api/experiments/${state.saved_experiment_id}`, token).then((response) => {
        if (!current() || generation !== request_generation) return;
        current_experiment = response.experiment;
        if (state.experiment_view === "results") {
          render_results(current_experiment, true);
          selectors.view_button.disabled = false;
        } else if (state.experiment_view === "chart") {
          show_chart_workspace();
          set_chart_experiment_title(current_experiment.name);
          selectors.rename_button.disabled = false;
          selectors.view_button.disabled = false;
          const experiment = current_experiment;
          const snapshot = operation_snapshot(experiment.id);
          void show_saved_price_chart(experiment, () => operation_is_current(snapshot)).then(() => {
            if (operation_is_current(snapshot)) save_state();
          }).catch((error) => {
            if (operation_is_current(snapshot)) document.querySelector("#dataset-status").textContent = error.message;
          });
        }
      }).catch(() => {
        if (current() && generation === request_generation) window.dispatchEvent(new CustomEvent("strategylab:message", { detail: { title: "Experiment unavailable", message: "This saved experiment is no longer available in your account." } }));
      });
    } else if (draft) {
      show_setup_workspace();
    } else {
      show_chart_workspace();
    }
  }
  void load_history();
  if (pending_request_id) void check_pending_run(pending_request_id, active_token, request_generation);
}
