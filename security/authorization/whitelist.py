"""Three-level External API Whitelist authorization engine (fail-closed)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional, Set
from sqlalchemy.orm import Session

from backend.database.models import ExternalAuthorization
from security.audit.audit_logger import record_audit_event

SENSITIVE_RAW_FIELDS = {"raw_expression_matrix", "raw_fastq", "patient_pii", "raw_microscopy_pixels"}


@dataclass
class AuthorizationDecision:
    allowed: bool
    reason: str
    matched_authorization_ids: List[str]
    no_training_verified: bool = False
    zero_retention_verified: bool = False


def evaluate_external_authorization(
    db: Session,
    *,
    owner_id: str,
    comparison_id: Optional[str],
    provider: str,
    service_or_model_id: str,
    data_category: str,
    requested_fields: List[str],
    dataset_sensitivity: str = "INTERNAL",
    require_zero_retention: bool = False,
) -> AuthorizationDecision:
    """Verify all three authorization levels (service, data, task). Fails closed if any check fails."""
    now = datetime.now(timezone.utc)

    # Hard block sending raw biological matrices or clinical PII externally by default
    if dataset_sensitivity == "RESTRICTED_CLINICAL":
        record_audit_event(
            db,
            actor_user_id=owner_id,
            actor_role="system",
            action="external_api_check",
            resource_type="external_service",
            resource_id=f"{provider}:{service_or_model_id}",
            outcome="DENIED",
            details={"reason": "RESTRICTED_CLINICAL data cannot be sent to external services."},
        )
        return AuthorizationDecision(
            allowed=False,
            reason="Fail-closed: RESTRICTED_CLINICAL datasets are prohibited from external API transmission.",
            matched_authorization_ids=[],
        )

    active_auths = (
        db.query(ExternalAuthorization)
        .filter(
            ExternalAuthorization.owner_id == owner_id,
            ExternalAuthorization.approved_provider == provider,
            ExternalAuthorization.service_or_model_id == service_or_model_id,
            ExternalAuthorization.revoked == False,  # noqa: E712
            ExternalAuthorization.expires_at > now,
        )
        .all()
    )

    service_auth = next((a for a in active_auths if a.authorization_level == "service"), None)
    data_auth = next((a for a in active_auths if a.authorization_level == "data"), None)
    task_auth = next(
        (
            a
            for a in active_auths
            if a.authorization_level == "task" and (a.comparison_id is None or a.comparison_id == comparison_id)
        ),
        None,
    )

    missing_levels = []
    if not service_auth:
        missing_levels.append("service")
    if not data_auth:
        missing_levels.append("data")
    if not task_auth:
        missing_levels.append("task")

    if missing_levels:
        reason = f"Fail-closed: missing active authorization level(s): {', '.join(missing_levels)} for {provider}/{service_or_model_id}."
        record_audit_event(
            db,
            actor_user_id=owner_id,
            actor_role="system",
            action="external_api_check",
            resource_type="external_service",
            resource_id=f"{provider}:{service_or_model_id}",
            outcome="DENIED",
            details={"missing_levels": missing_levels, "comparison_id": comparison_id},
        )
        return AuthorizationDecision(allowed=False, reason=reason, matched_authorization_ids=[])

    # Verify policy guarantees: distinguish no-training vs zero-retention
    if not service_auth.no_training_verified:
        return AuthorizationDecision(
            allowed=False,
            reason="Fail-closed: provider no-training policy is not verified on service authorization.",
            matched_authorization_ids=[],
        )
    if require_zero_retention and not service_auth.zero_retention_verified:
        return AuthorizationDecision(
            allowed=False,
            reason="Fail-closed: zero-retention policy required for this data sensitivity but not verified.",
            matched_authorization_ids=[],
        )

    # Verify data categories & allowed fields strictly
    allowed_cats: Set[str] = set(data_auth.allowed_data_categories_json or [])
    allowed_fields: Set[str] = set(data_auth.allowed_fields_json or [])
    if data_category not in allowed_cats:
        return AuthorizationDecision(
            allowed=False,
            reason=f"Fail-closed: data category '{data_category}' not permitted in data-level authorization.",
            matched_authorization_ids=[],
        )
    disallowed_fields = [f for f in requested_fields if f not in allowed_fields]
    if disallowed_fields:
        return AuthorizationDecision(
            allowed=False,
            reason=f"Fail-closed: field(s) {disallowed_fields} not permitted in data-level authorization.",
            matched_authorization_ids=[],
        )
    if any(f in SENSITIVE_RAW_FIELDS for f in requested_fields) and dataset_sensitivity != "PUBLIC":
        return AuthorizationDecision(
            allowed=False,
            reason="Fail-closed: raw matrices/PII cannot be transmitted externally for non-PUBLIC datasets.",
            matched_authorization_ids=[],
        )

    matched = [service_auth.id, data_auth.id, task_auth.id]
    record_audit_event(
        db,
        actor_user_id=owner_id,
        actor_role="system",
        action="external_api_check",
        resource_type="external_service",
        resource_id=f"{provider}:{service_or_model_id}",
        outcome="ALLOWED",
        details={
            "comparison_id": comparison_id,
            "matched_ids": matched,
            "fields": requested_fields,
            "no_training": service_auth.no_training_verified,
            "zero_retention": service_auth.zero_retention_verified,
        },
    )
    return AuthorizationDecision(
        allowed=True,
        reason="Verified across service, data, and task authorization levels.",
        matched_authorization_ids=matched,
        no_training_verified=service_auth.no_training_verified,
        zero_retention_verified=service_auth.zero_retention_verified,
    )
