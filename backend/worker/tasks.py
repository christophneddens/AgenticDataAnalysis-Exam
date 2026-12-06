from typing import Any
from backend.agents.agent_manager import AgentManager
from backend.db.database import SessionLocal
from backend.db.models import AnalysisSession
from backend.worker.celery_app import celery_app


@celery_app.task(name="run_query")
def run_query(session_id: int, user_id: int, query: str) -> dict[str, Any]:
    db = SessionLocal()
    try:
        session_obj = (
            db.query(AnalysisSession)
            .filter(AnalysisSession.id == session_id, AnalysisSession.user_id == user_id)
            .first()
        )
        if not session_obj:
            return {
                "success": False,
                "synthesis": "",
                "error": "Session not found",
                "figures": [],
            }

        manager = AgentManager()
        return manager.process_query(query=query, db=db, session_id=session_id)
    finally:
        db.close()
