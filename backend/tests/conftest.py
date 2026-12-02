import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "backend", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.db.session import SessionLocal, init_db, reset_engine  # noqa: E402
from app.storage import LocalDiskStorage  # noqa: E402


@pytest.fixture()
def db(tmp_path):
    reset_engine("sqlite://")
    init_db()
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture()
def storage(tmp_path):
    return LocalDiskStorage(tmp_path / "storage")


def read_split(split):
    d = ROOT / "data" / split
    return [(f"{n}.csv", (d / f"{n}.csv").read_bytes()) for n in ("sales", "promotions", "products")]


@pytest.fixture(scope="session")
def dev_files():
    return read_split("dev")


@pytest.fixture(scope="session")
def test_files():
    return read_split("test")
