from backend.tests.conftest import auth_headers


def test_health_and_metrics(client):
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_metrics = client.get("/metrics")
    assert r_metrics.status_code == 200
    assert "requests_total" in r_metrics.json()


def test_auth_register_login_and_me(client):
    r_unauth = client.get("/api/auth/me")
    assert r_unauth.status_code == 401

    reg = client.post("/api/auth/register", json={"username": "alice", "password": "Password123!"})
    assert reg.status_code == 201
    body = reg.json()
    assert body["username"] == "alice"
    assert "hashed_password" not in body

    dup = client.post("/api/auth/register", json={"username": "alice", "password": "Password123!"})
    assert dup.status_code == 400

    bad_login = client.post("/api/auth/login", data={"username": "alice", "password": "wrong"})
    assert bad_login.status_code == 401

    login = client.post("/api/auth/login", data={"username": "alice", "password": "Password123!"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["username"] == "alice"


def test_dataset_and_session_isolation(client):
    h_a = auth_headers(client, "user_a")
    h_b = auth_headers(client, "user_b")

    bad_ext = client.post(
        "/api/datasets/upload",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        headers=h_a,
    )
    assert bad_ext.status_code == 400

    up = client.post(
        "/api/datasets/upload",
        files={"file": ("sample.csv", b"a,b\n1,2\n3,4\n", "text/csv")},
        headers=h_a,
    )
    assert up.status_code == 201
    ds_id = up.json()["id"]

    assert len(client.get("/api/datasets", headers=h_a).json()) == 1
    assert len(client.get("/api/datasets", headers=h_b).json()) == 0
    assert client.get(f"/api/datasets/{ds_id}", headers=h_b).status_code == 404

    s_res = client.post(
        "/api/sessions",
        json={"title": "A Session", "dataset_id": ds_id},
        headers=h_a,
    )
    assert s_res.status_code == 201
    sess_id = s_res.json()["id"]

    assert client.get(f"/api/sessions/{sess_id}", headers=h_a).status_code == 200
    assert client.get(f"/api/sessions/{sess_id}", headers=h_b).status_code == 404
    assert client.post(
        f"/api/sessions/{sess_id}/query",
        json={"query": "summarize"},
        headers=h_b,
    ).status_code == 404
