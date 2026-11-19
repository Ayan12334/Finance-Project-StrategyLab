CREATE TABLE run_requests (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    calculation_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'calculation_failed', 'save_failed', 'completed', 'interrupted')),
    experiment_id INTEGER REFERENCES experiments(id) ON DELETE SET NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (user_id, request_id)
);

CREATE TABLE experiments (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_id TEXT NOT NULL,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    strategy TEXT NOT NULL CHECK (strategy = 'buy_and_hold'),
    dataset_id TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    starting_balance REAL NOT NULL CHECK (starting_balance > 0),
    buy_percentage REAL NOT NULL CHECK (buy_percentage > 0 AND buy_percentage <= 100),
    fee_percentage REAL NOT NULL CHECK (fee_percentage = 0),
    calculation_version TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    completed_at REAL NOT NULL,
    UNIQUE (user_id, name_key),
    UNIQUE (user_id, request_id)
);

CREATE INDEX experiments_by_user_completed ON experiments(user_id, completed_at DESC);

CREATE TABLE experiment_transactions (
    id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    execution_date TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('buy', 'sell')),
    quantity REAL NOT NULL,
    execution_price REAL NOT NULL,
    transaction_value REAL NOT NULL,
    fee REAL NOT NULL,
    UNIQUE (experiment_id, sequence)
);

CREATE TABLE experiment_values (
    experiment_id INTEGER NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    trading_date TEXT NOT NULL,
    cash REAL NOT NULL,
    quantity REAL NOT NULL,
    holdings_value REAL NOT NULL,
    investment_value REAL NOT NULL,
    PRIMARY KEY (experiment_id, trading_date)
);

CREATE TABLE experiment_metrics (
    experiment_id INTEGER NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    metric_key TEXT NOT NULL,
    metric_value REAL,
    undefined_reason TEXT,
    PRIMARY KEY (experiment_id, metric_key),
    CHECK (metric_value IS NULL OR undefined_reason IS NULL)
);

-- SQLite permits a forward reference to experiments in run_requests.
CREATE INDEX run_requests_by_user_status ON run_requests(user_id, status, updated_at);
