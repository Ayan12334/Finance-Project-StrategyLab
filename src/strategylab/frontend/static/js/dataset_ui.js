import { ApiError, get_json, send_json } from "./api.js";
import { render_price_chart, reset_chart_view } from "./price_chart.js";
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
let validation_generation = 0;
let catalog = null;
let metadata = null;
let records = null;
let selected_dataset = null;
let valid_period = null;
let viewport = null;
let start_picker = null;
let end_picker = null;
let load_controller = null;
let period_controller = null;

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
  } : null;
  save_workspace(root);
}

export function dataset_workspace_fields() {
  const workspace = stored_workspace();
  return { dataset: workspace.dataset || null };
}

export function reset_dataset_workspace() {
  request_generation += 1;
  validation_generation += 1;
  load_controller?.abort();
  period_controller?.abort();
  selected_dataset = null;
  valid_period = null;
  viewport = null;
  metadata = null;
  records = null;
  catalog = null;
  if (start_picker) start_picker.destroy();
  if (end_picker) end_picker.destroy();
  start_picker = null;
  end_picker = null;
  selectors.select.value = "";
  selectors.start.value = "";
  selectors.end.value = "";
  set_error("");
  show_status("");
  set_loading(false);
  selectors.chart.replaceChildren();
  save_state();
}

export function stop_dataset_ui() {
  request_generation += 1;
  validation_generation += 1;
  load_controller?.abort();
  period_controller?.abort();
  load_controller = null;
  period_controller = null;
  token = null;
  is_session_current = () => false;
}

function populate_picker_state() {
  const enable_dates = metadata.available_dates;
  if (start_picker) start_picker.destroy();
  if (end_picker) end_picker.destroy();
  const options = {
    dateFormat: "Y-m-d",
    ariaDateFormat: "F j, Y",
    allowInput: true,
    disableMobile: true,
    enable: enable_dates,
    minDate: metadata.first_trading_date,
    maxDate: metadata.last_trading_date,
  };
  start_picker = window.flatpickr(selectors.start, {
    ...options,
    onChange: (_selected_dates, date_string) => { if (date_string) void attempt_period("start", date_string); },
  });
  end_picker = window.flatpickr(selectors.end, {
    ...options,
    onChange: (_selected_dates, date_string) => { if (date_string) void attempt_period("end", date_string); },
  });
  const typed_change = (field) => {
    const input = field === "start" ? selectors.start : selectors.end;
    input.addEventListener("change", () => {
      if (!selected_dataset || !valid_period) return;
      void attempt_period(field, input.value);
    });
  };
  typed_change("start");
  typed_change("end");
}

function restore_valid_inputs() {
  if (!valid_period) return;
  start_picker?.setDate(valid_period.start_date, false);
  end_picker?.setDate(valid_period.end_date, false);
}

function set_period_summary(period) {
  selectors.period.textContent = `Selected period: ${period.start_date} to ${period.end_date} · ${period.trading_record_count.toLocaleString("en-GB")} trading records · GBP`;
  selectors.coverage.textContent = `Available coverage: ${metadata.coverage_start} to ${metadata.coverage_end} · ${metadata.trading_record_count.toLocaleString("en-GB")} selectable trading records · dataset ${metadata.dataset_id} version ${metadata.version}`;
  selectors.quality.textContent = metadata.quality_note;
}

function draw_chart() {
  if (!metadata || !records || !selected_dataset) return;
  selectors.chart.hidden = false;
  void render_price_chart(selectors.chart, records, viewport, (next_viewport) => {
    viewport = next_viewport;
    save_state();
  }).catch(() => {
    if (selected_dataset && is_session_current()) show_status("The chart could not be drawn. Retry loading this dataset.", true);
  });
}

