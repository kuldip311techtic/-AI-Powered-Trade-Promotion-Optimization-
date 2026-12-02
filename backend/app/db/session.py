from __future__ import annotations

import os
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import config as cfgmod
from app.db.base import Base

_engine: Engine | None = None
_factory: sessionmaker | None = None


def database_url() -> str:
    """DATABASE_URL from the environment, else from .env, else the SQLite fallback (APP_ENV=local only)."""
    return os.environ.get("DATABASE_URL") or cfgmod.settings.database_url


def make_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    if url.startswith("sqlite"):
        kw = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in url or url.endswith("sqlite://"):
            kw["poolclass"] = StaticPool
        return create_engine(url, **kw)
    return create_engine(url, pool_pre_ping=True)


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        _engine = make_engine()
        _factory = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def reset_engine(url: str | None = None) -> Engine:
    """Point the app at a different database (tests, eval)."""
    global _engine, _factory
    _engine = make_engine(url)
    _factory = sessionmaker(_engine, expire_on_commit=False)
    return _engine


def SessionLocal() -> Session:
    get_engine()
    return _factory()


@contextmanager
def session_scope():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def init_db() -> None:
    from app.db import models  # noqa: F401  (register tables)
    from app.db.seed import seed_demo

    Base.metadata.create_all(get_engine())
    with session_scope() as s:
        seed_demo(s)
