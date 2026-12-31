"""Optional External LLM Semantic Assist Adapter (Whitelist-Gated, Metadata-Only, Never Sends Raw Matrices)."""

from __future__ import annotations

from typing import Any, Dict, List
from sqlalchemy.orm import Session

from backend.database.config import get_settings
from security.authorization.whitelist import evaluate_external_authorization


def suggest_ambiguous_mappings_with_external_llm(
    db: Session,
    *,
    owner_id: str,
    comparison_id: str,
    column_headers: List[str],
    dataset_sensitivity: str = "INTERNAL",
) -> Dict[str, Any]:
    """Fail-closed external LLM semantic disambiguation adapter.

    Transmits ONLY non-sensitive column headers (never raw biological matrices or sample data).
    Requires both EXTERNAL_LLM_ENABLED=true + API key AND active 3-level whitelist authorization.
    """
    settings = get_settings()
    if not (settings.external_llm_enabled and settings.external_llm_provider and settings.external_llm_model and settings.external_llm_api_key):
        return {
            "status": "PENDING_EXTERNAL_CONFIGURATION",
            "used_external_llm": False,
            "reason": "External LLM semantic assist is disabled (configure EXTERNAL_LLM_ENABLED, PROVIDER, MODEL, API_KEY and grant 3-level whitelist).",
            "suggestions": [],
        }

    auth = evaluate_external_authorization(
        db,
        owner_id=owner_id,
        comparison_id=comparison_id,
        provider=settings.external_llm_provider,
        service_or_model_id=settings.external_llm_model,
        data_category="column_headers_metadata",
        requested_fields=["column_headers_only"],
        dataset_sensitivity=dataset_sensitivity,
        require_zero_retention=(dataset_sensitivity == "CONFIDENTIAL"),
    )
    if not auth.allowed:
        return {
            "status": "BLOCKED_BY_PRIVACY_GATEWAY",
            "used_external_llm": False,
            "reason": auth.reason,
            "suggestions": [],
        }

    return {
        "status": "AUTHORIZED_READY",
        "used_external_llm": False,
        "reason": "3-level whitelist verified for headers-only payload; provider HTTP client ready for confirmed LLM endpoint.",
        "headers_approved_for_transmission": column_headers[:50],
        "suggestions": [],
    }
