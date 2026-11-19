# Finance-Project-StrategyLab

StrategyLab is a local final-year Computer Science project about finance. Stage 3 adds a single buy-and-hold historical experiment to the Stage 1 account/session foundation and Stage 2 fixed private IITU dataset and chart.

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

## Prepare the private IITU dataset

The repository does not distribute market records. The preparation script requires the original private Yahoo Finance snapshot JSON. Keep the raw and prepared files under the ignored `data/private/` directory. The `.gitignore` rule was checked before copying the snapshot into that directory.

```powershell
.\.venv\Scripts\python.exe scripts\prepare_iitu_dataset.py `
  "C:\Users\ayana\Documents\Codex\2026-09-25\here-s-a-self-contained-prompt\work\feasibility\iitu_source_snapshot.private.json" `
  "data\private\iitu"
```

The default dataset location is configured in `src/strategylab/config.py`. Set `STRATEGYLAB_DATA_DIR` to another explicit private dataset directory when needed. The app verifies manifest checksums and schema when loading. If the files are missing or invalid, it reports **Dataset unavailable** and leaves the rest of the app usable.

Preparation converts GBp prices to GBP once, retains earlier context rows privately, and exposes only records from 2020–2024 for chart/date selection. See `docs/stage_2_handover.md` and `docs/report_notes.md` for counts, validation and known limitations. Source redistribution terms remain unresolved; the ignore rule prevents accidental inclusion in Git.

Run unit tests (terminal only):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit -q
```

Browser tests under `tests/browser` are not part of Stage 2 verification. Chart rendering, interactions and workspace restoration remain pending manual checks in installed Google Chrome.

## Stage 3 buy-and-hold model

Select a name, a positive GBP starting balance, a buy allocation from above 0% through 100%, and a valid IITU trading-date interval. The app makes one fractional-share purchase at the first selected record's provider-returned opening price, charges a fixed 0% fee, leaves the unallocated cash uninvested, and values retained shares at each selected close. It does not liquidate holdings, model spread/slippage, or evaluate transaction-cost sensitivity. The first selected day's portfolio return is measured from starting cash; daily volatility is population standard deviation (ddof=0). Saved results are immutable apart from renaming and remain readable without the source market files.

SQLite schema version 2 adds experiment history while preserving existing accounts and sessions. A version-1 database is backed up privately under `instance/` before the transactional migration. If a calculation succeeds but saving fails, its output is retained in process memory for up to 15 minutes, with a limit of 16 pending outputs; it is lost earlier if the server restarts or that cache fills. The app never silently recalculates an expired output.

## Stage boundaries

The dashboard displays the fixed local IITU daily closing-price series and lets the user select actual trading dates. Buy and hold can be run, saved, reopened and renamed/deleted through account-owned history. Moving-average crossover execution, comparisons, AI explanations, strategy creation, other datasets, and live data remain deferred. The AI-creation button opens a blank same-document view and makes no model request. The guide describes future strategy rules without running them.

Stage 1 implements registration and login, case-sensitive email identity, hashed passwords, per-tab server sessions with 30-minute idle expiry and same-account logout. A new navigation does not restore a copied `sessionStorage` credential; an authenticated reload must reacquire tab ownership and pass server validation.

The browser exposes no standard, non-copyable tab identifier to web applications. Chrome's Duplicate tab behaviour is therefore an explicit manual acceptance check. User-reported checks on an earlier version confirmed that native Duplicate showed Login while the original stayed logged in. The source-closed-before-first-check timing case remains unverified. If Chrome treats a duplicate like a reload, this web-only design cannot reliably distinguish it from refresh restoration; see `docs/decisions/session_design.md`.

## Tests and evidence

See `docs/report_notes.md` and `docs/stage_2_handover.md` for evidence and the manual checklist. Start the app at `http://localhost:5000` with the command above. Private local market records are ignored by Git; no user credentials are included in the repository.
