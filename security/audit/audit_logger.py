"""Immutable audit trail logger writing security and privacy events to PostgreSQL."""

from __future__ import annotations

from typing import Any, Dict, Optional
from sqlalchemy.orm import Session

from backend.database.models import AuditLog


def record_audit_event(
    db: Session,
    *,
    actor_user_id: Optional[str],
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: Optional[str],
    outcome: str,
    details: Optional[Dict[str, Any]] = None,
) -> AuditLog:
    entry = AuditLog(
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        details_json=details or {},
    )
    db.add(entry)
    db.flush()
    return entry
