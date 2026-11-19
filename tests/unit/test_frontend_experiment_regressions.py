from pathlib import Path


ROOT = Path(__file__).parents[2]
STATIC = ROOT / "src" / "strategylab" / "frontend" / "static" / "js"


def function_body(source: str, name: str) -> str:
    start = source.index(name)
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace:index + 1]
    raise AssertionError(f"Unclosed function {name}")


def test_mutating_async_actions_capture_and_check_the_originating_workspace():
    source = (STATIC / "experiment_ui.js").read_text(encoding="utf-8")
    for name in ("async function confirm_rename()", "async function confirm_delete(experiment)", "async function retry_save()"):
        body = function_body(source, name)
        assert "operation_snapshot(" in body
        assert "operation_is_current(snapshot)" in body
        assert "active_token)" not in body

    rename = function_body(source, "async function confirm_rename()")
    assert "current_experiment?.id !== target_experiment_id" in rename
    retry = function_body(source, "async function retry_save()")
    assert "unsaved_output !== output" in retry


def test_saved_chart_state_restores_title_results_button_marker_and_read_only_controls():
    source = (STATIC / "experiment_ui.js").read_text(encoding="utf-8")
    dataset = (STATIC / "dataset_ui.js").read_text(encoding="utf-8")
    assert '(current_experiment ? "chart" : null)' in source
    assert 'state.experiment_view === "chart"' in source
    assert "set_chart_experiment_title(current_experiment.name)" in source
    assert "selectors.view_button.disabled = false" in source
    saved_chart = function_body(dataset, "export async function show_saved_price_chart(")
    assert "purchase_marker = experiment.transactions?.find" in saved_chart
    assert "selectors.start.readOnly = true" in saved_chart
    assert "selectors.end.readOnly = true" in saved_chart
    assert "selectors.select.disabled = true" in saved_chart


def test_http_202_is_an_explicit_running_error_not_a_success_result():
    api = (STATIC / "api.js").read_text(encoding="utf-8")
    experiment = (STATIC / "experiment_ui.js").read_text(encoding="utf-8")
    response_reader = function_body(api, "async function read_response(response)")
    assert "response.status === 202" in response_reader
    assert "error.status === 202" in experiment
    assert "draft?.request_id || new_request_id()" in experiment


def test_nested_saved_chart_loads_revalidate_the_parent_operation_after_each_wait():
    dataset = (STATIC / "dataset_ui.js").read_text(encoding="utf-8")
    saved_chart = function_body(dataset, "export async function show_saved_price_chart(")
    assert saved_chart.count("if (!still_current()) return;") == 2
    assert "operation_is_current(snapshot)" in function_body(
        (STATIC / "experiment_ui.js").read_text(encoding="utf-8"),
        'document.querySelector("#results-back-chart").addEventListener',
    )
