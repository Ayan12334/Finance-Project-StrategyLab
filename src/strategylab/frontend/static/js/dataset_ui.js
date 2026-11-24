import { ApiError, get_json, send_json } from "./api.js";
import { render_price_chart, reset_chart_view } from "./price_chart.js";
import { bind_period_inputs, create_period_selection, format_display_date, format_period_summary, sync_period_input_intent } from "./period_selection.js";
import { save_workspace, stored_workspace } from "./tab_ownership.js";

const DATASET_ID = "iitu-lse";
const DATASET_VERSION = "2020-2024-v1";
const selectors = {
  select: document.querySelector("#available-etfs"),
  status: document.querySelector("#dataset-status"),
  retry: document.querySelector("#retry-dataset"),
  empty: document.querySelector("#chart-empty"),
  loading: document.querySelector("#chart-loading"),
  chart: document.querySelector("#price-chart"),
  controls: document.querySelector("#dataset-controls"),
  start: document.querySelector("#start-date"),
  end: document.querySelector("#end-date"),
  start_error: document.querySelector("#start-date-error"),
  end_error: document.querySelector("#end-date-error"),
  period: document.querySelector("#selected-period"),
  coverage: document.querySelector("#dataset-coverage"),
  quality: document.querySelector("#dataset-quality"),
  note: document.querySelector("#dashboard-note"),
};

let token = null;
let is_session_current = () => false;
let request_generation = 0;
let catalog = null;
let metadata = null;
let records = null;
let selected_dataset = null;
let valid_period = null;
let viewport = null;
let start_picker = null;
let end_picker = null;
let load_controller = null;
let period_selection = null;
let purchase_marker = null;
let execution_markers = [];
let marker_visibility = { A: true, B: true };
let saved_chart = false;
let saved_chart_generation = 0;

function is_current(generation) {
  return generation === request_generation && Boolean(token) && is_session_current();
}

function show_status(message = "", retry = false) {
  selectors.status.textContent = message;
  selectors.status.hidden = !message;
  selectors.retry.hidden = !retry;
}

function set_loading(loading) {
  selectors.loading.hidden = !loading;
  selectors.empty.hidden = loading || Boolean(selected_dataset);
  selectors.chart.hidden = loading || !selected_dataset;
  selectors.controls.hidden = loading || !selected_dataset;
  selectors.note.hidden = loading || Boolean(selected_dataset);
}

function set_error(message, field = "") {
  selectors.start_error.textContent = field === "start" ? message : "";
  selectors.end_error.textContent = field === "end" ? message : "";
}

function save_state() {
  const root = stored_workspace();
  root.dataset = selected_dataset ? {
    id: selected_dataset.dataset_id,
    version: selected_dataset.version,
    start_date: valid_period?.start_date || null,
    end_date: valid_period?.end_date || null,
    viewport,
    marker_visibility: { ...marker_visibility },
  } : null;
  save_workspace(root);
}

export function dataset_workspace_fields() {
  const workspace = stored_workspace();
  return { dataset: workspace.dataset || null };
}

export function reset_dataset_workspace(preserve_catalog = false) {
  request_generation += 1;
  saved_chart_generation += 1;
  load_controller?.abort();
  period_selection?.cancel();
  period_selection = null;
  selected_dataset = null;
  purchase_marker = null;
  execution_markers = [];
  marker_visibility = { A: true, B: true };
  document.querySelector("#price-marker-controls").hidden = true;
  saved_chart = false;
  valid_period = null;
  viewport = null;
  metadata = null;
  records = null;
  if (!preserve_catalog) catalog = null;
  if (start_picker) start_picker.destroy();
  if (end_picker) end_picker.destroy();
  start_picker = null;
  end_picker = null;
  selectors.select.value = "";
  selectors.select.disabled = !catalog;
  selectors.start.value = "";
  selectors.end.value = "";
  selectors.start.readOnly = false;
  selectors.end.readOnly = false;
  set_error("");
  show_status("");
  set_loading(false);
  selectors.chart.replaceChildren();
  save_state();
}

export function stop_dataset_ui() {
  request_generation += 1;
  saved_chart_generation += 1;
  load_controller?.abort();
  period_selection?.cancel();
  load_controller = null;
  period_selection = null;
  token = null;
  is_session_current = () => false;
}

function populate_picker_state() {
  const enable_dates = metadata.available_dates.map((available_date) => (date) => {
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");
    return `${date.getFullYear()}-${month}-${day}` === available_date;
  });
  if (start_picker) start_picker.destroy();
  if (end_picker) end_picker.destroy();
  const options = {
    dateFormat: "d/m/Y",
    ariaDateFormat: "d/m/Y",
    allowInput: true,
    disableMobile: true,
    enable: enable_dates,
  };
  start_picker = window.flatpickr(selectors.start, options);
  end_picker = window.flatpickr(selectors.end, options);
  bind_period_inputs({
    start_input: selectors.start,
    end_input: selectors.end,
    start_picker,
    end_picker,
    select_date: select_period_date,
  });
}

