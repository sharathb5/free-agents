from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers import repo_to_agent


@pytest.fixture
def repo_client(monkeypatch, tmp_path):
    for name in ("AUTH_TOKEN", "CLERK_JWKS_URL", "CLERK_JWT_KEY", "OPENAI_API_KEY", "OPENAI_ADMIN_KEY"):
        monkeypatch.delenv(name, raising=False)
    db_path = str(tmp_path / "runs.sqlite3")
    monkeypatch.setenv("DB_PATH", db_path)
    monkeypatch.setenv("SESSION_DB_PATH", db_path)
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("backend_fields", [{}, {"execution_backend": "openai"}])
def test_missing_openai_credentials_do_not_enqueue(repo_client, monkeypatch, backend_fields):
    create_run = Mock()
    monkeypatch.setattr(repo_to_agent.run_store, "create_run", create_run)
    monkeypatch.setenv("OPENAI_API_KEY", " ")

    response = repo_client.post("/repo-to-agent/", json={"owner": "pallets", "repo": "flask", **backend_fields})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_NOT_CONFIGURED"
    assert "OPENAI_API_KEY" in response.json()["error"]["message"]
    create_run.assert_not_called()


@pytest.mark.parametrize(
    ("backend", "credential"),
    [("internal", None), ("openai", "OPENAI_API_KEY"), ("openai", "OPENAI_ADMIN_KEY")],
)
def test_available_backend_is_queued(repo_client, monkeypatch, backend, credential):
    if credential:
        monkeypatch.setenv(credential, "test-credential")
    create_run = Mock(return_value={"id": "test-run"})
    monkeypatch.setattr(repo_to_agent.run_store, "create_run", create_run)
    thread = Mock()
    monkeypatch.setattr(repo_to_agent, "threading", SimpleNamespace(Thread=thread))

    response = repo_client.post(
        "/repo-to-agent/",
        json={"owner": "pallets", "repo": "flask", "execution_backend": backend},
    )

    assert response.status_code == 200
    assert response.json() == {"run_id": "test-run", "status": "queued"}
    create_run.assert_called_once()
    thread.return_value.start.assert_called_once()
