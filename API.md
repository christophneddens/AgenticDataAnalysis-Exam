# API Reference

Base URL (local/Docker): `http://localhost:8000`

## Health & Observability
- `GET /health` — Verifies database connectivity (`SELECT 1`) and returns `{"status": "ok"}`.
- `GET /metrics` — Returns request and error counters.

## Authentication (`/api/auth`)
- `POST /api/auth/register` — Registers a user (`username`, `password`); returns `201` without password hash or `400` if username exists.
- `POST /api/auth/login` — Form login (`username`, `password`); returns `{"access_token": "...", "token_type": "bearer"}`.
- `GET /api/auth/me` — Returns current authenticated user profile (`401` if unauthenticated).

## Datasets (`/api/datasets`)
Requires `Authorization: Bearer <token>`.
- `POST /api/datasets/upload` — Multipart `.csv` upload stored under `uploads/user_{id}/{uuid}_{filename}` and recorded in `datasets`.
- `GET /api/datasets` — Lists datasets owned by the authenticated user.
- `GET /api/datasets/{dataset_id}` — Returns dataset metadata or `404` if not found / owned by another user.

## Sessions & Async Queries (`/api/sessions`, `/api/tasks`)
Requires `Authorization: Bearer <token>`.
- `POST /api/sessions` — Creates an analysis session (`title`, optional `dataset_id`).
- `GET /api/sessions` — Lists sessions owned by the authenticated user.
- `GET /api/sessions/{session_id}` — Returns session details with ordered `messages` and `visualizations`, or `404` if not owned by user.
- `POST /api/sessions/{session_id}/query` — Enqueues `run_query` in Celery and returns `202` `{"task_id": "...", "status": "queued"}`.
- `GET /api/tasks/{task_id}` — Returns Celery task status and result/error scoped to the owning user (`404` if owned by another user).