function restore_valid_inputs() {
  if (!valid_period) return;
  start_picker?.setDate(format_display_date(valid_period.start_date), false);
  end_picker?.setDate(format_display_date(valid_period.end_date), false);
}

function set_period_summary(period) {
  selectors.period.textContent = format_period_summary(period);
  selectors.coverage.textContent = `Available coverage: ${format_display_date(metadata.coverage_start)} to ${format_display_date(metadata.coverage_end)} · ${metadata.trading_record_count.toLocaleString("en-GB")} selectable trading records · dataset ${metadata.dataset_id} version ${metadata.version}`;
  selectors.quality.textContent = metadata.quality_note;
}

function draw_chart() {
  if (!metadata || !records || !selected_dataset) return;
  selectors.chart.hidden = false;
  void render_price_chart(selectors.chart, records, viewport, (next_viewport) => {
    viewport = next_viewport;
    save_state();
  }, execution_markers.length ? execution_markers.map((group) => ({ ...group, visible: marker_visibility[group.role] })) : purchase_marker).catch(() => {
    if (selected_dataset && is_session_current()) show_status("The chart could not be drawn. Retry loading this dataset.", true);
  });
}

async function load_selected_dataset(saved_state = null, parent_is_current = () => true) {
  if (!token || !catalog) return;
  const generation = ++request_generation;
  load_controller?.abort();
  load_controller = new AbortController();
  const signal = load_controller.signal;
  const item = catalog.find((candidate) => candidate.dataset_id === DATASET_ID && candidate.version === DATASET_VERSION && candidate.available);
  if (!item) return;

  execution_markers = [];
  purchase_marker = null;
  if (saved_state?.marker_visibility) marker_visibility = { A: saved_state.marker_visibility.A !== false, B: saved_state.marker_visibility.B !== false };
  document.querySelector("#price-marker-controls").hidden = true;
  set_error("");
  show_status("");
  selected_dataset = { dataset_id: DATASET_ID, version: DATASET_VERSION };
  purchase_marker = null;
  saved_chart = false;
  metadata = item;
  viewport = saved_state?.viewport || null;
  set_loading(true);
  try {
    const response = await get_json(`/api/datasets/${DATASET_ID}/${DATASET_VERSION}/prices`, token, signal);
    if (!is_current(generation) || !parent_is_current()) return;
    if (response.dataset_id !== DATASET_ID || response.version !== DATASET_VERSION || response.currency !== "GBP") {
      throw new ApiError("Dataset version or currency did not match the selected IITU version.");
    }
    records = response.records;
    if (!Array.isArray(records) || records.length !== metadata.trading_record_count) {
      throw new ApiError("The local dataset record count did not match its metadata.");
    }
    populate_picker_state();
    const proposed_start = saved_state?.start_date;
    const proposed_end = saved_state?.end_date;
    let first_period;
    try {
      first_period = await send_json(`/api/datasets/${DATASET_ID}/${DATASET_VERSION}/period`, {
        start_date: proposed_start || metadata.first_trading_date,
        end_date: proposed_end || metadata.last_trading_date,
      }, token, false, signal);
    } catch (error) {
      if (!is_current(generation) || !parent_is_current()) return;
      const has_saved_dates = Boolean(saved_state?.start_date || saved_state?.end_date);
      if (!has_saved_dates || !(error instanceof ApiError) || error.status !== 400) throw error;
      if (saved_state?.start_date || saved_state?.end_date) {
        show_status("The saved date selection is no longer valid for this dataset version. The full available period has been restored.");
      }
      first_period = await send_json(`/api/datasets/${DATASET_ID}/${DATASET_VERSION}/period`, {
        start_date: metadata.first_trading_date,
        end_date: metadata.last_trading_date,
      }, token, false, signal);
      if (!is_current(generation) || !parent_is_current()) return;
      viewport = null;
    }
    if (!is_current(generation) || !parent_is_current()) return;
    valid_period = first_period;
    period_selection = create_period_selection(first_period, async (candidate, signal) => send_json(`/api/datasets/${DATASET_ID}/${DATASET_VERSION}/period`, candidate, token, false, signal), (state) => {
      if (state.pending) {
        set_error("");
        selectors.period.textContent = `Selected period: validating ${format_display_date(state.intended_period.start_date)} to ${format_display_date(state.intended_period.end_date)}…`;
        show_status("Validating selected dates…");
        return;
      }
      if (state.error) {
        restore_valid_inputs();
        set_period_summary(state.accepted_period);
        set_error(state.error.message, state.error.field);
        show_status("The previous valid date range has been restored. Check the date error before continuing.");
        save_state();
        return;
      }
      valid_period = state.accepted_period;
      restore_valid_inputs();
      set_period_summary(valid_period);
      set_error("");
      show_status("");
      save_state();
    });
    restore_valid_inputs();
    selectors.select.value = `${DATASET_ID}|${DATASET_VERSION}`;
    selectors.select.disabled = false;
    selectors.start.readOnly = false;
    selectors.end.readOnly = false;
    selectors.start.disabled = false;
    selectors.end.disabled = false;
    set_loading(false);
    set_period_summary(valid_period);
    draw_chart();
    save_state();
    document.dispatchEvent(new CustomEvent("strategylab:dataset-ready"));
  } catch (error) {
    if (!is_current(generation) || !parent_is_current()) return;
    selected_dataset = null;
    metadata = null;
    records = null;
    valid_period = null;
    set_loading(false);
    selectors.empty.hidden = false;
    selectors.chart.hidden = true;
    selectors.controls.hidden = true;
    selectors.note.hidden = true;
    selectors.select.value = "";
    selectors.chart.replaceChildren();
    if (error instanceof ApiError && error.status === 401) show_status("Your session needs attention. Refresh the page or sign in again.");
    else show_status(`Dataset unavailable: ${error.message}`, true);
  }
}

