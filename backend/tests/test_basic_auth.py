"""Hosted-demo login: HTTP Basic auth, switched on by the TPO_BASIC_AUTH_PASSWORD environment variable."""

import base64

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


@pytest.fixture()
def client(db):
    with TestClient(app) as c:
        yield c


def test_open_when_no_password_is_set(client):
    assert settings.tpo_basic_auth_password == ""
    assert client.get("/api/runs").status_code == 200


def test_password_protects_the_api_but_not_health_or_preflight(client, monkeypatch):
    monkeypatch.setattr(settings, "tpo_basic_auth_password", "s3cret-demo")
    r = client.get("/api/runs")
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
    assert client.get("/api/health").status_code == 200  # liveness probe
    pre = client.options(
        "/api/runs",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert pre.status_code == 200  # a browser sends no login with the preflight


@pytest.mark.parametrize(
    "creds", [("demo", "wrong"), ("other", "s3cret-demo"), ("demo", ""), ("", "s3cret-demo")]
)
def test_wrong_credentials_are_refused(client, monkeypatch, creds):
    monkeypatch.setattr(settings, "tpo_basic_auth_password", "s3cret-demo")
    assert client.get("/api/runs", headers=basic(*creds)).status_code == 401


def test_right_credentials_and_malformed_headers(client, monkeypatch):
    monkeypatch.setattr(settings, "tpo_basic_auth_password", "s3cret-demo")
    assert client.get("/api/runs", headers=basic("demo", "s3cret-demo")).status_code == 200
    for bad in (
        "Basic !!!not-base64!!!",
        "Bearer abc",
        "Basic",
        "Basic " + base64.b64encode(b"\xff\xfe").decode(),
    ):
        assert client.get("/api/runs", headers={"Authorization": bad}).status_code == 401, bad


def test_the_user_name_is_configurable_and_a_password_may_contain_a_colon(client, monkeypatch):
    monkeypatch.setattr(settings, "tpo_basic_auth_password", "a:b:c")
    monkeypatch.setattr(settings, "tpo_basic_auth_user", "prospect")
    assert client.get("/api/runs", headers=basic("prospect", "a:b:c")).status_code == 200
    assert client.get("/api/runs", headers=basic("demo", "a:b:c")).status_code == 401
