import os
import sys
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "backend", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from app.config import settings  # noqa: E402
from app.db import models  # noqa: E402, F401  (register tables)
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, init_db, reset_engine  # noqa: E402
from app.storage import LocalDiskStorage  # noqa: E402

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")


def pytest_configure(config):
    # also in pyproject.toml, but `pytest tests ../eval` runs from a root that has no ini file
    config.addinivalue_line(
        "markers", "scorecard: runs in the shipped scorecard mode (others pin classic via TPO_MODE)"
    )


@pytest.fixture(autouse=True)
def classic_mode_unless_scorecard(monkeypatch, request):
    """The shipped default is `mode: scorecard`. The older tests pin the classic pipeline (TPO_MODE);
    scorecard tests opt in with @pytest.mark.scorecard."""
    if request.node.get_closest_marker("scorecard"):
        monkeypatch.delenv("TPO_MODE", raising=False)
    else:
        monkeypatch.setenv("TPO_MODE", "classic")


@pytest.fixture(autouse=True)
def hermetic_llm_settings(monkeypatch):
    """Tests never depend on the developer's .env: no provider override, no keys, no model override.

    A test that needs a key or a provider sets it itself with monkeypatch.
    """
    for var in ("LLM_PROVIDER", "LLM_MODEL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    for field in ("llm_provider", "llm_model", "openai_api_key", "anthropic_api_key"):
        monkeypatch.setattr(settings, field, "")


@pytest.fixture()
def db(tmp_path):
    """In-memory SQLite, or the database in TEST_DATABASE_URL (Postgres) with every table dropped first."""
    if TEST_DATABASE_URL:
        name = make_url(TEST_DATABASE_URL).database or ""
        assert "test" in name, f"refusing to wipe '{name}': the test database name must contain 'test'"
        engine = reset_engine(TEST_DATABASE_URL)
        Base.metadata.drop_all(engine)
    else:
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
