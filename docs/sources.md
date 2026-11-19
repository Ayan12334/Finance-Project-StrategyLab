# StrategyLab Stage 1 sources

Accessed 19 November 2026. Primary documentation used for implementation decisions:

- [Flask installation and supported Python versions](https://flask.palletsprojects.com/en/stable/installation/) — Flask runtime and dependency guidance.
- [Flask project layout](https://flask.palletsprojects.com/en/stable/tutorial/layout/) — application package and factory structure.
- [Flask SQLite tutorial](https://flask.palletsprojects.com/en/stable/tutorial/database/) — connection and SQLite patterns. Destructive reset examples are not used for startup.
- [Werkzeug security helpers](https://werkzeug.palletsprojects.com/en/stable/utils/#module-werkzeug.security) — password hashing and verification.
- [Python Packaging User Guide: src layout](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/) — installable source package layout.
- [MDN: `sessionStorage`](https://developer.mozilla.org/en-US/docs/Web/API/Window/sessionStorage) — per-tab storage and opener-copy behaviour.
- [MDN: Web Locks API](https://developer.mozilla.org/en-US/docs/Web/API/Web_Locks_API) and [`LockManager.request()`](https://developer.mozilla.org/en-US/docs/Web/API/LockManager/request) — secure-context requirement, lock lifetime, conditional acquisition and abortable queued requests.
- [MDN: PerformanceNavigationTiming.type](https://developer.mozilla.org/en-US/docs/Web/API/PerformanceNavigationTiming/type) — browser navigation classification used as one input to fresh-tab handling; actual Chrome behaviour is tested rather than assumed.
- [Playwright Python browser documentation](https://playwright.dev/python/docs/browsers) — Playwright's branded Chrome channel and temporary browser context setup.

Chosen package versions are pinned in `pyproject.toml` and `requirements.lock`. The latter records the actual Python 3.12 x64 environment used for the stage tests.
