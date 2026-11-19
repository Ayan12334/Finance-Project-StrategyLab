# Finance-Project-StrategyLab

StrategyLab is a local final-year Computer Science project about finance. Stage 2 adds a fixed private IITU historical dataset, an interactive closing-price chart and valid trading-date selection to the Stage 1 account/session foundation.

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

## Stage boundaries

The dashboard displays the fixed local IITU daily closing-price series and lets the user select two actual trading dates. Strategy forms, calculations, experiment history and results remain deferred. Test and Compare explain that strategy testing will be added in a later stage once IITU is selected. The AI-creation button opens a blank same-document view and makes no model request. The guide describes future strategy rules without running them.

Stage 1 implements registration and login, case-sensitive email identity, hashed passwords, per-tab server sessions with 30-minute idle expiry and same-account logout. A new navigation does not restore a copied `sessionStorage` credential; an authenticated reload must reacquire tab ownership and pass server validation.

The browser exposes no standard, non-copyable tab identifier to web applications. Chrome's Duplicate tab behaviour is therefore an explicit manual acceptance check. User-reported checks on an earlier version confirmed that native Duplicate showed Login while the original stayed logged in. The source-closed-before-first-check timing case remains unverified. If Chrome treats a duplicate like a reload, this web-only design cannot reliably distinguish it from refresh restoration; see `docs/decisions/session_design.md`.

## Tests and evidence

See `docs/report_notes.md` and `docs/stage_2_handover.md` for evidence and the manual checklist. Start the app at `http://localhost:5000` with the command above. Private local market records are ignored by Git; no user credentials are included in the repository.
