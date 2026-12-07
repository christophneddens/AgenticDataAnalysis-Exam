# Target Architecture

## Overview
The platform separates UI, API, asynchronous execution, and persistence into isolated services:
- **Streamlit frontend (`8501`)**: Thin screens for login/register, `.csv` upload, session selection, chat with task polling, and Plotly chart rendering (`plotly.io.from_json`).
- **FastAPI backend (`8000`)**: JWT authentication, per-user dataset & session endpoints with `404` ownership enforcement, task enqueueing, `/health`, `/metrics`, and JSON structured logging.
- **PostgreSQL (`5432`)**: Durable storage for `users`, `datasets`, `sessions`, `messages`, and `visualizations`.
- **Redis (`6379`) & Celery worker**: Broker/backend queue and background worker running `AgentManager` against the isolated Python sandbox (`run_in_sandbox`).
- **Flower (`5555`)**: Monitors Celery workers and task execution.

## Data & Isolation Guarantees
- Every data/session/query endpoint resolves `current_user` from the JWT token and filters by `user_id`.
- Uploaded `.csv` files are stored under per-user directories (`uploads/user_{id}/`) with unique UUID prefixes via a shared Docker volume (`uploads_data`) across `backend` and `worker`.
- Sandbox execution validates AST attributes/names, enforces an import allowlist, strips `.env`/secrets from environment variables, sets `RLIMIT_AS` (1 GiB), and enforces a subprocess timeout.
