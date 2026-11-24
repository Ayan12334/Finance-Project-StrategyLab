export function is_operation_current(snapshot, context, { check_experiment = true, check_view = true } = {}) {
  return Boolean(context.session_current)
    && snapshot.token === context.token
    && snapshot.generation === context.generation
    && (!check_experiment || snapshot.experiment_id === context.experiment_id)
    && (!check_view || snapshot.view === context.view);
}

export function apply_if_current(snapshot, context, apply, options) {
  if (!is_operation_current(snapshot, context, options)) return false;
  apply();
  return true;
}

export function draft_mode_requires_confirmation(current_mode, next_mode) {
  return Boolean(current_mode && current_mode !== next_mode);
}

export function setup_action_for_mode(mode, draft, current_view) {
  if (draft && draft.experiment_type === mode && current_view === "chart") return "restore";
  if (draft && draft_mode_requires_confirmation(draft.experiment_type, mode)) return "confirm";
  if (draft && current_view === "setup") return "confirm";
  return "fresh";
}

export function bind_experiment_navigation({ test_button, compare_button, get_selection, await_valid_period, begin_setup, show_missing_dataset }) {
  test_button.addEventListener("click", async () => {
    if (!await await_valid_period()) {
      if (!get_selection()) show_missing_dataset("single");
      return;
    }
    if (!get_selection()) {
      show_missing_dataset("single");
      return;
    }
    await begin_setup("single");
  });
  compare_button.addEventListener("click", async () => {
    if (!await await_valid_period()) {
      if (!get_selection()) show_missing_dataset("comparison");
      return;
    }
    if (!get_selection()) {
      show_missing_dataset("comparison");
      return;
    }
    await begin_setup("comparison");
  });
}

export function activate_workspace(view, workspaces) {
  for (const [name, element] of Object.entries(workspaces)) {
    element.hidden = name !== view;
  }
  return view;
}

export function switch_workspace(view, previous_view, workspaces, request_frame) {
  activate_workspace(view, workspaces);
  if (view === "results" && previous_view !== "results") {
    request_frame(() => workspaces.results.scrollIntoView({ block: "start" }));
  }
  return view;
}

export function restore_setup_draft(draft, controls) {
  const comparison = draft?.experiment_type === "comparison";
  controls.name.value = draft?.experiment_name || "";
  controls.balance.value = draft?.starting_balance ?? "";
  controls.percentage.value = draft?.buy_percentage ?? "";
  controls.strategy.value = draft?.strategy || "buy_and_hold";
  controls.sell_percentage.value = draft?.sell_percentage || "";
  controls.short_window.value = draft?.short_window ?? 10;
  controls.long_window.value = draft?.long_window ?? 30;
  controls.strategy_a.value = draft?.strategy_a || "";
  controls.strategy_b.value = draft?.strategy_b || "";
  controls.shared_sell.value = draft?.sell_percentage || "";
  controls.short_window_a.value = draft?.short_window_a ?? 10;
  controls.long_window_a.value = draft?.long_window_a ?? 30;
  controls.short_window_b.value = draft?.short_window_b ?? 10;
  controls.long_window_b.value = draft?.long_window_b ?? 30;
  return comparison;
}
