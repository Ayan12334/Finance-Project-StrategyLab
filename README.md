# Finance-Project-StrategyLab

StrategyLab is a local final-year Computer Science project about finance. Stage 4 adds moving-average crossover simulations and independent two-strategy comparisons to the account/session foundation, fixed private IITU dataset and chart.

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

## Strategy experiments

Choose Buy and hold or Moving-average crossover, a name, a positive GBP starting balance, a buy allocation above 0% through 100%, and a valid IITU trading-date interval. Crossover also requires a sell allocation and positive whole-number short and long moving-average windows, with short lower than long. Windows count trading records and cannot exceed the records available through the selected end date. The default crossover windows are 10 and 30 records.

Buy and hold purchases once at the first selected opening. Crossover averages use closing prices from all available records before the selected start and the selected interval only; records after the end date cannot affect readiness or signals. A close signal executes at the next selected trading record's opening. Both strategies support fractional shares, partial allocations and retained terminal holdings valued at selected closes. Comparisons use the same period and common inputs but give each run its own full starting balance and independent portfolio. Fees are fixed at 0%; spread, slippage and transaction-cost sensitivity are not evaluated.

The seven measures use the full selected period, including cash-only waiting days. First-day return is measured against starting cash, return is not annualised, maximum drawdown includes starting cash as an initial peak, and daily volatility is population standard deviation (ddof=0). Saved results are read from SQLite without recomputation and remain available without the market files.

SQLite schema version 3 stores ordered Strategy A/Strategy B runs and preserves older single-strategy results without recalculating them. Version 1 and 2 databases receive a private backup under `instance/` before transactional migration. If calculations succeed but saving fails, all run outputs are retained together in process memory for up to 15 minutes, with a limit of 16 requests; server restarts or cache eviction can end retention earlier. Expired output is not recalculated silently.

## Stage boundaries

The dashboard displays the fixed local IITU daily closing-price series and lets users select actual trading dates. Experiments can be run, saved, reopened, renamed, deleted and filtered through account-owned history. AI explanations, custom strategies, other datasets, and live data remain deferred. The AI-creation button opens a blank same-document view and makes no model request.

Stage 1 implements registration and login, case-sensitive email identity, hashed passwords, per-tab server sessions with 30-minute idle expiry and same-account logout. A new navigation does not restore a copied `sessionStorage` credential; an authenticated reload must reacquire tab ownership and pass server validation.

The browser exposes no standard, non-copyable tab identifier to web applications. Chrome's Duplicate tab behaviour is therefore an explicit manual acceptance check. User-reported checks on an earlier version confirmed that native Duplicate showed Login while the original stayed logged in. The source-closed-before-first-check timing case remains unverified. If Chrome treats a duplicate like a reload, this web-only design cannot reliably distinguish it from refresh restoration; see `docs/decisions/session_design.md`.

## Tests and evidence

See `docs/report_notes.md` and `docs/stage_2_handover.md` for evidence and the manual checklist. Start the app at `http://localhost:5000` with the command above. Private local market records are ignored by Git; no user credentials are included in the repository.
