"""Create the POC's Postgres database from DATABASE_URL if missing (`make db-create`). Local only."""

import sys
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.config import settings  # noqa: E402


def main() -> int:
    if settings.app_env != "local":
        print(f"Refusing: APP_ENV={settings.app_env}. db-create is local-only.")
        return 1

    url = make_url(settings.database_url)
    if url.get_backend_name() != "postgresql":
        print(
            "DATABASE_URL is not a Postgres URL (running on SQLite). Set it in .env first."
        )
        return 1

    name = url.database
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}
            ).scalar()
            if exists:
                print(f'Database "{name}" already exists.')
                return 0
            quoted = admin.dialect.identifier_preparer.quote(name)
            conn.execute(text(f"CREATE DATABASE {quoted}"))
            print(f'Created database "{name}".')
            return 0
    except DBAPIError as exc:
        msg = str(exc)
        if "permission denied" in msg:
            print(
                f'Your Postgres user "{url.username}" cannot create databases. Ask an admin to run:\n'
                f"  ALTER ROLE {url.username} CREATEDB;   (once)\n"
                f"or create it for you:\n  sudo -u postgres createdb -O {url.username} {name}"
            )
        elif "password authentication failed" in msg:
            print(
                "Password authentication failed. Check the user/password in DATABASE_URL in .env."
            )
        elif "Connection refused" in msg or "could not connect" in msg:
            print(
                "Cannot reach Postgres. Is it running on the host and port in DATABASE_URL?"
            )
        else:
            print(f"Could not create the database: {msg.splitlines()[0]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