async function load_selected_dataset(saved_state = null) {
  if (!token || !catalog) return;
  const generation = ++request_generation;
  load_controller?.abort();
  load_controller = new AbortController();
  const signal = load_controller.signal;
  const item = catalog.find((candidate) => candidate.dataset_id === DATASET_ID && candidate.version === DATASET_VERSION && candidate.available);
  if (!item) return;

  set_error("");
  show_status("");
  selected_dataset = { dataset_id: DATASET_ID, version: DATASET_VERSION };
  metadata = item;
  viewport = saved_state?.viewport || null;
  set_loading(true);
  try {
    const response = await get_json(`/api/datasets/${DATASET_ID}/${DATASET_VERSION}/prices`, token, signal);
    if (!is_current(generation)) return;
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
      if (!is_current(generation)) return;
      const has_saved_dates = Boolean(saved_state?.start_date || saved_state?.end_date);
      if (!has_saved_dates || !(error instanceof ApiError) || error.status !== 400) throw error;
      if (saved_state?.start_date || saved_state?.end_date) {
        show_status("The saved date selection is no longer valid for this dataset version. The full available period has been restored.");
      }
      first_period = await send_json(`/api/datasets/${DATASET_ID}/${DATASET_VERSION}/period`, {
        start_date: metadata.first_trading_date,
        end_date: metadata.last_trading_date,
      }, token, false, signal);
      viewport = null;
    }
    if (!is_current(generation)) return;
    valid_period = first_period;
    restore_valid_inputs();
    selectors.select.value = `${DATASET_ID}|${DATASET_VERSION}`;
    set_loading(false);
    set_period_summary(valid_period);
    draw_chart();
    save_state();
  } catch (error) {
    if (!is_current(generation)) return;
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

async function load_catalog(restore_saved = true) {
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
    if (!is_current(generation)) return;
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
          await load_selected_dataset(saved_dataset);
        } else {
          show_status("The saved dataset version is unavailable. Select IITU again to reset and continue.");
        }
      }
    }
  } catch (error) {
    if (!is_current(generation)) return;
    selectors.select.replaceChildren(new Option("IITU — Dataset unavailable", ""));
    selectors.select.disabled = true;
    selectors.note.textContent = "The configured local IITU dataset could not be loaded.";
    if (error instanceof ApiError && error.status === 401) show_status("Your session needs attention. Refresh the page or sign in again.");
    else show_status(`Dataset unavailable: ${error.message}`, true);
  }
}

async function attempt_period(field, value) {
  if (!selected_dataset || !valid_period || !metadata) return;
  const available = new Set(metadata.available_dates);
  if (!available.has(value)) {
    restore_valid_inputs();
    set_error("Choose a trading date present in this dataset.", field);
    return;
  }
  const next = {
    start_date: field === "start" ? value : valid_period.start_date,
    end_date: field === "end" ? value : valid_period.end_date,
  };
  const generation = ++validation_generation;
  period_controller?.abort();
  period_controller = new AbortController();
  const signal = period_controller.signal;
  set_error("");
  try {
    const period = await send_json(`/api/datasets/${DATASET_ID}/${DATASET_VERSION}/period`, next, token, false, signal);
    if (generation !== validation_generation || !is_session_current()) return;
    valid_period = period;
    restore_valid_inputs();
    set_period_summary(period);
    show_status("");
    save_state();
  } catch (error) {
    if (generation !== validation_generation || !is_session_current()) return;
    restore_valid_inputs();
    if (error instanceof ApiError && error.status === 401) {
      show_status("Your session needs attention. Refresh the page or sign in again.");
    } else {
      set_error(error.message, field);
    }
  }
}

export function start_dataset_ui(session_token, session_is_current) {
  if (token === session_token && catalog) return;
  stop_dataset_ui();
  token = session_token;
  is_session_current = session_is_current;
  selectors.retry.onclick = () => void load_catalog(true);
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

export function on_dashboard_visible() {
  if (!selected_dataset || selectors.chart.hidden) return;
  window.requestAnimationFrame(() => window.Plotly.Plots.resize(selectors.chart));
}
