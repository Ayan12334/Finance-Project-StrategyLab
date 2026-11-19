from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from playwright.sync_api import expect
from playwright.async_api import async_playwright


def register_and_login(page, live_server, email="student@example.com", password="Riv3r!", evidence_dir=None):
    page.goto(live_server)
    expect(page.get_by_role("heading", name="Login")).to_be_visible()
    page.get_by_role("link", name="here", exact=True).click()
    expect(page.get_by_role("heading", name="Register")).to_be_visible()
    if evidence_dir is not None:
        page.screenshot(path=str(evidence_dir / "chrome-158-register.png"), full_page=True)
    form = page.locator("#register-form")
    form.get_by_label("Enter email").fill(email)
    form.get_by_label("Enter password", exact=True).fill(password)
    form.get_by_label("Re-enter password").fill(password)
    form.get_by_role("button", name="Register").click()
    expect(page.locator("#auth-message")).to_have_text("Account created successfully")
    login_form = page.locator("#login-form")
    login_form.get_by_label("Enter email").fill(email)
    login_form.get_by_label("Enter password", exact=True).fill(password)
    login_form.get_by_role("button", name="Enter").click()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    expect(page.get_by_role("heading", name="Enter the experiment name")).to_be_visible()


def login(page, live_server, email, password="Riv3r!"):
    page.goto(live_server)
    form = page.locator("#login-form")
    form.get_by_label("Enter email").fill(email)
    form.get_by_label("Enter password").fill(password)
    form.get_by_role("button", name="Enter").click()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()


def install_test_clock(page, browser_clock):
    page.clock.install(time=datetime.fromtimestamp(browser_clock.now, timezone.utc))


def advance_test_time(page, browser_clock, seconds):
    browser_clock.advance(seconds)
    page.clock.run_for(seconds * 1000)


def test_chrome_capabilities_at_required_localhost_origin(live_server, chrome_context):
    page = chrome_context.new_page()
    page.goto(live_server)
    capabilities = page.evaluate(
        """() => ({
          secure: window.isSecureContext,
          locks: Boolean(navigator.locks),
          broadcast: typeof BroadcastChannel === 'function',
          session_storage: (() => { try { sessionStorage.setItem('probe', '1'); const ok = sessionStorage.getItem('probe') === '1'; sessionStorage.removeItem('probe'); return ok; } catch { return false; } })(),
          navigation_type: performance.getEntriesByType('navigation')[0]?.type
        })"""
    )
    assert capabilities == {
        "secure": True,
        "locks": True,
        "broadcast": True,
        "session_storage": True,
        "navigation_type": "navigate",
    }

    lock_check = page.evaluate(
        """async () => {
          let release;
          const held = new Promise((resolve) => { release = resolve; });
          let acquired;
          const got = new Promise((resolve) => { acquired = resolve; });
          const lifetime = navigator.locks.request('strategylab-capability-check', { ifAvailable: true }, async (lock) => { acquired(Boolean(lock)); if (lock) await held; });
          const first = await got;
          const second = await navigator.locks.request('strategylab-capability-check', { ifAvailable: true }, (lock) => Boolean(lock));
          release();
          await lifetime;
          return { first, second };
        }"""
    )
    assert lock_check == {"first": True, "second": False}


def test_registration_login_dashboard_and_refresh_journey(live_server, chrome_context):
    page = chrome_context.new_page()
    evidence_dir = Path(__file__).resolve().parents[2] / "docs" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    page.goto(live_server)
    page.screenshot(path=str(evidence_dir / "chrome-158-login.png"), full_page=True)
    register_and_login(page, live_server, evidence_dir=evidence_dir)
    page.screenshot(path=str(evidence_dir / "chrome-158-dashboard.png"), full_page=True)
    expect(page.locator("#toggle-history")).to_have_attribute("aria-expanded", "false")


