import os
from pathlib import Path
from typing import Any
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("JWT_SECRET", "test-secret-key-at-least-32-bytes-long!!")
os.environ.setdefault("JWT_EXPIRE_MINUTES", "60")
os.environ.setdefault("FRONTEND_URL", "http://localhost:8501")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from backend.db.database import Base, get_db  # noqa: E402
from backend.db import models  # noqa: F401, E402
from backend.api import auth, datasets, sessions, tasks  # noqa: E402
from backend.api.main import app  # noqa: E402
from backend.worker.celery_app import celery_app  # noqa: E402
from backend.worker import tasks as worker_tasks  # noqa: E402


class ToolCapableFakeLLM(GenericFakeChatModel):
    def bind_tools(self, tools: Any, **kwargs: Any):
        return self


@pytest.fixture()
def test_db_session(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_agentic.db"
    db_url = f"sqlite:///{db_file}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    monkeypatch.setattr(datasets, "BASE_UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(worker_tasks, "SessionLocal", TestingSessionLocal)

    def _get_test_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_test_db

    db = TestingSessionLocal()
    try:
        yield db, TestingSessionLocal
    finally:
        db.close()
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture()
def client(test_db_session, monkeypatch):
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False

    fake_llm = ToolCapableFakeLLM(
        messages=iter([
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "execute_python",
                        "args": {
                            "thought": "Run the code.", "code": "import plotly.graph_objects as go\nprint('rows:', len(df))\nfig = go.Figure(data=[go.Bar(y=[1, 2, 3])])\nsave_fig(fig)"
                        },
                        "id": "call_1",
                    }
                ],
            ),
            AIMessage(content="Analysis complete: summary and chart generated."),
        ])
    )

    class _TestAgentManager(worker_tasks.AgentManager):
        def __init__(self, llm=None):
            super().__init__(llm=fake_llm)

    monkeypatch.setattr(worker_tasks, "AgentManager", _TestAgentManager)

    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def auth_headers(client: TestClient, username: str, password: str = "SecretPass123!") -> dict[str, str]:
    client.post("/api/auth/register", json={"username": username, "password": password})
    res = client.post("/api/auth/login", data={"username": username, "password": password})
    assert res.status_code == 200
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
