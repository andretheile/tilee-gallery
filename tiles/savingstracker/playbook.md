# SavingsTracker (project `savingstracker` 0.4.0)

The `savingstracker` project (PyPI `savingstracker 0.4.0`) syncs German bank accounts via FinTS/HBCI into the PostgreSQL schema `savingstracker`, classifies transactions, and computes household cash flow, category totals, KPIs, budgets, net worth snapshots, and recurring payments.

## Database views and tables (read-only)

All tables and views live in schema `savingstracker` (e.g. via `bin/board db query`). Do not print private columns (`iban`, `account_iban`, `description`, `counterparty`, `reference`) unnecessarily and never write them into shared tiles:

- `savingstracker.account_balances`: Active accounts with live balance and depot securities value (`id`, `name`, `currency`, `include_in_household`, `is_depot`, `balance`, `securities_value`, `total_value`, `transaction_count`, `last_transaction_date`; private: `iban`).
- `savingstracker.monthly_cashflow`: Monthly household cash flow (`month`, `total_income`, `total_expense`, `net_cashflow`, `savings_rate_pct`, `transaction_count`).
- `savingstracker.monthly_category_totals`: Monthly income/expense breakdown per category (`month`, `flow`, `category_name`, `category_icon`, `total_amount`, `share_pct`, `transaction_count`).
- `savingstracker.kpi_latest`: Latest evaluated KPI snapshots per active KPI definition (`kpi_id`, `name`, `description`, `formula`, `unit`, `period`, `period_start`, `period_end`, `value`, `computed_at`).
- `savingstracker.transactions_enriched`: Transactions with account, category, `counts_in_cashflow`, and `display_category_name` (private: `account_iban`, `description`, `counterparty`, `reference`).
- `savingstracker.budgets`: Monthly spending limits per expense category (`category_id`, `monthly_limit`).
- `savingstracker.account_value_snapshots`: Daily cash balance and depot securities value per account (`account_id`, `snapshot_date`, `cash_balance`, `securities_value`).

## Allowed read-only CLI commands (no network)

- `savingstracker db status --json` – Migration status.
- `savingstracker sync status --json` – Saved sync status from database and token directory.
- `savingstracker tx categories --json` – Available categories.
- `savingstracker account list --json` – Account list with household/depot flags.
- `savingstracker kpi list --json` – Active KPI definitions.
- `savingstracker kpi validate "<formula>" --json` – Validates a KPI formula without changing the database.
- `savingstracker budget list --json` – Monthly budgets with current-month spending and status.
- `savingstracker insights networth --json` – Month-end net worth history.
- `savingstracker insights subscriptions --json` – Detected recurring payments and price changes.

Writing or syncing commands (`db migrate`, `sync login`, `sync once`, `sync backfill`, `tx classify`, `tx import`, `account set`, `kpi add`, `kpi eval`, `budget set`, `budget remove`) must not be executed by the assistant.