async function load_catalog(restore_saved = true, parent_is_current = () => true) {
  if (!token) return;
  const generation = ++request_generation;
  load_controller?.abort();
  load_controller = new AbortController();
  const signal = load_controller.signal;
  show_status("");
  selectors.select.disabled = true;
  selectors.select.innerHTML = '<option value="">Loading available ETFs…</option>';
  try {
    const response = await get_json("/api/datasets", token, signal);
    if (!is_current(generation) || !parent_is_current()) return;
    catalog = response.datasets;
    selectors.select.replaceChildren(new Option("Select an ETF", ""));
    const iitu = catalog.find((item) => item.dataset_id === DATASET_ID);
    if (iitu?.available) {
      selectors.select.add(new Option("IITU — iShares S&P 500 Information Technology UCITS ETF (2020–2024)", `${DATASET_ID}|${iitu.version}`));
      selectors.select.disabled = false;
      selectors.note.textContent = "Select IITU to view the fixed historical closing-price dataset.";
    } else {
      const unavailable = new Option("IITU — Dataset unavailable", "");
      unavailable.disabled = true;
      selectors.select.add(unavailable);
      selectors.select.disabled = true;
      selectors.note.textContent = "The configured local IITU dataset could not be loaded.";
      show_status(iitu?.error || "Dataset unavailable: no local IITU data is configured.", true);
      return;
    }

    if (restore_saved) {
      const saved_dataset = stored_workspace().dataset;
      if (saved_dataset?.id) {
        if (saved_dataset.id === DATASET_ID && saved_dataset.version === iitu.version) {
          await load_selected_dataset(saved_dataset, parent_is_current);
        } else {
          show_status("The saved dataset version is unavailable. Select IITU again to reset and continue.");
        }
      }
    }
  } catch (error) {
    if (!is_current(generation) || !parent_is_current()) return;
    selectors.select.replaceChildren(new Option("IITU — Dataset unavailable", ""));
    selectors.select.disabled = true;
    selectors.note.textContent = "The configured local IITU dataset could not be loaded.";
    if (error instanceof ApiError && error.status === 401) show_status("Your session needs attention. Refresh the page or sign in again.");
    else show_status(`Dataset unavailable: ${error.message}`, true);
  }
}

async function select_period_date(field, value) {
  if (!selected_dataset || !valid_period || !metadata || saved_chart || !period_selection) return false;
  if (!format_display_date(value)) return period_selection.select(field, value);
  const available = new Set(metadata.available_dates);
  if (!available.has(value)) {
    return period_selection.reject(field, "Choose a trading date present in this dataset.");
  }
  return period_selection.select(field, value);
}

function sync_date_input_intent() {
  if (!period_selection || saved_chart) return;
  sync_period_input_intent(period_selection, { start: selectors.start.value, end: selectors.end.value }, select_period_date, (iso_date) => metadata.available_dates.includes(iso_date));
}

export async function await_valid_dataset_period() {
  if (!period_selection) return Boolean(dataset_selection());
  sync_date_input_intent();
  const state = await period_selection.when_settled();
  if (!state.valid) {
    if (state.error) {
      restore_valid_inputs();
      set_error(state.error.message, state.error.field);
      show_status("The previous valid date range has been restored. Check the date error before continuing.");
    }
    return false;
  }
  valid_period = state.period;
  return Boolean(dataset_selection());
}

