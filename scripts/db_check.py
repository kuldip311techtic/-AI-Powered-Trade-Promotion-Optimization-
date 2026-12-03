"""Check the database connection (`make db-check`)."""

import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.config import settings  # noqa: E402
from app.db.session import get_engine  # noqa: E402


def main() -> int:
    engine = get_engine()
    shown = engine.url.render_as_string(hide_password=True)
    print(f"APP_ENV={settings.app_env}\nDATABASE_URL={shown}")
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except DBAPIError as exc:
        msg = str(exc)
        if "YOUR_PG_USER" in shown:
            print(
                "DATABASE_URL still has the placeholder user. Edit .env with your Postgres user/password."
            )
        elif "password authentication failed" in msg:
            print(
                "FAILED: password authentication failed. Check the user/password in DATABASE_URL in .env."
            )
        elif "does not exist" in msg:
            print("FAILED: the database does not exist. Run: make db-create")
        elif "Connection refused" in msg or "could not connect" in msg:
            print(
                "FAILED: connection refused. Is Postgres running on the host and port in DATABASE_URL?"
            )
        else:
            print(f"FAILED: {msg.splitlines()[0]}")
        return 1
    print("OK: connected.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
