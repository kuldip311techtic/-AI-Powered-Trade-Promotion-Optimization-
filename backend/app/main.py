from __future__ import annotations

import base64
import binascii
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.routes import APP_VERSION, router
from app.config import settings
from app.db.session import init_db
from app.services.ingestion import IngestError

log = logging.getLogger("tpo")
OPEN_PATHS = {"/api/health"}  # liveness probes need no login and reveal nothing about the data


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.tpo_basic_auth_password:
        log.info("HTTP Basic auth is on (user %s)", settings.tpo_basic_auth_user)
    elif settings.app_env == "production":
        log.warning("APP_ENV=production but TPO_BASIC_AUTH_PASSWORD is empty: the API is open")
    init_db()
    yield


app = FastAPI(title=settings.app_name, version=APP_VERSION, lifespan=lifespan)


def _authorised(header: str | None) -> bool:
    """True when the Authorization header is Basic with the configured user and password."""
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        user, _, password = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8").partition(":")
    except (binascii.Error, UnicodeDecodeError):
        return False
    ok_user = secrets.compare_digest(user.encode(), settings.tpo_basic_auth_user.encode())
    ok_pass = secrets.compare_digest(password.encode(), settings.tpo_basic_auth_password.encode())
    return ok_user and ok_pass


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """Read at request time so the password can be changed (or removed) without code changes."""
    if (
        not settings.tpo_basic_auth_password
        or request.method == "OPTIONS"
        or request.url.path in OPEN_PATHS
        or _authorised(request.headers.get("authorization"))
    ):
        return await call_next(request)
    return Response(
        "Login required",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="TPO demo", charset="UTF-8"'},
    )


# added last = outermost, so even the 401 carries the CORS headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


@app.exception_handler(IngestError)
async def ingest_error_handler(_: Request, exc: IngestError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


if settings.tpo_frontend_dir and Path(settings.tpo_frontend_dir).is_dir():
    app.mount("/", StaticFiles(directory=settings.tpo_frontend_dir, html=True), name="frontend")
