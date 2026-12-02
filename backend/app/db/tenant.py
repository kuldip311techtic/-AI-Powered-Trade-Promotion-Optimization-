"""The ONE place queries are built. Every read/delete goes through here so tenant_id is always filtered.

backend/tests/test_architecture.py (test_every_query_goes_through_the_tenant_helper) fails if
select()/query()/delete() appear anywhere else in backend/app.
"""

from __future__ import annotations

from sqlalchemy import Select, delete, select
from sqlalchemy.orm import Session

DEMO_TENANT_ID = "00000000-0000-0000-0000-000000000001"
DEMO_USER_ID = "00000000-0000-0000-0000-000000000002"


def current_tenant_id() -> str:
    """POC: one hard-coded tenant, no login."""
    return DEMO_TENANT_ID


def scoped_select(session: Session, model, tenant_id: str | None = None, *where) -> Select:
    tid = tenant_id or current_tenant_id()
    stmt = select(model).where(model.tenant_id == tid)
    for w in where:
        stmt = stmt.where(w)
    return stmt


def fetch_all(session: Session, model, tenant_id: str | None = None, *where) -> list:
    return list(session.scalars(scoped_select(session, model, tenant_id, *where)).all())


def fetch_one(session: Session, model, tenant_id: str | None = None, *where):
    return session.scalars(scoped_select(session, model, tenant_id, *where)).first()


def get_by_id(session: Session, model, row_id: str, tenant_id: str | None = None):
    return fetch_one(session, model, tenant_id, model.id == row_id)


def scoped_delete(session: Session, model, tenant_id: str | None = None, *where) -> int:
    tid = tenant_id or current_tenant_id()
    stmt = delete(model).where(model.tenant_id == tid)
    for w in where:
        stmt = stmt.where(w)
    return session.execute(stmt).rowcount


def new_row(model, tenant_id: str | None = None, **kw):
    return model(tenant_id=tenant_id or current_tenant_id(), **kw)
