"""Ambiente de testes: SQLite em arquivo temporário, armazenamento local temporário, sem Redis."""
from __future__ import annotations

import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="m2m-test-")
os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_TMP}/test.db",
    "STORAGE_DIR": f"{_TMP}/storage",
    "SECRET_KEY": "teste-" + "x" * 40,
    "REDIS_URL": "",
    "ANTHROPIC_API_KEY": "",
    "API_PUBLIC_URL": "http://127.0.0.1:8000",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as dbmod  # noqa: E402
from app.db import Base  # noqa: E402

STRONG = "SenhaForte123"


@pytest.fixture(autouse=True)
def fresh_db():
    from app.security import rate_limiter
    from app.services import anomaly, vision
    from app.storage import reset_storage

    eng = dbmod.engine()
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    rate_limiter.reset()
    anomaly.reset()
    vision.reset()
    reset_storage()
    yield


@pytest.fixture()
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def admin(client):
    r = client.post("/api/auth/setup", json={"organization": "Fazenda Teste", "name": "Admin",
                                             "email": "admin@teste.com", "password": STRONG})
    assert r.status_code == 200, r.text
    data = r.json()
    client.headers.update(auth_headers(data["access_token"]))
    return data


@pytest.fixture()
def db():
    s = dbmod.SessionLocal()
    yield s
    s.close()
