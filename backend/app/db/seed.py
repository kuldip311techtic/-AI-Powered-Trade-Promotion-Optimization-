from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import default_config
from app.db import tenant as T
from app.db.models import AppUser, Tenant


def seed_demo(session: Session) -> None:
    """One tenant, one hard-coded demo user. No login."""
    cfg = default_config()["app"]
    if T.get_by_id(session, Tenant, T.DEMO_TENANT_ID) is None:
        session.add(Tenant(id=T.DEMO_TENANT_ID, tenant_id=T.DEMO_TENANT_ID, name=cfg["tenant_name"]))
    if T.get_by_id(session, AppUser, T.DEMO_USER_ID) is None:
        session.add(
            AppUser(
                id=T.DEMO_USER_ID,
                tenant_id=T.DEMO_TENANT_ID,
                email=cfg["demo_user_email"],
                name="Demo Revenue Manager",
            )
        )
    session.flush()
