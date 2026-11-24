PRAGMA foreign_keys = OFF;
BEGIN IMMEDIATE;

ALTER TABLE experiment_transactions RENAME TO experiment_transactions_v2;
ALTER TABLE experiment_values RENAME TO experiment_values_v2;
ALTER TABLE experiment_metrics RENAME TO experiment_metrics_v2;
ALTER TABLE run_requests RENAME TO run_requests_v2;
ALTER TABLE experiments RENAME TO experiments_v2;
DROP INDEX experiments_by_user_completed;
DROP INDEX run_requests_by_user_status;

CREATE TABLE experiments (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_id TEXT NOT NULL,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    experiment_type TEXT NOT NULL CHECK (experiment_type IN ('single', 'comparison')),
    strategy TEXT NOT NULL,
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

CREATE TABLE experiment_runs (
    experiment_id INTEGER NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('A', 'B')),
    strategy TEXT NOT NULL CHECK (strategy IN ('buy_and_hold', 'moving_average_crossover')),
    starting_balance REAL NOT NULL CHECK (starting_balance > 0),
    buy_percentage REAL NOT NULL CHECK (buy_percentage > 0 AND buy_percentage <= 100),
    sell_percentage REAL,
    short_window INTEGER,
    long_window INTEGER,
    fee_percentage REAL NOT NULL CHECK (fee_percentage = 0),
    calculation_version TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    remaining_cash REAL NOT NULL,
    quantity REAL NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY (experiment_id, role),
    CHECK (sell_percentage IS NULL OR (sell_percentage > 0 AND sell_percentage <= 100)),
    CHECK ((strategy = 'buy_and_hold' AND sell_percentage IS NULL AND short_window IS NULL AND long_window IS NULL)
        OR (strategy = 'moving_average_crossover' AND sell_percentage IS NOT NULL AND short_window > 0 AND long_window > short_window)),
    CHECK (role = 'A' OR role = 'B')
);

CREATE TABLE experiment_transactions (
    id INTEGER PRIMARY KEY,
    experiment_id INTEGER NOT NULL,
    strategy_role TEXT NOT NULL DEFAULT 'A' CHECK (strategy_role IN ('A', 'B')),
    sequence INTEGER NOT NULL,
    execution_date TEXT NOT NULL,
    decision_date TEXT,
    action TEXT NOT NULL CHECK (action IN ('buy', 'sell')),
    quantity REAL NOT NULL CHECK (quantity > 0),
    execution_price REAL NOT NULL CHECK (execution_price > 0),
    transaction_value REAL NOT NULL CHECK (transaction_value > 0),
    fee REAL NOT NULL CHECK (fee = 0),
    FOREIGN KEY (experiment_id, strategy_role) REFERENCES experiment_runs(experiment_id, role) ON DELETE CASCADE,
    UNIQUE (experiment_id, strategy_role, sequence)
);

CREATE TABLE experiment_values (
    experiment_id INTEGER NOT NULL,
    strategy_role TEXT NOT NULL DEFAULT 'A' CHECK (strategy_role IN ('A', 'B')),
    trading_date TEXT NOT NULL,
    cash REAL NOT NULL,
    quantity REAL NOT NULL,
    holdings_value REAL NOT NULL,
    investment_value REAL NOT NULL,
    PRIMARY KEY (experiment_id, strategy_role, trading_date),
    FOREIGN KEY (experiment_id, strategy_role) REFERENCES experiment_runs(experiment_id, role) ON DELETE CASCADE
);

CREATE TABLE experiment_metrics (
    experiment_id INTEGER NOT NULL,
    strategy_role TEXT NOT NULL DEFAULT 'A' CHECK (strategy_role IN ('A', 'B')),
    metric_key TEXT NOT NULL,
    metric_value REAL,
    undefined_reason TEXT,
    PRIMARY KEY (experiment_id, strategy_role, metric_key),
    FOREIGN KEY (experiment_id, strategy_role) REFERENCES experiment_runs(experiment_id, role) ON DELETE CASCADE,
    CHECK (metric_value IS NULL OR undefined_reason IS NULL)
);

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

CREATE INDEX run_requests_by_user_status ON run_requests(user_id, status, updated_at);

INSERT INTO experiments (
    id, user_id, request_id, name, name_key, experiment_type, strategy, dataset_id, dataset_version,
    snapshot_id, start_date, end_date, starting_balance, buy_percentage, fee_percentage,
    calculation_version, engine_version, completed_at
)
SELECT id, user_id, request_id, name, name_key, 'single', strategy, dataset_id, dataset_version,
    snapshot_id, start_date, end_date, starting_balance, buy_percentage, fee_percentage,
    calculation_version, engine_version, completed_at
FROM experiments_v2;

INSERT INTO experiment_runs (
    experiment_id, role, strategy, starting_balance, buy_percentage, sell_percentage, short_window,
    long_window, fee_percentage, calculation_version, engine_version, remaining_cash, quantity
)
SELECT e.id, 'A', e.strategy, e.starting_balance, e.buy_percentage, NULL, NULL, NULL,
       e.fee_percentage, e.calculation_version, e.engine_version,
       COALESCE((SELECT v.cash FROM experiment_values_v2 v WHERE v.experiment_id=e.id ORDER BY v.trading_date DESC LIMIT 1), e.starting_balance),
       COALESCE((SELECT v.quantity FROM experiment_values_v2 v WHERE v.experiment_id=e.id ORDER BY v.trading_date DESC LIMIT 1), 0)
FROM experiments_v2 e;

INSERT INTO experiment_transactions (id, experiment_id, strategy_role, sequence, execution_date, action, quantity, execution_price, transaction_value, fee)
SELECT id, experiment_id, 'A', sequence, execution_date, action, quantity, execution_price, transaction_value, fee
FROM experiment_transactions_v2;
INSERT INTO experiment_values (experiment_id, strategy_role, trading_date, cash, quantity, holdings_value, investment_value)
SELECT experiment_id, 'A', trading_date, cash, quantity, holdings_value, investment_value
FROM experiment_values_v2;
INSERT INTO experiment_metrics (experiment_id, strategy_role, metric_key, metric_value, undefined_reason)
SELECT experiment_id, 'A', metric_key, metric_value, undefined_reason
FROM experiment_metrics_v2;
INSERT INTO run_requests (id, user_id, request_id, request_hash, calculation_hash, status, experiment_id, created_at, updated_at)
SELECT id, user_id, request_id, request_hash, calculation_hash, status, experiment_id, created_at, updated_at
FROM run_requests_v2;

DROP TABLE experiment_transactions_v2;
DROP TABLE experiment_values_v2;
DROP TABLE experiment_metrics_v2;
DROP TABLE run_requests_v2;
DROP TABLE experiments_v2;
PRAGMA user_version = 3;
COMMIT;
PRAGMA foreign_keys = ON;
