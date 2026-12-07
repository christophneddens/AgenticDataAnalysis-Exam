import pandas as pd
from backend.tests.conftest import auth_headers
from backend.worker.celery_app import celery_app


def test_query_persists_messages_and_chart_across_reload(client, tmp_path):
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = False
    celery_app.conf.task_store_eager_result = True

    headers_a = auth_headers(client, "persister_a")
    headers_b = auth_headers(client, "persister_b")
    csv_path = tmp_path / "metrics.csv"
    pd.DataFrame({"x": [1, 2, 3], "y": [10, 20, 30]}).to_csv(csv_path, index=False)

    up = client.post(
        "/api/datasets/upload",
        files={"file": ("metrics.csv", csv_path.read_bytes(), "text/csv")},
        headers=headers_a,
    )
    assert up.status_code == 201
    ds_id = up.json()["id"]

    sess = client.post(
        "/api/sessions",
        json={"title": "Chart Session", "dataset_id": ds_id},
        headers=headers_a,
    )
    assert sess.status_code == 201
    sess_id = sess.json()["id"]

    q = client.post(
        f"/api/sessions/{sess_id}/query",
        json={"query": "Plot y and count rows"},
        headers=headers_a,
    )
    assert q.status_code == 202
    task_id = q.json()["task_id"]

    status_res = client.get(f"/api/tasks/{task_id}", headers=headers_a)
    assert status_res.status_code == 200
    assert status_res.json()["status"] == "SUCCESS"

    assert client.get(f"/api/tasks/{task_id}", headers=headers_b).status_code == 404
    assert client.get(f"/api/sessions/{sess_id}", headers=headers_b).status_code == 404
    assert client.get(f"/api/datasets/{ds_id}", headers=headers_b).status_code == 404

    detail = client.get(f"/api/sessions/{sess_id}", headers=headers_a)
    assert detail.status_code == 200
    data = detail.json()
    assert len(data["messages"]) == 2
    assert data["messages"][0]["role"] == "user"
    assert data["messages"][1]["role"] == "assistant"
    assert len(data["visualizations"]) == 1
    assert "data" in data["visualizations"][0]["figure_json"]
