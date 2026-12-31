"""Security & Privacy tests: SSRF URL guard, 3-level fail-closed whitelist, metadata privacy filter, and policy immutability."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest

from backend.database.models import ExternalAuthorization, User
from backend.database.session import session_scope
from backend.privacy_gateway.metadata_filter import filter_metadata_payload, sanitize_text_for_developer
from monitoring.suggestion_engine.engine import ALLOWED_OPTIMIZABLE_COMPONENTS, FORBIDDEN_POLICY_COMPONENTS
from security.authorization.whitelist import evaluate_external_authorization
from security.url_guard import UnsafeURLError, validate_url_target


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/data.csv",
        "http://127.0.0.1:8000/health",
        "https://127.0.0.1/internal.csv",
        "https://localhost/secret.tsv",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/private_matrix.csv",
        "https://192.168.1.10/lab_counts.csv",
        "https://user:secret@example.com/counts.csv",
        "https://metadata.google.internal/computeMetadata/v1/",
    ],
)
def test_ssrf_guard_blocks_unsafe_urls(bad_url: str):
    with pytest.raises(UnsafeURLError):
        validate_url_target(bad_url)


def test_metadata_privacy_filter_strips_matrices_pii_and_cot():
    dirty = {
        "stage": "EXECUTING",
        "raw_matrix": [[1, 2], [3, 4]],
        "patient_id": "PT-9981",
        "chain_of_thought": "internal hidden thoughts",
        "note": "Uploaded by jane.doe@hospital.org from /home/jane/secret.csv and https://private.lab/token=123",
    }
    clean = filter_metadata_payload(dirty)
    assert clean["raw_matrix"] == "[REDACTED_BY_PRIVACY_FILTER]"
    assert clean["patient_id"] == "[REDACTED_BY_PRIVACY_FILTER]"
    assert clean["chain_of_thought"] == "[REDACTED_BY_PRIVACY_FILTER]"
    assert "jane.doe@hospital.org" not in clean["note"]
    assert "https://private.lab" not in clean["note"]
    assert "/home/jane" not in clean["note"]


def test_three_level_external_whitelist_fails_closed():
    with session_scope() as db:
        user = db.query(User).filter(User.email == "researcher@ucca.local").first()
        assert user is not None

        # Clean any prior test auths for test_provider
        db.query(ExternalAuthorization).filter(ExternalAuthorization.approved_provider == "test_llm_provider").delete()
        db.flush()

        # 1. Zero authorizations -> FAIL CLOSED
        d0 = evaluate_external_authorization(
            db,
            owner_id=user.id,
            comparison_id=None,
            provider="test_llm_provider",
            service_or_model_id="test-model-v1",
            data_category="column_headers_metadata",
            requested_fields=["column_headers_only"],
            dataset_sensitivity="INTERNAL",
        )
        assert d0.allowed is False

        # 2. Only service + data (missing task) -> STILL FAIL CLOSED
        exp = datetime.now(timezone.utc) + timedelta(hours=24)
        db.add(ExternalAuthorization(
            owner_id=user.id, authorization_level="service", approved_provider="test_llm_provider",
            service_or_model_id="test-model-v1", allowed_data_categories_json=[], allowed_fields_json=[],
            purpose="test", no_training_verified=True, zero_retention_verified=True, expires_at=exp,
        ))
        db.add(ExternalAuthorization(
            owner_id=user.id, authorization_level="data", approved_provider="test_llm_provider",
            service_or_model_id="test-model-v1", allowed_data_categories_json=["column_headers_metadata"],
            allowed_fields_json=["column_headers_only"], purpose="test",
            no_training_verified=True, zero_retention_verified=True, expires_at=exp,
        ))
        db.flush()

        d1 = evaluate_external_authorization(
            db, owner_id=user.id, comparison_id=None, provider="test_llm_provider",
            service_or_model_id="test-model-v1", data_category="column_headers_metadata",
            requested_fields=["column_headers_only"], dataset_sensitivity="INTERNAL",
        )
        assert d1.allowed is False
        assert "task" in d1.reason

        # 3. Add task level -> ALLOWED for headers only, STILL DENIED for raw_expression_matrix or RESTRICTED_CLINICAL
        db.add(ExternalAuthorization(
            owner_id=user.id, authorization_level="task", approved_provider="test_llm_provider",
            service_or_model_id="test-model-v1", allowed_data_categories_json=["column_headers_metadata"],
            allowed_fields_json=["column_headers_only"], purpose="test",
            no_training_verified=True, zero_retention_verified=True, expires_at=exp,
        ))
        db.flush()

        d_ok = evaluate_external_authorization(
            db, owner_id=user.id, comparison_id=None, provider="test_llm_provider",
            service_or_model_id="test-model-v1", data_category="column_headers_metadata",
            requested_fields=["column_headers_only"], dataset_sensitivity="INTERNAL",
        )
        assert d_ok.allowed is True

        d_raw = evaluate_external_authorization(
            db, owner_id=user.id, comparison_id=None, provider="test_llm_provider",
            service_or_model_id="test-model-v1", data_category="column_headers_metadata",
            requested_fields=["raw_expression_matrix"], dataset_sensitivity="INTERNAL",
        )
        assert d_raw.allowed is False

        d_clin = evaluate_external_authorization(
            db, owner_id=user.id, comparison_id=None, provider="test_llm_provider",
            service_or_model_id="test-model-v1", data_category="column_headers_metadata",
            requested_fields=["column_headers_only"], dataset_sensitivity="RESTRICTED_CLINICAL",
        )
        assert d_clin.allowed is False

        # Cleanup
        db.query(ExternalAuthorization).filter(ExternalAuthorization.approved_provider == "test_llm_provider").delete()


def test_security_policies_excluded_from_optimization_engine():
    for forbidden in FORBIDDEN_POLICY_COMPONENTS:
        assert forbidden not in ALLOWED_OPTIMIZABLE_COMPONENTS
