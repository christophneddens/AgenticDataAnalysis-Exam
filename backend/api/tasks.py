from celery.result import AsyncResult
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from backend.api.auth import get_current_user
from backend.db.database import get_db
from backend.db.models import AnalysisSession, User
from backend.worker.celery_app import celery_app
from backend.worker.tasks import run_query

router = APIRouter(prefix="/api", tags=["tasks"])


class QueryRequest(BaseModel):
    query: str


class TaskEnqueueResponse(BaseModel):
    task_id: str
    status: str


class TaskStatusResponse(BaseModel):
    task_id: str
    status: str
    result: dict | None = None
    error: str | None = None


@router.post("/sessions/{session_id}/query", response_model=TaskEnqueueResponse, status_code=status.HTTP_202_ACCEPTED)
def enqueue_session_query(
    session_id: int,
    payload: QueryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    session_obj = (
        db.query(AnalysisSession)
        .filter(AnalysisSession.id == session_id, AnalysisSession.user_id == current_user.id)
        .first()
    )
    if not session_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    async_res = run_query.delay(session_id=session_id, user_id=current_user.id, query=payload.query)
    return TaskEnqueueResponse(task_id=async_res.id, status="queued")


@router.get("/tasks/{task_id}", response_model=TaskStatusResponse)
def get_task_status(
    task_id: str,
    current_user: User = Depends(get_current_user),
):
    res = AsyncResult(task_id, app=celery_app)
    state = res.state
    if state == "SUCCESS":
        payload = res.result if isinstance(res.result, dict) else {}
        if payload.get("user_id") != current_user.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
        clean_result = {k: v for k, v in payload.items() if k != "user_id"}
        return TaskStatusResponse(task_id=task_id, status=state, result=clean_result)
    if state == "FAILURE":
        return TaskStatusResponse(task_id=task_id, status=state, error=str(res.result))
    return TaskStatusResponse(task_id=task_id, status=state)
