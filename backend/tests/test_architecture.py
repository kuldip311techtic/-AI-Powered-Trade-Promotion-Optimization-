import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "backend" / "app"


def py_files(base):
    return [p for p in base.rglob("*.py")]


def test_every_query_goes_through_the_tenant_helper():
    pat = re.compile(
        r"(?<!def )(?<![.\w])(select|delete|update|insert)\(|\.query\(|session\.execute\(\s*(select|delete)"
    )
    offenders = []
    for p in py_files(APP):
        if p.name == "tenant.py" and p.parent.name == "db":
            continue
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if pat.search(line) and "text(" not in line:
                offenders.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()}")
    assert not offenders, "\n".join(offenders)


def test_engine_is_pure():
    bad = re.compile(
        r"^\s*(from|import)\s+(fastapi|starlette|sqlalchemy|psycopg2?|app\.db|app\.api|app\.services)\b", re.M
    )
    for p in py_files(APP / "engine"):
        assert not bad.search(p.read_text()), p


def test_app_never_reads_truth():
    for p in py_files(APP):
        assert "truth" not in p.read_text().lower(), p


def test_only_llm_module_imports_the_sdk():
    for p in py_files(APP):
        if p.name == "llm.py":
            continue
        assert not re.search(r"^\s*(from|import)\s+(anthropic|openai)\b", p.read_text(), re.M), p


def test_no_secrets_committed():
    shipped = [p for d in ("backend/app", "scripts", "eval") for p in py_files(ROOT / d)]
    assert "sk-ant" + "-" not in "".join(p.read_text() for p in shipped)
    assert ".env" in (ROOT / ".gitignore").read_text().splitlines()
    assert (
        "password" not in (ROOT / "config" / "default.yaml").read_text().lower()
    )  # no credentials in config
