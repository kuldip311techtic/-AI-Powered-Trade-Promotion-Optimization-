# Recipe: MongoDB instead of PostgreSQL

Use only if `poc/poc_brief.md` records why (client stack names MongoDB, or the POC becomes a pilot on it).
Postgres JSONB already handles semi-structured data, so that alone is not a reason to switch.

This is more than a connection string: there is no SQLAlchemy and no automatic table creation, models become
Pydantic documents, and tests need a fake. Keep the same folder layout, eval harness and make targets.
No Docker: use a MongoDB already installed locally, or a MongoDB Atlas URL.

## 1. .env.example
Remove `DATABASE_URL`. Add:
```
MONGODB_URL=mongodb://localhost:27017
MONGODB_DB=your_poc_db
```
(or an Atlas `mongodb+srv://...` URL). Update `backend/app/config.py` to match (`mongodb_url`, `mongodb_db`),
and keep the `APP_ENV` rules: staging and production require `MONGODB_URL`.

## 2. Backend
- `requirements.txt`: remove `sqlalchemy` and `psycopg[binary]`; add `motor`, `beanie`; dev: `mongomock-motor`.
- `app/db.py`: create an `AsyncIOMotorClient(settings.mongodb_url)` and expose `init_db()` that calls
  `init_beanie(database=client[settings.mongodb_db], document_models=[...])`.
- `app/main.py`: call `await init_db()` in the lifespan instead of `Base.metadata.create_all`.
- `app/models.py`: models are `beanie.Document` subclasses (Pydantic fields, `class Settings: name = "..."`).
- Endpoints become `async def` and use Beanie queries instead of a `get_db` session.

## 3. Tests
Unit tests use `mongomock-motor` (`AsyncMongoMockClient`), passed to `init_beanie` in a fixture. Integration
tests against a real local MongoDB are opt-in.

## 4. Makefile and scripts
- `db-create`: not needed. MongoDB creates the database on first write. Remove the target.
- `db-check`: ping the server with motor (`client.admin.command("ping")`), exit non-zero on failure, print the
  URL with the password masked.
- `db-reset`: drop the `MONGODB_DB` database. **Refuse unless `APP_ENV=local` and the URL host is `localhost`
  or `127.0.0.1`.** Ask for y/N confirmation unless `FORCE=1`.

## 5. CLAUDE.md lines to update
- Stack: replace "SQLAlchemy 2, PostgreSQL (SQLite fallback for tests)" with "Motor + Beanie, MongoDB
  (mongomock-motor for tests)", and update the Database line.
- Commands: drop `make db-create`; `db-reset` now drops the MongoDB database.
- Add the recorded reason from `poc/poc_brief.md`.

## 6. Check
`make setup`, `make test`, `make lint`, `make eval` and `/api/health` all still pass or work.
