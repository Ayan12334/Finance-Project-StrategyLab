import { ApiError, get_json, send_json } from "./api.js";
import { dataset_workspace_fields, on_dashboard_visible, reset_dataset_workspace, start_dataset_ui, stop_dataset_ui } from "./dataset_ui.js";
import { confirm_experiment_navigation, start_experiment_ui, stop_experiment_ui } from "./experiment_ui.js";
import {
  TOKEN_KEY,
  WORKSPACE_KEY,
  acquire_tab,
  clear_tab_state,
  is_tab_owner,
  read_stored_token,
  release_tab,
  save_workspace,
  stored_workspace,
} from "./tab_ownership.js";

const ACTIVITY_REPORT_INTERVAL_MS = 15_000;
const SESSION_CHECK_INTERVAL_MS = 30_000;
const SESSION_HANDOVER_TIMEOUT_MS = 2_000;
const selectors = {
  startup: document.querySelector("#startup-state"),
  auth_root: document.querySelector("#auth-root"),
  login_view: document.querySelector("#login-view"),
  register_view: document.querySelector("#register-view"),
  recovery_view: document.querySelector("#session-recovery"),
  application_root: document.querySelector("#application-root"),
  dashboard_view: document.querySelector("#dashboard-view"),
  guide_view: document.querySelector("#guide-view"),
  auth_message: document.querySelector("#auth-message"),
  recovery_message: document.querySelector("#recovery-message"),
  network_message: document.querySelector("#session-network-message"),
  message_dialog: document.querySelector("#message-dialog"),
  message_title: document.querySelector("#message-title"),
  message_text: document.querySelector("#message-text"),
  confirm_dialog: document.querySelector("#confirm-dialog"),
  confirm_text: document.querySelector("#confirm-text"),
};

let active_token = null;
let active_account = null;
let expiry_timer = null;
let activity_timer = null;
let session_check_timer = null;
let pending_activity = false;
let last_activity_sent_at = 0;
let lifecycle_installed = false;
let account_channel = null;
let account_channel_email = null;
let lifecycle_generation = 0;
let session_request = null;
let activity_request = null;
let page_suspended = false;

function navigation_type() {
  return performance.getEntriesByType("navigation")[0]?.type || "navigate";
}

function route_from_location() {
  const path = window.location.pathname;
  if (path === "/register") return "register";
  if (path === "/strategy-guide") return "guide";
  if (path === "/create-strategy-ai") return "blank";
  return "dashboard";
}

function set_auth_message(message = "") {
  selectors.auth_message.textContent = message;
  selectors.auth_message.hidden = !message;
}

function credential_bound_error(email, password, confirmation = "") {
  if (email.length > 1024) return "Email must be 1,024 characters or fewer.";
  if (password.length > 4096) return "Password must be 4,096 characters or fewer.";
  if (confirmation.length > 4096) return "Re-entered password must be 4,096 characters or fewer.";
  return "";
}

function show_auth(view = "login", message = "") {
  teardown_authenticated_lifecycle();
  active_token = null;
  active_account = null;
  release_tab();
  close_dialogs();
  selectors.startup.hidden = true;
  selectors.application_root.hidden = true;
  selectors.auth_root.hidden = false;
  selectors.login_view.hidden = view !== "login";
  selectors.register_view.hidden = view !== "register";
  selectors.recovery_view.hidden = view !== "recovery";
  document.querySelector(".profile-menu").open = false;
  set_auth_message(view === "login" ? message : "");
  document.body.classList.remove("blank-view");
  document.title = "StrategyLab";
  if (view === "login") document.querySelector("#login-email").focus();
  if (view === "register") document.querySelector("#register-email").focus();
  if (view === "recovery") {
    selectors.recovery_message.textContent = message || "StrategyLab could not confirm this tab's session. Your saved tab state has been kept.";
    document.querySelector("#retry-session").focus();
  }
}

function close_dialogs() {
  if (selectors.message_dialog.open) selectors.message_dialog.close();
  if (selectors.confirm_dialog.open) selectors.confirm_dialog.close();
  document.querySelector("#confirm-accept").disabled = false;
}

function show_checking_state(message = "Checking your session…") {
  close_dialogs();
  selectors.auth_root.hidden = true;
  selectors.application_root.hidden = true;
  selectors.startup.textContent = message;
  selectors.startup.hidden = false;
  document.body.classList.remove("blank-view");
  document.title = "StrategyLab";
}

