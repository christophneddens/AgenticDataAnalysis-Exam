# Setup Guide

## Prerequisites
- Python 3.12+
- Docker & Docker Compose v2
- Groq API key (for live LLM runs)

## 1. Environment Configuration
Create a local `.env` file from `.env.example` (never commit `.env`):

    cp .env.example .env

Set `LLM_API_KEY`, `LLM_API_BASE=[https://api.groq.com/openai/v1](https://api.groq.com/openai/v1)`, `LLM_MODEL=llama-3.3-70b-versatile`, `POSTGRES_PASSWORD`, and `JWT_SECRET` (`openssl rand -hex 32`).

## 2. Run Full Stack with Docker Compose

    docker compose up -d --build
    docker compose ps

Services and ports:
- PostgreSQL: `5432`
- Redis: `6379`
- FastAPI backend: `8000` (`/health`, `/metrics`, `/docs`)
- Celery worker: background task execution (`run_query`)
- Flower: `5555` (Celery monitoring)
- Streamlit frontend: `8501`

## 3. Run Tests & Coverage in Docker

    docker compose exec backend pytest backend/tests -v --cov=backend --cov-report=term-missing