def test_registration_mismatch_popup_email_rule_and_short_password(live_server, chrome_context):
    page = chrome_context.new_page()
    page.goto(live_server)
    page.get_by_role("link", name="here", exact=True).click()
    form = page.locator("#register-form")
    form.get_by_label("Enter email").fill("alpha@x")
    form.get_by_label("Enter password", exact=True).fill("x")
    form.get_by_label("Re-enter password").fill("y")
    form.get_by_role("button", name="Register").click()
    expect(page.locator("#message-dialog")).to_be_visible()
    expect(page.locator("#message-text")).to_have_text("Passwords don't match. Make sure to enter the same password.")
    page.keyboard.press("Escape")
    expect(page.locator("#message-dialog")).to_be_visible()
    page.locator("#dismiss-message").click()

    form.get_by_label("Enter password", exact=True).fill("x")
    form.get_by_label("Re-enter password").fill("x")
    form.get_by_role("button", name="Register").click()
    expect(page.locator("#auth-message")).to_have_text("Account created successfully")
    expect(page.locator("#application-root")).to_be_hidden()
    login_form = page.locator("#login-form")
    login_form.get_by_label("Enter email").fill("alpha@x")
    login_form.get_by_label("Enter password", exact=True).fill("x")
    login_form.get_by_role("button", name="Enter").click()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    page.reload()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    expect(page.get_by_role("heading", name="Enter the experiment name")).to_be_visible()
    expect(page.locator("#toggle-history")).to_have_attribute("aria-expanded", "false")


def test_blank_ai_view_hides_shell_and_browser_back_restores_session(live_server, chrome_context):
    page = chrome_context.new_page()
    register_and_login(page, live_server, "ai-page@example.com")
    page.get_by_role("button", name="Create a strategy with AI").click()
    expect(page.locator("#application-root")).to_be_hidden()
    assert page.locator("body").inner_text().strip() == ""
    assert page.title() == ""
    page.go_back()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    assert page.locator("#application-root").is_visible()
    assert page.locator("#auth-root").is_hidden()


def test_back_from_blank_ai_hides_workspace_until_revoked_session_is_checked(
    live_server, chrome_context, session_response_gate
):
    page = chrome_context.new_page()
    register_and_login(page, live_server, "ai-revoked@example.com")
    token = page.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    page.get_by_role("button", name="Create a strategy with AI").click()
    assert page.locator("body").inner_text().strip() == ""
    assert chrome_context.request.post(
        f"{live_server}/api/accounts/logout", headers={"Authorization": f"Bearer {token}"}
    ).status == 200

    session_response_gate.arm()
    page.go_back()
    assert session_response_gate.entered.wait(timeout=5)
    expect(page.locator("#startup-state")).to_be_visible()
    expect(page.locator("#application-root")).to_be_hidden()
    session_response_gate.release()
    expect(page.get_by_role("heading", name="Login")).to_be_visible()
    expect(page.locator("#auth-message")).to_have_text("Session expired")


def test_guide_dashboard_repeated_navigation_and_refresh(live_server, chrome_context):
    page = chrome_context.new_page()
    register_and_login(page, live_server, "guide-navigation@example.com")
    guide_link = page.get_by_role("link", name="Strategy guide")
    guide_link.click()
    expect(page.get_by_role("heading", name="Strategy guide")).to_be_visible()
    expect(page.get_by_role("heading", name="Buy and hold")).to_be_visible()
    page.get_by_role("link", name="Dashboard").click()
    expect(page.get_by_role("heading", name="Enter the experiment name")).to_be_visible()
    guide_link.click()
    page.reload()
    expect(page.get_by_role("heading", name="Strategy guide")).to_be_visible()
    page.go_back()
    expect(page.get_by_role("heading", name="Enter the experiment name")).to_be_visible()
    page.go_back()
    expect(page.get_by_role("heading", name="Strategy guide")).to_be_visible()


