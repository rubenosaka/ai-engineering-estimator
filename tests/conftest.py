from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.sessions import reset_sessions


@pytest.fixture
def client() -> Iterator[TestClient]:
    reset_sessions()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    reset_sessions()
