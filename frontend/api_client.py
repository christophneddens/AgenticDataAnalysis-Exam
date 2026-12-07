import os
from typing import Any
import httpx

BACKEND_URL = os.environ.get("BACKEND_URL", "http://localhost:8000").rstrip("/")


class ApiClient:
    def __init__(self, base_url: str = BACKEND_URL, token: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _headers(self) -> dict[str, str]:
        if not self.token:
            return {}
        return {"Authorization": f"Bearer {self.token}"}

    def register(self, username: str, password: str) -> dict[str, Any]:
        r = httpx.post(
            f"{self.base_url}/api/auth/register",
            json={"username": username, "password": password},
            timeout=15.0,
        )
        r.raise_for_status()
        return r.json()

    def login(self, username: str, password: str) -> str:
        r = httpx.post(
            f"{self.base_url}/api/auth/login",
            data={"username": username, "password": password},
            timeout=15.0,
        )
        r.raise_for_status()
        token = r.json()["access_token"]
        self.token = token
        return token

    def upload_dataset(self, filename: str, content: bytes) -> dict[str, Any]:
        r = httpx.post(
            f"{self.base_url}/api/datasets/upload",
            files={"file": (filename, content, "text/csv")},
            headers=self._headers(),
            timeout=30.0,
        )
        r.raise_for_status()
        return r.json()

    def list_datasets(self) -> list[dict[str, Any]]:
        r = httpx.get(
            f"{self.base_url}/api/datasets",
            headers=self._headers(),
            timeout=15.0,
        )
        r.raise_for_status()
        return r.json()

    def create_session(self, title: str, dataset_id: int | None) -> dict[str, Any]:
        r = httpx.post(
            f"{self.base_url}/api/sessions",
            json={"title": title, "dataset_id": dataset_id},
            headers=self._headers(),
            timeout=15.0,
        )
        r.raise_for_status()
        return r.json()

    def list_sessions(self) -> list[dict[str, Any]]:
        r = httpx.get(
            f"{self.base_url}/api/sessions",
            headers=self._headers(),
            timeout=15.0,
        )
        r.raise_for_status()
        return r.json()

    def get_session(self, session_id: int) -> dict[str, Any]:
        r = httpx.get(
            f"{self.base_url}/api/sessions/{session_id}",
            headers=self._headers(),
            timeout=15.0,
        )
        r.raise_for_status()
        return r.json()

    def submit_query(self, session_id: int, query: str) -> dict[str, Any]:
        r = httpx.post(
            f"{self.base_url}/api/sessions/{session_id}/query",
            json={"query": query},
            headers=self._headers(),
            timeout=15.0,
        )
        r.raise_for_status()
        return r.json()

    def get_task(self, task_id: str) -> dict[str, Any]:
        r = httpx.get(
            f"{self.base_url}/api/tasks/{task_id}",
            headers=self._headers(),
            timeout=15.0,
        )
        r.raise_for_status()
        return r.json()
