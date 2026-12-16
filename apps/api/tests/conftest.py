import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("INTERNAL_TICK_SECRET", "test-tick-secret")
os.environ.setdefault("AUDIT_HASH_KEY", "test-audit-key")

import glob  # noqa: E402
import subprocess  # noqa: E402
import uuid  # noqa: E402
from collections.abc import Iterator  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from tests.fake_auth import JWT_SECRET, FakeAuth  # noqa: E402

# Postgres for tests: PGHOST/PGPORT/PGUSER/PGPASSWORD as for psql.
MIGRATIONS = sorted(glob.glob(str(Path(__file__).parents[3] / "supabase/migrations/*.sql")))
TEMPLATE = "imperium_api_template"


def _psql(*args: str, db: str = "postgres") -> None:
    subprocess.run(
        ["psql", "-v", "ON_ERROR_STOP=1", "-q", "-d", db, *args], check=True, capture_output=True
    )


def _dsn(db: str) -> str:
    host = os.environ.get("PGHOST", "localhost")
    port = os.environ.get("PGPORT", "5432")
    user = os.environ.get("PGUSER", "postgres")
    pw = os.environ.get("PGPASSWORD", "")
    if host.startswith("/"):
        return f"postgresql://{user}@/{db}?host={host}&port={port}"
    auth = f"{user}:{pw}" if pw else user
    return f"postgresql://{auth}@{host}:{port}/{db}"


@pytest.fixture(scope="session")
def template_db() -> str:
    _psql("-c", f"drop database if exists {TEMPLATE}", "-c", f"create database {TEMPLATE}")
    for f in MIGRATIONS:
        _psql("-f", f, db=TEMPLATE)
    return TEMPLATE


@pytest.fixture
def database(template_db: str) -> Iterator[str]:
    name = f"imperium_t_{uuid.uuid4().hex[:10]}"
    _psql("-c", f"create database {name} template {template_db}")
    yield _dsn(name)
    _psql("-c", f"drop database if exists {name} with (force)")


@pytest.fixture
def fake_auth() -> FakeAuth:
    return FakeAuth()


@pytest.fixture
def client() -> Iterator[TestClient]:
    """App without a database, for endpoints that need none."""
    get_settings.cache_clear()
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def api(
    database: str, fake_auth: FakeAuth, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """App wired to a fresh migrated database and the fake auth provider."""
    monkeypatch.setenv("DATABASE_URL", database)
    get_settings.cache_clear()
    from app.core.tokens import SharedSecretVerifier
    from app.main import create_app

    app = create_app(auth_provider=fake_auth, token_verifier=SharedSecretVerifier(JWT_SECRET))
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