def test_periodic_passive_check_recovers_missed_logout_without_affecting_other_account(
    live_server, chrome_context, browser_clock
):
    chrome_context.add_init_script(
        """(() => {
          const NativeChannel = window.BroadcastChannel;
          window.BroadcastChannel = class extends NativeChannel {
            postMessage(message) {
              if (this.name.startsWith('strategylab-account-')) return;
              return super.postMessage(message);
            }
          };
        })();"""
    )
    first = chrome_context.new_page()
    install_test_clock(first, browser_clock)
    register_and_login(first, live_server, "missed-notice@example.com")
    second = chrome_context.new_page()
    install_test_clock(second, browser_clock)
    login(second, live_server, "missed-notice@example.com")
    other = chrome_context.new_page()
    install_test_clock(other, browser_clock)
    register_and_login(other, live_server, "unaffected@example.com")

    first_token = first.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    second_token = second.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    other_token = other.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    initial_session = chrome_context.request.get(
        f"{live_server}/api/accounts/session", headers={"Authorization": f"Bearer {second_token}"}
    ).json()
    logout = chrome_context.request.post(
        f"{live_server}/api/accounts/logout", headers={"Authorization": f"Bearer {first_token}"}
    )
    assert logout.status == 200

    browser_clock.advance(30)
    for page in (first, second, other):
        page.clock.run_for(30_000)
    expect(first.get_by_role("heading", name="Login")).to_be_visible()
    expect(second.get_by_role("heading", name="Login")).to_be_visible()
    expect(other.get_by_role("navigation", name="Main navigation")).to_be_visible()
    status = chrome_context.request.get(
        f"{live_server}/api/accounts/session", headers={"Authorization": f"Bearer {other_token}"}
    )
    assert status.status == 200
    assert initial_session["expires_at"] > browser_clock.now
    assert status.json()["expires_at"] == initial_session["expires_at"]


def test_activity_renewal_trailing_report_and_passive_checks_do_not_extend_idle_deadline(
    live_server, chrome_context, browser_clock
):
    page = chrome_context.new_page()
    install_test_clock(page, browser_clock)
    register_and_login(page, live_server, "activity-clock@example.com")
    token = page.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    headers = {"Authorization": f"Bearer {token}"}
    initial = chrome_context.request.get(f"{live_server}/api/accounts/session", headers=headers).json()

    advance_test_time(page, browser_clock, 60)
    passive = chrome_context.request.get(f"{live_server}/api/accounts/session", headers=headers).json()
    assert passive["expires_at"] == initial["expires_at"]

    activity_responses = []
    page.on(
        "response",
        lambda response: activity_responses.append(response)
        if response.url.endswith("/api/accounts/activity")
        else None,
    )
    with page.expect_response(lambda response: response.url.endswith("/api/accounts/activity")):
        page.locator("#toggle-history").click()
    first_renewal = activity_responses[-1].json()
    assert first_renewal["expires_at"] > initial["expires_at"]

    advance_test_time(page, browser_clock, 5)
    page.locator("#history-search").fill("first activity")
    assert len(activity_responses) == 1
    advance_test_time(page, browser_clock, 9)
    assert len(activity_responses) == 1
    with page.expect_response(lambda response: response.url.endswith("/api/accounts/activity")):
        advance_test_time(page, browser_clock, 1)
    trailing_renewal = activity_responses[-1].json()
    assert trailing_renewal["expires_at"] > first_renewal["expires_at"]

    renewed_session = chrome_context.request.get(f"{live_server}/api/accounts/session", headers=headers).json()
    assert renewed_session["expires_at"] == trailing_renewal["expires_at"]
    seconds_to_original_deadline = initial["expires_at"] - browser_clock.now
    advance_test_time(page, browser_clock, seconds_to_original_deadline)
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    assert chrome_context.request.get(f"{live_server}/api/accounts/session", headers=headers).json()["expires_at"] == trailing_renewal["expires_at"]


