import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("INTERNAL_TICK_SECRET", "test-tick-secret")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    get_settings.cache_clear()
    from app.main import create_app

    return TestClient(create_app())
