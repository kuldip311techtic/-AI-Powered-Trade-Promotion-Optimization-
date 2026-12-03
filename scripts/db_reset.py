"""Drop and recreate all tables from the models (`make db-reset`). Local only."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.config import settings  # noqa: E402
from app.db import models  # noqa: E402, F401  (register tables)
from app.db.base import Base  # noqa: E402
from app.db.session import get_engine, init_db  # noqa: E402

LOCAL_HOSTS = {None, "", "localhost", "127.0.0.1"}  # None: SQLite file


def main() -> int:
    engine = get_engine()
    host = engine.url.host
    if settings.app_env != "local" or host not in LOCAL_HOSTS:
        print(
            f"Refusing: db-reset is local-only (APP_ENV={settings.app_env}, host={host})."
        )
        return 1

    shown = engine.url.render_as_string(hide_password=True)
    if os.environ.get("FORCE") != "1":
        answer = input(f"Drop and recreate ALL tables in {shown}? [y/N] ")
        if answer.strip().lower() != "y":
            print("Cancelled.")
            return 1

    Base.metadata.drop_all(bind=engine)
    init_db()  # create_all + seed the one demo tenant and user
    print("Tables dropped and recreated from models; demo tenant seeded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