def test_bfcache_restore_hides_content_during_handover_and_revalidation(
    live_server, chrome_context, browser_clock, session_response_gate
):
    page = chrome_context.new_page()
    install_test_clock(page, browser_clock)
    register_and_login(page, live_server, "bfcache@example.com")
    token = page.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    peer = chrome_context.new_page()
    peer.goto(live_server)
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))")
    peer_result = peer.evaluate(
        """async (credential) => {
          const ownership = await import('/static/js/tab_ownership.js');
          const result = await ownership.acquire_tab(credential, 0);
          window.__release_test_owner = ownership.release_tab;
          return result.status;
        }""",
        token,
    )
    assert peer_result == "owned"

    session_response_gate.arm()
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
    expect(page.locator("#startup-state")).to_be_visible()
    expect(page.locator("#application-root")).to_be_hidden()
    peer.evaluate("window.__release_test_owner()")
    assert session_response_gate.entered.wait(timeout=5)
    expect(page.locator("#application-root")).to_be_hidden()
    session_response_gate.release()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()

    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))")
    logout = chrome_context.request.post(
        f"{live_server}/api/accounts/logout", headers={"Authorization": f"Bearer {token}"}
    )
    assert logout.status == 200
    session_response_gate.arm()
    page.evaluate("window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
    assert session_response_gate.entered.wait(timeout=5)
    expect(page.locator("#startup-state")).to_be_visible()
    expect(page.locator("#application-root")).to_be_hidden()
    session_response_gate.release()
    expect(page.get_by_role("heading", name="Login")).to_be_visible()
    expect(page.locator("#auth-message")).to_have_text("Session expired")
    expect(page.locator("#application-root")).to_be_hidden()


def test_real_chrome_back_never_shows_a_cached_shell_before_validation(
    live_server, chrome_context, session_response_gate
):
    chrome_context.add_init_script(
        "window.__persisted_pageshow = false; window.addEventListener('pageshow', event => { window.__persisted_pageshow = event.persisted; });"
    )
    page = chrome_context.new_page()
    register_and_login(page, live_server, "browser-back@example.com")
    session_requests = []
    page.on(
        "request",
        lambda request: session_requests.append(request.url)
        if request.url.endswith("/api/accounts/session")
        else None,
    )
    page.goto(f"{live_server}/__browser_test/outside")
    session_response_gate.arm()
    page.go_back()

    if session_response_gate.entered.wait(timeout=1):
        expect(page.locator("#startup-state")).to_be_visible()
        expect(page.locator("#application-root")).to_be_hidden()
        assert page.evaluate("window.__persisted_pageshow") is True
        session_response_gate.release()
        expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    else:
        expect(page.get_by_role("heading", name="Login")).to_be_visible()
        expect(page.locator("#application-root")).to_be_hidden()
        assert page.evaluate("window.__persisted_pageshow") is False
        assert session_requests == []


def test_restore_network_failure_releases_ownership_and_retry_succeeds(live_server, chrome_context):
    page = chrome_context.new_page()
    register_and_login(page, live_server, "restore-retry@example.com")
    token = page.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    first_request = {"failed": False}

    def fail_one_validation(route):
        if not first_request["failed"]:
            first_request["failed"] = True
            route.abort()
        else:
            route.continue_()

    page.route("**/api/accounts/session", fail_one_validation)
    page.reload()
    expect(page.get_by_role("heading", name="Session check needed")).to_be_visible()
    expect(page.locator("#application-root")).to_be_hidden()
    assert page.evaluate("sessionStorage.getItem('strategylab.tab_token')") == token
    page.unroute("**/api/accounts/session", fail_one_validation)
    page.locator("#retry-session").click()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()


def test_delayed_old_validation_cannot_change_a_later_login(
    live_server, chrome_context, session_response_gate
):
    page = chrome_context.new_page()
    register_and_login(page, live_server, "stale-response@example.com")
    old_token = page.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    session_response_gate.arm()
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    assert session_response_gate.entered.wait(timeout=5)

    page.locator(".profile-menu summary").click()
    page.locator("#logout-button").click()
    page.locator("#confirm-accept").click()
    expect(page.get_by_role("heading", name="Login")).to_be_visible()
    form = page.locator("#login-form")
    form.get_by_label("Enter email").fill("stale-response@example.com")
    form.get_by_label("Enter password").fill("Riv3r!")
    form.get_by_role("button", name="Enter").click()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    new_token = page.evaluate("sessionStorage.getItem('strategylab.tab_token')")
    assert new_token != old_token

    session_response_gate.release()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    assert chrome_context.request.get(
        f"{live_server}/api/accounts/session", headers={"Authorization": f"Bearer {new_token}"}
    ).status == 200


def test_opener_created_tab_does_not_reuse_copied_session_storage(live_server, chrome_context):
    chrome_context.add_init_script(
        "window.__initial_strategylab_token = sessionStorage.getItem('strategylab.tab_token')"
    )
    page = chrome_context.new_page()
    register_and_login(page, live_server, "opener@example.com")
    with chrome_context.expect_page() as new_page_info:
        page.evaluate("window.open('/dashboard', '_blank')")
    duplicate = new_page_info.value
    duplicate.wait_for_load_state("domcontentloaded")
    expect(duplicate.get_by_role("heading", name="Login")).to_be_visible()
    expect(page.get_by_role("navigation", name="Main navigation")).to_be_visible()
    assert duplicate.evaluate("performance.getEntriesByType('navigation')[0]?.type") == "navigate"
    assert duplicate.evaluate("window.__initial_strategylab_token")
    assert duplicate.evaluate("sessionStorage.getItem('strategylab.tab_token')") is None


def test_opener_copy_is_rejected_when_source_closes_before_startup_check(live_server, tmp_path):
    async def run_check():
        async with async_playwright() as playwright:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(tmp_path / "chrome-source-close-profile"),
                channel="chrome",
                headless=True,
                viewport={"width": 1280, "height": 800},
                args=["--no-first-run", "--disable-default-apps"],
            )
            await context.add_init_script(
                "window.__initial_strategylab_token = sessionStorage.getItem('strategylab.tab_token')"
            )
            source = await context.new_page()
            await source.goto(live_server)
            await source.get_by_role("link", name="here", exact=True).click()
            register_form = source.locator("#register-form")
            await register_form.get_by_label("Enter email").fill("source-close@example.com")
            await register_form.get_by_label("Enter password", exact=True).fill("Riv3r!")
            await register_form.get_by_label("Re-enter password").fill("Riv3r!")
            await register_form.get_by_role("button", name="Register").click()
            login_form = source.locator("#login-form")
            await login_form.get_by_label("Enter email").fill("source-close@example.com")
            await login_form.get_by_label("Enter password", exact=True).fill("Riv3r!")
            await login_form.get_by_role("button", name="Enter").click()
            await source.get_by_role("navigation", name="Main navigation").wait_for()
            source_token = await source.evaluate("sessionStorage.getItem('strategylab.tab_token')")

            app_script_reached = asyncio.Event()
            allow_app_script = asyncio.Event()
            hold_next_script = {"enabled": True}

            async def delay_first_app_script(route):
                if hold_next_script["enabled"]:
                    hold_next_script["enabled"] = False
                    app_script_reached.set()
                    await allow_app_script.wait()
                await route.continue_()

            copied_session_checks = []
            async def record_session_check(route):
                copied_session_checks.append(route.request.url)
                await route.continue_()

            await context.route("**/static/js/app.js", delay_first_app_script)
            await context.route("**/api/accounts/session", record_session_check)
            async with context.expect_page() as duplicate_info:
                await source.evaluate("window.open('/dashboard', '_blank')")
            duplicate = await duplicate_info.value
            await asyncio.wait_for(app_script_reached.wait(), timeout=5)
            await source.close()
            allow_app_script.set()
            await duplicate.wait_for_load_state("domcontentloaded")
            await duplicate.get_by_role("heading", name="Login").wait_for()
            initial_copied_token = await duplicate.evaluate("window.__initial_strategylab_token")
            remaining_token = await duplicate.evaluate("sessionStorage.getItem('strategylab.tab_token')")
            protected_checks = list(copied_session_checks)
            account_status = await context.request.get(
                f"{live_server}/api/accounts/session",
                headers={"Authorization": f"Bearer {source_token}"},
            )
            await context.close()
            return initial_copied_token, remaining_token, protected_checks, account_status.status

    initial_token, remaining_token, protected_checks, source_status = asyncio.run(run_check())
    assert initial_token
    assert remaining_token is None
    assert protected_checks == []
    assert source_status == 200


