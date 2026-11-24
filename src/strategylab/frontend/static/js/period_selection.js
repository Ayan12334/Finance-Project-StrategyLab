const DISPLAY_DATE_PATTERN = /^(\d{2})\/(\d{2})\/(\d{4})$/;
const ISO_DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;

function valid_calendar_date(year, month, day) {
  const date = new Date(Date.UTC(year, month - 1, day));
  return date.getUTCFullYear() === year
    && date.getUTCMonth() === month - 1
    && date.getUTCDate() === day;
}

export function parse_display_date(value) {
  const match = DISPLAY_DATE_PATTERN.exec(String(value));
  if (!match) return null;
  const day = Number(match[1]);
  const month = Number(match[2]);
  const year = Number(match[3]);
  if (!valid_calendar_date(year, month, day)) return null;
  return `${match[3]}-${match[2]}-${match[1]}`;
}

export function format_display_date(value) {
  const match = ISO_DATE_PATTERN.exec(String(value));
  if (!match || !valid_calendar_date(Number(match[1]), Number(match[2]), Number(match[3]))) return "";
  return `${match[3]}/${match[2]}/${match[1]}`;
}

export function format_period_summary(period) {
  return `Selected period: ${format_display_date(period.start_date)} to ${format_display_date(period.end_date)} · ${period.trading_record_count.toLocaleString("en-GB")} trading records · GBP`;
}

export function iso_date_from_picker_date(date) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return null;
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const iso_date = `${year}-${month}-${day}`;
  return format_display_date(iso_date) ? iso_date : null;
}

export function create_period_selection(initial_period, validate_period, on_state_change = () => {}) {
  let accepted_period = initial_period;
  let intended_period = initial_period;
  let generation = 0;
  let controller = null;
  let pending_promise = Promise.resolve(true);
  let pending = false;
  let error = null;
  let cancelled = false;

  const publish = () => on_state_change({
    accepted_period,
    intended_period,
    pending,
    error,
  });

  function reject(field, message) {
    if (field !== "start" && field !== "end") throw new TypeError("Date field must be start or end.");
    error = { field, message };
    intended_period = accepted_period;
    pending = false;
    controller?.abort();
    generation += 1;
    publish();
    return Promise.resolve(false);
  }

  function select(field, iso_date) {
    if (cancelled) return Promise.resolve(false);
    if (field !== "start" && field !== "end") throw new TypeError("Date field must be start or end.");
    if (!format_display_date(iso_date)) {
      return reject(field, "Enter a valid date as DD/MM/YYYY.");
    }

    const candidate = {
      start_date: field === "start" ? iso_date : intended_period.start_date,
      end_date: field === "end" ? iso_date : intended_period.end_date,
    };
    intended_period = candidate;
    error = null;
    pending = true;
    const current_generation = ++generation;
    controller?.abort();
    controller = new AbortController();
    const signal = controller.signal;
    publish();

    pending_promise = (async () => {
      try {
        const period = await validate_period(candidate, signal);
        if (current_generation !== generation) return false;
        accepted_period = period;
        intended_period = period;
        pending = false;
        error = null;
        publish();
        return true;
      } catch (validation_error) {
        if (current_generation !== generation) return false;
        intended_period = accepted_period;
        pending = false;
        error = {
          field,
          message: validation_error?.message || "The selected date range could not be validated.",
        };
        publish();
        return false;
      }
    })();
    return pending_promise;
  }

  async function when_settled() {
    while (pending) {
      const current_promise = pending_promise;
      await current_promise;
      if (pending && current_promise === pending_promise) break;
    }
    return { period: accepted_period, valid: !cancelled && !pending && !error, error };
  }

  function cancel() {
    cancelled = true;
    generation += 1;
    controller?.abort();
    pending = false;
  }

  return {
    select,
    reject,
    when_settled,
    cancel,
    snapshot: () => ({ accepted_period, intended_period, pending, error }),
  };
}

export function bind_period_inputs({ start_input, end_input, start_picker, end_picker, select_date }) {
  for (const [field, input, picker] of [
    ["start", start_input, start_picker],
    ["end", end_input, end_picker],
  ]) {
    let typed_value = null;
    let calendar_selection_pending = false;
    input.oninput = (event) => {
      if (event.isTrusted === true) typed_value = event.currentTarget.value;
    };
    input.onchange = (event) => {
      if (event.isTrusted !== true || typed_value === null) return;
      const raw_value = typed_value;
      typed_value = null;
      const iso_date = parse_display_date(raw_value);
      if (iso_date) void select_date(field, iso_date);
      else void select_date(field, raw_value);
    };
    picker.calendarContainer?.addEventListener("mousedown", (event) => {
      const day = event.target?.closest?.(".flatpickr-day");
      if (day && !day.classList?.contains("flatpickr-disabled")) calendar_selection_pending = true;
    }, true);
    picker.config.onChange.push((selected_dates, date_string) => {
      if (typed_value !== null && !calendar_selection_pending) return;
      if (calendar_selection_pending) typed_value = null;
      calendar_selection_pending = false;
      const selected_date = selected_dates[0];
      const iso_date = iso_date_from_picker_date(selected_date) || parse_display_date(date_string);
      if (iso_date) {
        input.value = format_display_date(iso_date);
        void select_date(field, iso_date);
      }
    });
  }
}

export function sync_period_input_intent(period_selection, input_values, select_date, is_available) {
  const intended_period = period_selection.snapshot().intended_period;
  const changes = [
    ["start", input_values.start, format_display_date(intended_period.start_date)],
    ["end", input_values.end, format_display_date(intended_period.end_date)],
  ].filter(([, value, expected]) => value !== expected);
  for (const [field, value] of changes) {
    const iso_date = parse_display_date(value);
    if (!iso_date || !is_available(iso_date)) {
      void select_date(field, iso_date || value);
      return false;
    }
  }
  for (const [field, value] of changes) void select_date(field, parse_display_date(value));
  return true;
}