function show_network_message(message = "") {
  selectors.network_message.textContent = message;
  selectors.network_message.hidden = !message;
}

function show_application(route = "dashboard") {
  selectors.startup.hidden = true;
  selectors.auth_root.hidden = true;
  selectors.application_root.hidden = false;
  selectors.dashboard_view.hidden = route !== "dashboard";
  selectors.guide_view.hidden = route !== "guide";
  document.querySelectorAll(".main-nav a").forEach((link) => {
    if (link.dataset.route === route) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  document.body.classList.remove("blank-view");
  document.title = route === "guide" ? "Strategy guide — StrategyLab" : "StrategyLab";
  if (route === "dashboard") {
    restore_dashboard_state();
    const token = active_token;
    const generation = lifecycle_generation;
    start_dataset_ui(token, () => is_current_session(token, generation));
    start_experiment_ui(token, () => is_current_session(token, generation));
    on_dashboard_visible();
  }
}

function show_blank_view() {
  selectors.startup.hidden = true;
  selectors.auth_root.hidden = true;
  selectors.application_root.hidden = true;
  document.body.classList.add("blank-view");
  document.title = "";
}

function clear_workspace_inputs() {
  reset_dataset_workspace();
  for (const form of document.querySelectorAll("form")) form.reset();
  save_workspace({ sidebar_open: false, search: "", filter: "all", sort: "newest" });
}

function restore_dashboard_state() {
  const workspace = stored_workspace();
  const open = Boolean(workspace.sidebar_open);
  const layout = document.querySelector(".dashboard-layout");
  const sidebar = document.querySelector("#history-sidebar");
  const toggle = document.querySelector("#toggle-history");
  layout.classList.toggle("sidebar-open", open);
  sidebar.hidden = !open;
  toggle.setAttribute("aria-expanded", String(open));
  document.querySelector("#history-search").value = workspace.search || "";
  document.querySelector("#history-filter").value = workspace.filter || "all";
  document.querySelector("#history-sort").value = workspace.sort || "newest";
  update_empty_history();
}

function current_workspace() {
  return {
    ...dataset_workspace_fields(),
    sidebar_open: !document.querySelector("#history-sidebar").hidden,
    search: document.querySelector("#history-search").value,
    filter: document.querySelector("#history-filter").value,
    sort: document.querySelector("#history-sort").value,
  };
}

function update_empty_history() {
  const has_search = document.querySelector("#history-search").value.length > 0;
  const has_filter = document.querySelector("#history-filter").value !== "all";
  document.querySelector("#empty-history").textContent = has_search || has_filter ? "No experiment found" : "No saved experiments yet";
}

function route_path(route) {
  if (route === "register") return "/register";
  if (route === "guide") return "/strategy-guide";
  if (route === "blank") return "/create-strategy-ai";
  if (route === "login") return "/login";
  return "/dashboard";
}

function navigate(route, replace = false) {
  if (route === "blank" && !active_token) route = "login";
  const state = { strategylab_view: route };
  if (replace) history.replaceState(state, "", route_path(route));
  else history.pushState(state, "", route_path(route));
  render_route(route);
}

function render_route(route) {
  if (!active_token || !is_tab_owner()) {
    if (route === "register") show_auth("register");
    else show_auth("login");
    return;
  }
  if (route === "blank") {
    show_blank_view();
    return;
  }
  show_application(route === "guide" ? "guide" : "dashboard");
}

function set_expiry_timer(expires_at) {
  window.clearTimeout(expiry_timer);
  const remaining = Math.max(0, expires_at * 1000 - Date.now());
  const token = active_token;
  const generation = lifecycle_generation;
  expiry_timer = window.setTimeout(() => {
    if (!is_current_session(token, generation)) return;
    void revalidate_session();
  }, remaining);
}

function is_current_session(token, generation) {
  return Boolean(token && active_token === token && lifecycle_generation === generation && is_tab_owner() && !page_suspended);
}

async function make_account_channel(email, token, generation) {
  if (!window.BroadcastChannel || !crypto.subtle || account_channel_email === email) return;
  const email_bytes = new TextEncoder().encode(email);
  const digest = await crypto.subtle.digest("SHA-256", email_bytes);
  if (!is_current_session(token, generation)) return;
  const name = Array.from(new Uint8Array(digest), (value) => value.toString(16).padStart(2, "0")).join("");
  account_channel?.close();
  account_channel_email = email;
  account_channel = new BroadcastChannel(`strategylab-account-${name}`);
  account_channel.addEventListener("message", async (event) => {
    if (event.data?.type === "logout-notice") void revalidate_session();
  });
}

function schedule_session_check(delay_ms = SESSION_CHECK_INTERVAL_MS) {
  window.clearTimeout(session_check_timer);
  if (!lifecycle_installed || !active_token || !is_tab_owner() || page_suspended) return;
  const token = active_token;
  const generation = lifecycle_generation;
  session_check_timer = window.setTimeout(async () => {
    if (!is_current_session(token, generation)) return;
    session_check_timer = null;
    await revalidate_session();
    if (is_current_session(token, generation)) schedule_session_check();
  }, delay_ms);
}

function session_status_request(token, generation) {
  if (session_request?.token === token && session_request.generation === generation) {
    return session_request.promise;
  }
  const controller = new AbortController();
  const request = { token, generation, controller, promise: null };
  request.promise = (async () => {
    try {
      return { kind: "valid", value: await get_json("/api/accounts/session", token, controller.signal) };
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return { kind: "invalid" };
      return { kind: "network", message: error.message };
    } finally {
      if (session_request === request) session_request = null;
    }
  })();
  session_request = request;
  return request.promise;
}

function setup_authenticated_lifecycle() {
  if (lifecycle_installed) return;
  lifecycle_installed = true;
  const on_activity = (event) => {
    if (!event.isTrusted || !active_token || !is_tab_owner()) return;
    pending_activity = true;
    const elapsed = Date.now() - last_activity_sent_at;
    if (elapsed >= ACTIVITY_REPORT_INTERVAL_MS) {
      void send_activity_report(false);
    } else {
      window.clearTimeout(activity_timer);
      activity_timer = window.setTimeout(
        () => void send_activity_report(false),
        ACTIVITY_REPORT_INTERVAL_MS - elapsed,
      );
    }
  };
  document.addEventListener("input", on_activity, true);
  document.addEventListener("keydown", on_activity, true);
  document.addEventListener("click", on_activity, true);
  document.addEventListener("scroll", on_activity, true);
  document.addEventListener("visibilitychange", on_visibility_change);
  window.addEventListener("pageshow", on_pageshow);
  window.addEventListener("pagehide", on_pagehide);
  document.addEventListener("strategylab:activity", on_activity);
  setup_authenticated_lifecycle.remove_listeners = () => {
    document.removeEventListener("input", on_activity, true);
    document.removeEventListener("keydown", on_activity, true);
    document.removeEventListener("click", on_activity, true);
    document.removeEventListener("scroll", on_activity, true);
    document.removeEventListener("visibilitychange", on_visibility_change);
    window.removeEventListener("pageshow", on_pageshow);
    window.removeEventListener("pagehide", on_pagehide);
    document.removeEventListener("strategylab:activity", on_activity);
  };
  schedule_session_check();
}

async function send_activity_report(keepalive) {
  if (!pending_activity || !active_token || !is_tab_owner() || page_suspended) return;
  const token = active_token;
  const generation = lifecycle_generation;
  if (activity_request?.token === token && activity_request.generation === generation) return;
  pending_activity = false;
  window.clearTimeout(activity_timer);
  last_activity_sent_at = Date.now();
  const request = { token, generation };
  activity_request = request;
  try {
    const result = await send_json("/api/accounts/activity", {}, token, keepalive);
    if (!is_current_session(token, generation)) return;
    set_expiry_timer(result.expires_at);
    show_network_message("");
  } catch (error) {
    if (!is_current_session(token, generation)) return;
    if (error instanceof ApiError && error.status === 401) expire_current_session("Session expired", token, generation);
    else {
      pending_activity = true;
      show_network_message(error.message);
    }
  } finally {
    if (activity_request === request) activity_request = null;
    if (is_current_session(token, generation) && pending_activity) {
      const delay = Math.max(0, ACTIVITY_REPORT_INTERVAL_MS - (Date.now() - last_activity_sent_at));
      window.clearTimeout(activity_timer);
      activity_timer = window.setTimeout(() => void send_activity_report(false), delay);
    }
  }
}

function on_visibility_change() {
  if (!active_token || !is_tab_owner() || page_suspended) return;
  if (document.visibilityState === "hidden") {
    if (pending_activity) void send_activity_report(true);
    return;
  }
  void revalidate_session();
}

function on_pagehide(event) {
  if (pending_activity) void send_activity_report(true);
  page_suspended = true;
  lifecycle_generation += 1;
  window.clearTimeout(expiry_timer);
  window.clearTimeout(activity_timer);
  window.clearTimeout(session_check_timer);
  session_request?.controller.abort();
  session_request = null;
  release_tab();
}

async function on_pageshow(event) {
  if (!event.persisted || !active_token) return;
  const token = active_token;
  const generation = ++lifecycle_generation;
  page_suspended = false;
  show_checking_state();
  const result = await acquire_tab(token, SESSION_HANDOVER_TIMEOUT_MS);
  if (active_token !== token || lifecycle_generation !== generation) return;
  if (result.status !== "owned") {
    show_auth("recovery", "This tab could not confirm ownership after browser restoration. Your saved tab state has been kept. Retry to check again.");
    return;
  }
  if (await revalidate_session({ recovery_on_network_error: true })) {
    setup_authenticated_lifecycle();
    schedule_session_check();
    render_route(route_from_location());
  }
}

async function revalidate_session(options = {}) {
  const token = active_token;
  const generation = lifecycle_generation;
  if (!is_current_session(token, generation)) return false;
  const result = await session_status_request(token, generation);
  if (!is_current_session(token, generation)) return false;
  if (result.kind === "invalid") {
    expire_current_session("Session expired", token, generation);
    return false;
  }
  if (result.kind === "network") {
    if (options.recovery_on_network_error) {
      show_auth("recovery", result.message);
    } else {
      show_network_message(result.message);
    }
    return false;
  }
  active_account = result.value.account.email;
  set_expiry_timer(result.value.expires_at);
  await make_account_channel(active_account, token, generation);
  if (!is_current_session(token, generation)) return false;
  show_network_message("");
  return true;
}

function teardown_authenticated_lifecycle() {
  stop_dataset_ui();
  stop_experiment_ui();
  if (lifecycle_installed) {
    setup_authenticated_lifecycle.remove_listeners?.();
    lifecycle_installed = false;
  }
  window.clearTimeout(expiry_timer);
  window.clearTimeout(activity_timer);
  window.clearTimeout(session_check_timer);
  session_request?.controller.abort();
  session_request = null;
  lifecycle_generation += 1;
  page_suspended = false;
  pending_activity = false;
  account_channel?.close();
  account_channel = null;
  account_channel_email = null;
}

function expire_current_session(message = "Session expired", token = active_token, generation = lifecycle_generation) {
  if (token && (active_token !== token || lifecycle_generation !== generation)) return;
  teardown_authenticated_lifecycle();
  active_token = null;
  active_account = null;
  release_tab();
  clear_tab_state();
  clear_workspace_inputs();
  history.replaceState({ strategylab_view: "login" }, "", "/login");
  show_auth("login", message);
}

async function restore_session(token) {
  show_checking_state();
  const ownership = await acquire_tab(token, SESSION_HANDOVER_TIMEOUT_MS);
  if (ownership.status === "unsupported") {
    show_auth("recovery", ownership.message);
    return;
  }
  if (ownership.status !== "owned") {
    show_auth("recovery", "This tab could not confirm ownership yet. Your session and workspace have been kept. Retry to check again.");
    return;
  }

  active_token = token;
  page_suspended = false;
  if (await revalidate_session({ recovery_on_network_error: true })) {
    setup_authenticated_lifecycle();
    render_route(route_from_location());
  }
}

async function establish_new_login(token) {
  const ownership = await acquire_tab(token, 0);
  if (ownership.status !== "owned") {
    show_auth("login", ownership.message || "This tab could not establish a secure session. Please try again.");
    return;
  }
  clear_tab_state();
  window.sessionStorage.setItem(TOKEN_KEY, token);
  active_token = token;
  page_suspended = false;
  clear_workspace_inputs();
  if (await revalidate_session({ recovery_on_network_error: true })) {
    setup_authenticated_lifecycle();
    history.replaceState({ strategylab_view: "dashboard" }, "", "/dashboard");
    render_route("dashboard");
  }
}

function show_message(message, title = "Message") {
  selectors.message_title.textContent = title;
  selectors.message_text.textContent = message;
  selectors.message_dialog.showModal();
  document.querySelector("#dismiss-message").focus();
}

function setup_dialogs() {
  for (const dialog of [selectors.message_dialog, selectors.confirm_dialog]) {
    dialog.addEventListener("cancel", (event) => event.preventDefault());
  }
  document.querySelector("#dismiss-message").addEventListener("click", () => selectors.message_dialog.close());
  selectors.message_dialog.addEventListener("close", () => {
    const active = document.activeElement;
    if (active === document.body) document.querySelector("#login-email").focus();
  });

  document.querySelector("#logout-button").addEventListener("click", () => {
    selectors.confirm_text.textContent = "Log out from every tab signed in to this account? Other same-account tabs will lose their unfinished work. Tabs signed in to other accounts will stay active.";
    selectors.confirm_dialog.showModal();
    document.querySelector("#confirm-cancel").focus();
  });
  document.querySelector("#confirm-cancel").addEventListener("click", () => selectors.confirm_dialog.close());
  document.querySelector("#confirm-accept").addEventListener("click", async () => {
    if (!active_token || !is_tab_owner()) return;
    const button = document.querySelector("#confirm-accept");
    button.disabled = true;
    try {
      await send_json("/api/accounts/logout", {}, active_token);
      account_channel?.postMessage({ type: "logout-notice" });
      selectors.confirm_dialog.close();
      expire_current_session("You have logged out.");
    } catch (error) {
      selectors.confirm_dialog.close();
      if (error instanceof ApiError && error.status === 401) expire_current_session("Session expired");
      else show_message(error.message, "Could not log out");
    } finally {
      button.disabled = false;
    }
  });
}

function wire_navigation() {
  document.querySelectorAll("[data-route]").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      const route = link.dataset.route;
      if (route === "register" && !active_token) navigate("register");
      else if (route === "login" && !active_token) navigate("login");
      else if (route === "guide" || route === "dashboard") {
        if (route === "guide") void confirm_experiment_navigation(route).then((accepted) => { if (accepted) navigate(route); });
        else navigate(route);
      }
    });
  });
  window.addEventListener("popstate", () => {
    if (document.body.classList.contains("experiment-running")) {
      history.replaceState({ strategylab_view: "dashboard" }, "", "/dashboard");
      show_message("Please wait until the experiment finishes.");
      return;
    }
    const route = route_from_location();
    if (!active_token) {
      show_auth(route === "register" ? "register" : "login");
      return;
    }
    if ((route === "blank" || route === "guide") && is_tab_owner()) {
      void confirm_experiment_navigation(route).then((accepted) => {
        if (accepted) render_route(route);
        else {
          history.replaceState({ strategylab_view: "dashboard" }, "", "/dashboard");
          render_route("dashboard");
        }
      });
      return;
    }
    show_checking_state();
    if (!is_tab_owner()) {
      const token = read_stored_token();
      if (token) void restore_session(token);
      else show_auth("login");
      return;
    }
    const token = active_token;
    const generation = lifecycle_generation;
    void revalidate_session({ recovery_on_network_error: true }).then((valid) => {
      if (valid && is_current_session(token, generation)) render_route(route);
    });
  });
}