def test_duplicate_owner_lock_wait_is_bounded_and_leaves_no_queued_request(live_server, chrome_context):
    source = chrome_context.new_page()
    register_and_login(source, live_server, "lock-timeout@example.com")
    token = source.evaluate("sessionStorage.getItem('strategylab.tab_token')")

    copy = chrome_context.new_page()
    copy.goto(live_server)
    result = copy.evaluate(
        """async (credential) => {
          const { acquire_tab } = await import('/static/js/tab_ownership.js');
          const started = performance.now();
          const ownership = await acquire_tab(credential, 2000);
          const elapsed = performance.now() - started;
          const state = await navigator.locks.query();
          return { status: ownership.status, elapsed, pending: state.pending.length, held: state.held.length };
        }""",
        token,
    )

    assert result["status"] == "ambiguous"
    assert result["elapsed"] <= 2050
    assert result["pending"] == 0
    assert result["held"] >= 1
    expect(copy.get_by_role("heading", name="Login")).to_be_visible()
    expect(source.get_by_role("navigation", name="Main navigation")).to_be_visible()


def test_concurrent_account_sessions_and_account_wide_logout(live_server, chrome_context):
    first = chrome_context.new_page()
    register_and_login(first, live_server, "one@example.com")

    second_same_account = chrome_context.new_page()
    login(second_same_account, live_server, "one@example.com")

    other_account = chrome_context.new_page()
    other_account.goto(live_server)
    other_account.get_by_role("link", name="here", exact=True).click()
    form = other_account.locator("#register-form")
    form.get_by_label("Enter email").fill("two@example.com")
    form.get_by_label("Enter password", exact=True).fill("Riv3r!")
    form.get_by_label("Re-enter password").fill("Riv3r!")
    form.get_by_role("button", name="Register").click()
    login_form = other_account.locator("#login-form")
    login_form.get_by_label("Enter email").fill("two@example.com")
    login_form.get_by_label("Enter password", exact=True).fill("Riv3r!")
    login_form.get_by_role("button", name="Enter").click()
    expect(other_account.get_by_role("navigation", name="Main navigation")).to_be_visible()

    first.locator(".profile-menu summary").click()
    first.locator("#logout-button").click()
    expect(first.locator("#confirm-dialog")).to_be_visible()
    expect(first.locator("#confirm-text")).to_contain_text("every tab")
    first.locator("#confirm-cancel").click()
    expect(first.get_by_role("navigation", name="Main navigation")).to_be_visible()
    expect(second_same_account.get_by_role("navigation", name="Main navigation")).to_be_visible()
    expect(other_account.get_by_role("navigation", name="Main navigation")).to_be_visible()
    first.locator(".profile-menu summary").click()
    first.locator("#logout-button").click()
    first.locator("#confirm-accept").click()
    expect(first.get_by_role("heading", name="Login")).to_be_visible()
    expect(second_same_account.get_by_role("heading", name="Login")).to_be_visible(timeout=5000)
    expect(other_account.get_by_role("navigation", name="Main navigation")).to_be_visible()


