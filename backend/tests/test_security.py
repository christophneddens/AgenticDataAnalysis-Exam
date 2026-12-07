from backend.security.code_sandbox import run_in_sandbox
from backend.tests.conftest import auth_headers


def test_sandbox_blocks_dangerous_imports_and_escapes():
    for malicious in [
        "import os",
        "import subprocess",
        "import socket",
        "open('/etc/passwd')",
        "import pandas as pd\npd.io.common.os.system('echo pwn')",
        "__import__('os')",
    ]:
        res = run_in_sandbox(malicious)
        assert res["ok"] is False
        assert res["error"]


def test_sandbox_blocks_infinite_loop_and_memory_bomb():
    loop_res = run_in_sandbox("while True:\n    pass", timeout_seconds=1)
    assert loop_res["ok"] is False
    assert "timed out" in (loop_res["error"] or "").lower()

    mem_res = run_in_sandbox("x = 'a' * (2 * 1024 * 1024 * 1024)", timeout_seconds=5)
    assert mem_res["ok"] is False


def test_sandbox_allows_safe_builtins_and_sklearn():
    code = """
import numpy as np
from sklearn.linear_model import LinearRegression

vals = sorted([3, 1, 2])
assert isinstance(vals, list)
X = np.array([[1], [2], [3]])
y = np.array([2, 4, 6])
model = LinearRegression().fit(X, y)
print("pred:", round(float(model.predict([[4]])[0]), 1))
"""
    res = run_in_sandbox(code)
    assert res["ok"] is True, res
    assert "pred: 8.0" in res["output"]


def test_sql_injection_payloads_handled_safely(client):
    sqli_payload = "' OR '1'='1' --"
    bad_login = client.post("/api/auth/login", data={"username": sqli_payload, "password": "x"})
    assert bad_login.status_code == 401

    reg = client.post("/api/auth/register", json={"username": sqli_payload, "password": "Password123!"})
    assert reg.status_code == 201
    assert reg.json()["username"] == sqli_payload

    headers = auth_headers(client, "sqli_tester")
    bad_id = client.get("/api/sessions/1 OR 1=1", headers=headers)
    assert bad_id.status_code == 422
