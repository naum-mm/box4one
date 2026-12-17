# Telegram migration 001

Run `python -m app.telegram_migrate` inside the **new backend image** as an
explicit one-off operation before enabling Telegram. No migration runs at startup.
The migration creates seven additive tables with SQLAlchemy
`Table.create(checkfirst=True)`: `telegram_users`, `telegram_requests`,
`telegram_runtime`, `telegram_activations`, `telegram_deliveries`,
`web_clients` and `web_requests` (models: `TelegramUser`, `TelegramRequest`,
`TelegramRuntime`, `TelegramActivation`, `TelegramDelivery`, `WebClient`,
`WebRequest`), then reconciles enabled users with `TELEGRAM_ALLOWED_USERS`.
Telegram IDs and message IDs are BIGINT; foreign keys reference existing
jobs/files without changing them. A unique (user, message) constraint and a
unique job relation enforce idempotency. Run twice to verify repeatability.

Back up MariaDB first. Roll back by disabling the profile and internal token;
retain additive tables and existing job records. Do not drop jobs/files or restore
a stale database over newer jobs. Serialize migration invocations.