def test_open_page_expires_after_inactivity_without_refresh(live_server, chrome_context, browser_clock):
    page = chrome_context.new_page()
    install_test_clock(page, browser_clock)
    register_and_login(page, live_server, "expiry@example.com")
    page.locator(".profile-menu summary").click()
    page.locator("#logout-button").click()
    expect(page.locator("#confirm-dialog")).to_be_visible()
    advance_test_time(page, browser_clock, 1800)
    expect(page.get_by_role("heading", name="Login")).to_be_visible()
    expect(page.locator("#auth-message")).to_have_text("Session expired")
    expect(page.locator("#confirm-dialog")).to_be_hidden()


def test_sidebar_empty_controls_and_narrow_layout(live_server, chrome_context):
    page = chrome_context.new_page()
    page.set_viewport_size({"width": 1024, "height": 768})
    register_and_login(page, live_server, "sidebar@example.com")
    expect(page.locator("#history-sidebar")).to_be_hidden()
    page.locator("#toggle-history").click()
    expect(page.locator("#empty-history")).to_have_text("No saved experiments yet")
    page.locator("#history-search").fill("anything")
    expect(page.locator("#empty-history")).to_have_text("No experiment found")
    page.locator("#history-search").fill("")
    page.locator("#history-filter").select_option("single")
    expect(page.locator("#empty-history")).to_have_text("No experiment found")
    page.locator("#history-filter").select_option("etf")
    expect(page.locator("#empty-history")).to_have_text("No experiment found")
    page.locator("#clear-history-filters").click()
    expect(page.locator("#history-search")).to_have_value("")
    expect(page.locator("#history-sort")).to_have_value("newest")
    page.set_viewport_size({"width": 620, "height": 800})
    assert page.locator("body").evaluate("element => element.scrollWidth <= window.innerWidth + 2")
    evidence_dir = Path(__file__).resolve().parents[2] / "docs" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(evidence_dir / "chrome-158-narrow.png"), full_page=True)
    expect(page.get_by_role("button", name="Test a strategy")).to_be_visible()
    page.get_by_role("button", name="Test a strategy").click()
    expect(page.locator("#message-dialog")).to_be_visible()
    expect(page.locator("#message-text")).to_have_text("Select an ETF first.")
    page.keyboard.press("Escape")
    expect(page.locator("#message-dialog")).to_be_visible()
    page.locator("#dismiss-message").click()
