# StrategyLab Stage 1 report notes

Updated 19 November 2026.

## Scope

Stage 1 provides the Flask/SQLite foundation, local accounts and sessions, shared navigation, an empty experiment dashboard, a strategy guide and a blank AI view. It adds no market data, calculations, experiment persistence or model calls.

## Session implementation

- The server is authoritative for session validity and 30-minute idle expiry. Passive `/api/accounts/session` requests never extend the expiry.
- Authenticated tabs check the session every 30 seconds to recover from missed logout notifications. A local deadline check also asks the server to confirm expiry.
- Meaningful interaction reports activity at most every 15 seconds, with a trailing report when activity continues during a request.
- Asynchronous session and activity responses are guarded by token, lifecycle generation and tab ownership. Page suspension and teardown abort pending status checks.
- Reload restoration reacquires a Web Lock and validates the server before rendering authenticated content. Restored pages are gated during BFCache recovery. New navigations clear copied StrategyLab state before a protected request.
- The AI view hides the application root, including navigation, while retaining the authenticated session; same-document Back returns to the authenticated route.

## Test evidence and manual reports

The terminal unit suite passed: 24 tests. Browser tests remain in `tests/browser`, but were not rerun after the latest lifecycle changes at the user's direction.

The user reported these manual passes on the latest version:

- Login and repeated refresh preserved the authenticated dashboard.
- The blank AI view hid application content, and Back restored the authenticated dashboard.
- Native Chrome Duplicate showed Login while the original stayed logged in.
- Account-wide logout and account isolation behaved as expected: cancel preserved sessions; confirming logout ended both Account A sessions while Account B stayed logged in.
- Inactivity expiry occurred without refreshing the page.
- Sidebar and basic dashboard controls behaved as expected.

The source-closed-before-first-check case remains explicitly unverified. Ordinary manual timing cannot establish that the source closed before the duplicate's first ownership check; it requires a controlled test. The reported native Duplicate pass does not establish that timing condition or a universal duplicate-tab guarantee.

## Current manual acceptance status

The implementation and the six reported manual checks are complete. Keep the source-closed-before-first-check timing condition marked unverified unless it can be established with a controlled test. Do not generalize the reported Chrome behavior into a universal duplicate-tab guarantee.
