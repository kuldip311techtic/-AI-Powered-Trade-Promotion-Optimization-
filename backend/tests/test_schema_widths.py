"""Real exports have long SKU / product names (80+ characters). PostgreSQL enforces VARCHAR lengths,
SQLite does not, so the limits are checked on the model definitions."""

from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.session import get_engine, widen_string_columns

NAME_LIKE = ("sku", "victim_sku", "event_code", "tactic", "tactic_raw", "pack_size")


def test_sku_event_and_tactic_columns_hold_long_names():
    for table in Base.metadata.sorted_tables:
        for col in table.columns:
            if col.name in NAME_LIKE:
                assert col.type.length >= 200, f"{table.name}.{col.name} is VARCHAR({col.type.length})"


def test_widening_existing_columns_is_a_no_op_on_sqlite(db):
    assert widen_string_columns(get_engine()) == []
