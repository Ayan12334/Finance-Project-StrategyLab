# Finance-Project-StrategyLab

StrategyLab is a local final-year Computer Science project about finance. Stage 1 provides the application foundation: local accounts, per-tab sessions, shared navigation, an empty experiment dashboard and a short strategy guide.

## Requirements

- Windows
- Python 3.12 x64
- Google Chrome (browser verification uses the installed Chrome channel)

## Setup in PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

Run the app at the single supported local origin used for tab checks:

```powershell
.\.venv\Scripts\python.exe -m flask --app strategylab:create_app run --host localhost --port 5000
```

Open <http://localhost:5000>. The database is created at `instance/strategylab.sqlite3`. The `instance/` directory is ignored by Git.

Run backend tests (terminal only):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit -q
```

The repository also contains Playwright browser tests under `tests/browser`. They were not rerun for the latest session-lifecycle changes; browser acceptance is being completed manually.

## Stage 1 boundaries

The dashboard has no price records, experiment history, financial calculations or results. Test and Compare explain that an ETF must be selected first. The AI-creation button opens a blank same-document view and makes no model request. The guide describes future strategy rules without running them.

Stage 1 implements registration and login, case-sensitive email identity, hashed passwords, per-tab server sessions with 30-minute idle expiry and same-account logout. A new navigation does not restore a copied `sessionStorage` credential; an authenticated reload must reacquire tab ownership and pass server validation.

The browser exposes no standard, non-copyable tab identifier to web applications. Chrome's Duplicate tab behaviour is therefore an explicit manual acceptance check. User-reported checks on an earlier version confirmed that native Duplicate showed Login while the original stayed logged in. The source-closed-before-first-check timing case remains unverified. If Chrome treats a duplicate like a reload, this web-only design cannot reliably distinguish it from refresh restoration; see `docs/decisions/session_design.md`.

## Tests and evidence

See `docs/report_notes.md` for evidence and the manual checklist. Start the app at `http://localhost:5000` with the command above. No market data or user credentials are included in the repository.
