"""Two kinds of configuration.

1. `settings` (environment / .env): secrets and deployment values - DATABASE_URL, ANTHROPIC_API_KEY,
   LLM_MODEL, APP_ENV.
2. `load_config()` (config/default.yaml deep-merged with tenant_config overrides): thresholds, rules,
   prompts, defaults.
"""

from __future__ import annotations

import copy
import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.db import tenant as tenant_db
from app.db.models import TenantConfig

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "default.yaml"
ENV_FILE = PROJECT_ROOT / ".env"  # repo-root .env, whatever the working directory is
SQLITE_FALLBACK_URL = "sqlite:///./poc.db"


class Settings(BaseSettings):
    # Precedence: real environment variables > .env > defaults.
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    app_name: str = "TPO POC"
    app_env: Literal["local", "staging", "production"] = "local"
    database_url: str = ""
    # Comma-separated or JSON list in .env, e.g. CORS_ORIGINS=http://host:9697
    # Stored as str so dotenv does not require JSON; use cors_origin_list for FastAPI.
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:9697,http://127.0.0.1:9697"
    )
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    llm_provider: str = ""  # anthropic | openai; empty = llm.provider from config/default.yaml
    llm_model: str = ""  # empty = the provider's model from config/default.yaml
    # Hosted demo: when TPO_BASIC_AUTH_PASSWORD is set, every request except OPTIONS and /api/health
    # needs HTTP Basic auth with this password (user TPO_BASIC_AUTH_USER, default "demo").
    # Empty = no login (local dev).
    tpo_basic_auth_user: str = "demo"
    tpo_basic_auth_password: str = ""
    # Optional: serve the built frontend (frontend/dist, built with an empty VITE_API_URL) from this app,
    # so the page and the API share one origin and the browser's login prompt covers both.
    tpo_frontend_dir: str = ""
    # Scorecard mode, TPM layout: the account to analyse when the TPM sheet lists several. Set it in .env
    # (git-ignored) or the environment; it never goes in a committed file.
    tpo_client_account: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        text = self.cors_origins.strip()
        if not text:
            return []
        if text.startswith("["):
            parsed = json.loads(text)
            if not isinstance(parsed, list):
                raise ValueError("CORS_ORIGINS JSON value must be a list of strings")
            return [str(item).strip() for item in parsed if str(item).strip()]
        return [part.strip() for part in text.split(",") if part.strip()]

    @model_validator(mode="after")
    def _check_database_url(self) -> Settings:
        if self.app_env == "local":
            if not self.database_url:
                logger.warning(
                    "Running on SQLite. Set DATABASE_URL in .env to use your local Postgres, "
                    "then run make db-create."
                )
                self.database_url = SQLITE_FALLBACK_URL
        elif not self.database_url or self.database_url.startswith("sqlite"):
            raise ValueError(
                f"APP_ENV={self.app_env} requires DATABASE_URL to be set to a non-SQLite database."
            )
        return self


settings = Settings()


@lru_cache(maxsize=1)
def _load_default() -> dict:
    with open(DEFAULT_CONFIG_PATH) as fh:
        return yaml.safe_load(fh)


MODES = ("scorecard", "classic")


def _check_mode(cfg: dict) -> dict:
    """TPO_MODE (environment) overrides `mode` in the YAML; the result must be a known mode."""
    override = os.environ.get("TPO_MODE")
    if override:
        cfg["mode"] = override.strip().lower()
    if cfg.get("mode") not in MODES:
        raise ValueError(f"unknown mode '{cfg.get('mode')}' (use one of {', '.join(MODES)})")
    return cfg


def default_config() -> dict:
    return _check_mode(copy.deepcopy(_load_default()))


def set_path(cfg: dict, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    node = cfg
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    node[parts[-1]] = value


def get_path(cfg: dict, dotted: str, default: Any = None) -> Any:
    node: Any = cfg
    for p in dotted.split("."):
        if not isinstance(node, dict) or p not in node:
            return default
        node = node[p]
    return node


def load_config(session=None, tenant_id: str | None = None) -> dict:
    """Return the effective config for a tenant. Without a session, returns the defaults."""
    cfg = default_config()
    if session is not None:
        tid = tenant_id or tenant_db.current_tenant_id()
        rows = sorted(tenant_db.fetch_all(session, TenantConfig, tid), key=lambda r: (r.created_at, r.id))
        for row in rows:
            set_path(cfg, row.key, row.value)
    return _check_mode(cfg)
