"""Celery background worker configuration backed by Redis for asynchronous scientific execution."""

from __future__ import annotations

from celery import Celery

from backend.database.config import get_settings

settings = get_settings()

celery_app = Celery(
    "ucca_worker",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
)


@celery_app.task(name="ucca.execute_comparison_task")
def execute_comparison_task(comparison_id: str) -> dict:
    from agent.orchestrator.engine import ComparisonOrchestrator
    from backend.database.models import Comparison
    from backend.database.session import session_scope

    with session_scope() as db:
        comp = db.query(Comparison).filter(Comparison.id == comparison_id).first()
        if not comp:
            return {"status": "ERROR", "detail": "Comparison not found"}
        orch = ComparisonOrchestrator()
        return orch.execute_comparison(db, comp)
