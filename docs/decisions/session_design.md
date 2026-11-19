# Decision: independent browser-tab sessions

Date: 19 November 2026

## Server authority

Each successful login creates a new random opaque token. Only its SHA-256 digest is stored in the `sessions` table, linked to the account. Requests send the raw token in a bearer header. The server rejects missing, malformed, expired and revoked tokens. Activity is accepted only from an already valid session; passive checks do not renew the 30-minute deadline. Explicit logout revokes all active sessions for that user.

This makes the server the authorisation boundary. Browser coordination is defence in depth and UI state management; it is not a substitute for server validation.

## Browser tab ownership

The token is held in `sessionStorage`; the Web Lock name is derived from the token digest so raw bearer credentials are not exposed as lock names. A document holds its lock for its lifetime. Lock acquisition resolves through a separate signal while the callback waits on a distinct lifetime promise. Immediate acquisition uses `ifAvailable`; handover uses an abortable queued request with a maximum two-second bound. Ambiguous failure retains the credential and shell state, suppresses protected requests and offers Retry.

Chrome may copy `sessionStorage` into a newly created tab. The client therefore treats stored state found during a new navigation as copied and clears it before requesting protected data. Only a browser reload may attempt refresh restoration, and that attempt still reacquires ownership and validates the server session. BroadcastChannel is a notification mechanism only; no raw token is broadcast.

## Chrome limitation and required evidence

The standard web platform does not expose a stable, non-copyable top-level tab identifier to page JavaScript. A duplicated tab that starts with the same storage and browser-visible navigation classification as a refresh is indistinguishable from that refresh after the original closes. Web Locks alone cannot solve that case: after the original releases its lock, the copy could acquire it.

The implementation relies on a Chrome-observable distinction between a reload and a duplicated/new navigation. The user reported that, on an earlier version, Chrome's actual Duplicate tab command showed Login while the source stayed logged in. That observation does not establish the timing case where the source closes before the duplicate's first ownership check. Ordinary manual timing cannot reliably establish that ordering; treat it as unverified unless a controlled test demonstrates that the copied tab is rejected before any protected request.

If Chrome classifies the duplicate as a reload or otherwise permits copied state to restore after its source closes, the web-only mechanism cannot distinguish that copy safely from an intentional refresh. Report that limitation; do not weaken the backend checks or claim the timing condition passed.

Opener-created tabs and programmatically copied storage are useful supplemental tests, but they do not satisfy the actual Duplicate tab acceptance check.
