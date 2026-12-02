# Local database

Postgres is a prerequisite that is already installed on dev machines. There are no install steps here.

1. Put your existing Postgres user and password in `DATABASE_URL` in `.env`.
2. Use one database per POC, named after the POC (for example `invoice_audit_poc`):
   `DATABASE_URL=postgresql+psycopg://myuser:mypassword@localhost:5432/invoice_audit_poc`
3. Run `make db-create`, then `make db-check`, then `make dev`.

Without `DATABASE_URL`, the app falls back to SQLite and logs a warning. Tables are created from
`backend/app/db/models.py` on startup. After changing models, run `make db-reset` (local only; it also re-seeds
the one demo tenant and user).

## Troubleshooting
- **password authentication failed**: the user or password in `DATABASE_URL` is wrong. Check `.env`.
- **permission denied to create database**: ask an admin to run `ALTER ROLE <user> CREATEDB;` once, or
  `sudo -u postgres createdb -O <user> <dbname>`.
- **connection refused**: Postgres is not running, or the host/port in `DATABASE_URL` is wrong.