export function start_dataset_ui(session_token, session_is_current) {
  if (token === session_token && catalog) return;
  stop_dataset_ui();
  token = session_token;
  is_session_current = session_is_current;
  selectors.retry.onclick = () => void load_catalog(true);
  document.querySelector("#price-markers-a").onchange = (event) => { marker_visibility.A = event.currentTarget.checked; draw_chart(); save_state(); };
  document.querySelector("#price-markers-b").onchange = (event) => { marker_visibility.B = event.currentTarget.checked; draw_chart(); save_state(); };
  selectors.select.onchange = () => {
    if (!selectors.select.value) return;
    const [id, version] = selectors.select.value.split("|");
    if (selected_dataset?.dataset_id === id && selected_dataset?.version === version) {
      restore_valid_inputs();
      return;
    }
    if (id === DATASET_ID && version === DATASET_VERSION) void load_selected_dataset(null);
  };
  document.querySelector("#reset-chart-view").onclick = () => {
    viewport = null;
    save_state();
    void reset_chart_view(selectors.chart);
  };
  void load_catalog(true);
}

export async function show_saved_price_chart(experiment, operation_is_current = () => true) {
  if (!token || !is_session_current()) throw new ApiError("Your session is no longer active.", 401);
  if (!operation_is_current()) return;
  const generation = ++saved_chart_generation;
  const session_token = token;
  const still_current = () => generation === saved_chart_generation
    && token === session_token && Boolean(is_session_current()) && operation_is_current();
  await load_catalog(false, still_current);
  if (!still_current()) return;
  if (!catalog?.some((item) => item.dataset_id === experiment.dataset_id && item.version === experiment.dataset_version && item.available)) {
    throw new ApiError("The original dataset version is unavailable. Saved results remain available.", 503);
  }
  const saved_marker_visibility = stored_workspace().dataset?.marker_visibility;
  await load_selected_dataset({ start_date: experiment.start_date, end_date: experiment.end_date, marker_visibility: saved_marker_visibility }, still_current);
  if (!still_current()) return;
  if (!records || !valid_period || valid_period.start_date !== experiment.start_date || valid_period.end_date !== experiment.end_date) {
    throw new ApiError("The saved chart period could not be restored.", 503);
  }
  execution_markers = (experiment.runs || [{ role: "A", transactions: experiment.transactions || [] }]).map((run) => ({ role: run.role, transactions: run.transactions || [] }));
  purchase_marker = null;
  marker_visibility = { A: marker_visibility.A !== false, B: marker_visibility.B !== false };
  const marker_controls = document.querySelector("#price-marker-controls");
  marker_controls.hidden = false;
  document.querySelector("#price-markers-a").checked = marker_visibility.A;
  document.querySelector("#price-markers-b").checked = marker_visibility.B;
  document.querySelector("#price-markers-b-label").hidden = execution_markers.length < 2;
  saved_chart = true;
  selectors.start.readOnly = true;
  selectors.end.readOnly = true;
  selectors.start.disabled = true;
  selectors.end.disabled = true;
  selectors.select.disabled = true;
  set_period_summary(valid_period);
  draw_chart();
}

export function prepare_fresh_setup(experiment) {
  saved_chart_generation += 1;
  saved_chart = false;
  purchase_marker = null;
  execution_markers = [];
  marker_visibility = { A: true, B: true };
  document.querySelector("#price-marker-controls").hidden = true;
  selectors.start.readOnly = false;
  selectors.end.readOnly = false;
  selectors.start.disabled = false;
  selectors.end.disabled = false;
  selectors.select.disabled = false;
  if (experiment && selected_dataset?.dataset_id === experiment.dataset_id && selected_dataset?.version === experiment.dataset_version && records) {
    valid_period = {
      dataset_id: experiment.dataset_id,
      version: experiment.dataset_version,
      start_date: experiment.start_date,
      end_date: experiment.end_date,
      trading_record_count: records.filter((item) => item.date >= experiment.start_date && item.date <= experiment.end_date).length,
      currency: "GBP",
    };
    restore_valid_inputs();
    set_period_summary(valid_period);
    draw_chart();
    save_state();
  }
}

export function set_chart_experiment_title(title) {
  document.querySelector("#chart-experiment-title").textContent = title || "Enter the experiment name";
}

export function dataset_selection() {
  if (!selected_dataset || !valid_period || !metadata) return null;
  return {
    dataset_id: selected_dataset.dataset_id,
    dataset_version: selected_dataset.version,
    start_date: valid_period.start_date,
    end_date: valid_period.end_date,
  };
}

export function on_dashboard_visible() {
  if (!selected_dataset || selectors.chart.hidden) return;
  window.requestAnimationFrame(() => window.Plotly.Plots.resize(selectors.chart));
}