function wire_dashboard() {
  document.querySelector("#toggle-history").addEventListener("click", () => {
    const sidebar = document.querySelector("#history-sidebar");
    const open = sidebar.hidden;
    sidebar.hidden = !open;
    document.querySelector(".dashboard-layout").classList.toggle("sidebar-open", open);
    document.querySelector("#toggle-history").setAttribute("aria-expanded", String(open));
    save_workspace(current_workspace());
  });
  document.querySelector("#history-search").addEventListener("input", () => {
    update_empty_history();
    save_workspace(current_workspace());
  });
  document.querySelector("#history-filter").addEventListener("change", () => {
    update_empty_history();
    save_workspace(current_workspace());
  });
  document.querySelector("#history-sort").addEventListener("change", () => save_workspace(current_workspace()));
  document.querySelector("#clear-history-filters").addEventListener("click", () => {
    document.querySelector("#history-search").value = "";
    document.querySelector("#history-filter").value = "all";
    document.querySelector("#history-sort").value = "newest";
    update_empty_history();
    save_workspace(current_workspace());
  });
  document.querySelector("#compare-strategies").addEventListener("click", () => {
    const selected = document.querySelector("#available-etfs").value;
    show_message(selected ? "Comparison testing will be added in a later stage. Your current setup has been kept." : "Select an ETF first.");
  });
  document.querySelector("#create-ai-strategy").addEventListener("click", async () => {
    if (await confirm_experiment_navigation("blank")) navigate("blank");
  });
  document.addEventListener("strategylab:run-state", (event) => {
    document.querySelectorAll("[data-route]").forEach((link) => { link.setAttribute("aria-disabled", String(event.detail.running)); });
  });
  document.addEventListener("click", (event) => {
    if (!document.body.classList.contains("experiment-running")) return;
    if (event.target.closest("[data-route], #toggle-history")) {
      event.preventDefault();
      show_message("Please wait until the experiment finishes.");
    }
  }, true);
}

