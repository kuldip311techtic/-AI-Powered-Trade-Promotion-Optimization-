from __future__ import annotations

import os
from contextlib import contextmanager

from sqlalchemy import create_engine, inspect, text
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


def add_missing_columns(engine: Engine) -> list[str]:
    """create_all never alters an existing table. Add model columns the database lacks (nullable ones only).

    Idempotent; returns what it added, as 'table.column'.
    """
    insp = inspect(engine)
    added = []
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have or not col.nullable:
                continue
            ddl = col.type.compile(dialect=engine.dialect)
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))
            added.append(f"{table.name}.{col.name}")
    return added


def widen_string_columns(engine: Engine) -> list[str]:
    """create_all never alters an existing column either. On PostgreSQL, widen VARCHAR columns the models now
    allow to be longer (never narrows). Idempotent; returns what it changed, as 'table.column'."""
    if engine.dialect.name != "postgresql":
        return []  # SQLite does not enforce VARCHAR lengths
    insp = inspect(engine)
    changed = []
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        have = {c["name"]: c["type"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            want = getattr(col.type, "length", None)
            cur = getattr(have.get(col.name), "length", None)
            if want and cur and want > cur:
                with engine.begin() as conn:
                    conn.execute(
                        text(f'ALTER TABLE "{table.name}" ALTER COLUMN "{col.name}" TYPE VARCHAR({want})')
                    )
                changed.append(f"{table.name}.{col.name}")
    return changed


def init_db() -> None:
    from app.db import models  # noqa: F401  (register tables)
    from app.db.seed import seed_demo

    Base.metadata.create_all(get_engine())
    add_missing_columns(get_engine())
    widen_string_columns(get_engine())
    with session_scope() as s:
        seed_demo(s)