function wire_forms() {
  document.querySelector("#login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") || "");
    const password = String(form.get("password") || "");
    const button = event.currentTarget.querySelector("button[type=submit]");
    button.disabled = true;
    set_auth_message("");
    const bound_error = credential_bound_error(email, password);
    if (bound_error) {
      set_auth_message(bound_error);
      document.querySelector("#login-password").value = "";
      button.disabled = false;
      return;
    }
    try {
      const result = await send_json("/api/accounts/login", { email, password });
      document.querySelector("#login-password").value = "";
      await establish_new_login(result.token);
    } catch (error) {
      document.querySelector("#login-password").value = "";
      set_auth_message(error.message);
      document.querySelector("#login-email").focus();
    } finally {
      button.disabled = false;
    }
  });

  document.querySelector("#register-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form_element = event.currentTarget;
    const form = new FormData(form_element);
    const email = String(form.get("email") || "");
    const password = String(form.get("password") || "");
    const confirmation = String(form.get("confirmation") || "");
    const button = form_element.querySelector("button[type=submit]");
    button.disabled = true;
    const bound_error = credential_bound_error(email, password, confirmation);
    if (bound_error) {
      form_element.querySelectorAll("input[type=password]").forEach((input) => { input.value = ""; });
      const message = document.createElement("p");
      message.className = "auth-message";
      message.setAttribute("role", "status");
      message.textContent = bound_error;
      document.querySelector("#register-message")?.remove();
      message.id = "register-message";
      document.querySelector("#register-heading").after(message);
      button.disabled = false;
      return;
    }
    try {
      const result = await send_json("/api/accounts/register", { email, password, confirmation });
      form_element.reset();
      document.querySelector("#register-message")?.remove();
      history.replaceState({ strategylab_view: "login" }, "", "/login");
      show_auth("login", result.message);
    } catch (error) {
      form_element.querySelectorAll("input[type=password]").forEach((input) => { input.value = ""; });
      if (error.message === "Passwords don't match. Make sure to enter the same password.") show_message(error.message);
      if (error.message !== "Passwords don't match. Make sure to enter the same password.") {
        const existing = document.querySelector("#register-message");
        if (existing) existing.remove();
        const message = document.createElement("p");
        message.id = "register-message";
        message.className = "auth-message";
        message.setAttribute("role", "status");
        message.textContent = error.message;
        document.querySelector("#register-heading").after(message);
      }
    } finally {
      button.disabled = false;
    }
  });

  document.querySelector("#retry-session").addEventListener("click", () => {
    const token = read_stored_token();
    if (!token) {
      show_auth("login");
      return;
    }
    void restore_session(token);
  });
}

function setup_profile_menu() {
  const details = document.querySelector(".profile-menu");
  document.addEventListener("click", (event) => {
    if (!details.contains(event.target)) details.open = false;
  });
}

async function bootstrap() {
  setup_dialogs();
  wire_navigation();
  wire_dashboard();
  wire_forms();
  setup_profile_menu();

  const requested_view = route_from_location();
  const navigation = navigation_type();
  let token = read_stored_token();

  // A new navigation may inherit a copied credential. Only reloads may restore it.
  if (token && navigation !== "reload") {
    clear_tab_state();
    token = null;
  }

  if (!token) {
    show_auth(requested_view === "register" ? "register" : "login");
    history.replaceState({ strategylab_view: requested_view === "register" ? "register" : "login" }, "", window.location.pathname);
    return;
  }
  await restore_session(token);
}

document.addEventListener("DOMContentLoaded", () => void bootstrap());
