"""PostgreSQL SQLAlchemy 2.0 ORM defining all 27 normalized UCCA entities.

Includes all 25 core entities from Master Prompt Section 14 plus first-class
checkpoint persistence (orchestrator_checkpoints) and human-in-the-loop
feedback tracking (user_feedback_records). Large scientific matrices are
never stored directly in PostgreSQL; only object storage URIs and SHA-256
digests are recorded here.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


# 1. organizations
class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    default_execution_env: Mapped[str] = mapped_column(String(50), default="user_local")
    privacy_policy_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    users: Mapped[List["User"]] = relationship(back_populates="organization")


# 2. users
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="researcher", index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped[Optional["Organization"]] = relationship(back_populates="users")


# 3. data_sources
class DataSource(Base):
    __tablename__ = "data_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)  # upload, url, geo, ncbi, uniprot, ensembl, reactome, benchmark
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    origin_reference: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # sanitized/accession ref
    connector_status: Mapped[str] = mapped_column(String(40), default="active")
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 4. datasets
class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    data_source_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True
    )
    comparison_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("comparisons.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_format: Mapped[str] = mapped_column(String(32), nullable=False)
    modality: Mapped[str] = mapped_column(String(64), default="unknown")
    sensitivity: Mapped[str] = mapped_column(String(40), default="INTERNAL")
    species: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    assay_protocol: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    reference_genome: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    normalization_state: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_storage_uri: Mapped[str] = mapped_column(Text, nullable=False)
    standardized_storage_uri: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    schema_summary_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    optimization_report_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    qc_status: Mapped[str] = mapped_column(String(32), default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    versions: Mapped[List["DatasetVersion"]] = relationship(back_populates="dataset", cascade="all, delete-orphan")


# 5. dataset_versions
class DatasetVersion(Base):
    __tablename__ = "dataset_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    dataset_id: Mapped[str] = mapped_column(String(36), ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    stage: Mapped[str] = mapped_column(String(40), nullable=False)  # raw_immutable, standardized, qc_filtered
    storage_uri: Mapped[str] = mapped_column(Text, nullable=False)
    sha256_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    transformations_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dataset: Mapped["Dataset"] = relationship(back_populates="versions")


# 6. comparisons
class Comparison(Base):
    __tablename__ = "comparisons"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    anonymous_task_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True, default=new_uuid, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    research_objective: Mapped[str] = mapped_column(Text, nullable=False)
    selection_mode: Mapped[str] = mapped_column(String(32), default="hybrid")
    execution_env: Mapped[str] = mapped_column(String(40), default="user_local")
    status: Mapped[str] = mapped_column(String(40), default="CREATED", index=True)
    current_checkpoint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    config_version: Mapped[str] = mapped_column(String(40), default="1.0.0")
    max_targets_limit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # configurable, never hardcoded
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# 7. cell_profiles
class CellProfile(Base):
    __tablename__ = "cell_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    canonical_name: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_level: Mapped[str] = mapped_column(String(40), nullable=False)
    ontology_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)  # e.g. CL:0000084
    species: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    tissue_origin: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    marker_genes_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    provenance_history_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# 8. comparison_targets
class ComparisonTarget(Base):
    __tablename__ = "comparison_targets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    cell_profile_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("cell_profiles.id", ondelete="SET NULL"), nullable=True
    )
    dataset_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_level: Mapped[str] = mapped_column(String(40), nullable=False)
    selection_source: Mapped[str] = mapped_column(String(32), default="manual")  # manual, automatic, hybrid
    group_column: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    group_value: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    biological_metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 9. cell_identity_candidates
class CellIdentityCandidate(Base):
    __tablename__ = "cell_identity_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    dataset_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    cluster_or_group_key: Mapped[str] = mapped_column(String(200), nullable=False)
    proposed_label: Mapped[str] = mapped_column(String(200), nullable=False)
    entity_level: Mapped[str] = mapped_column(String(40), nullable=False)
    ontology_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    alternative_candidates_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list)
    conflicts_with_user_label: Mapped[bool] = mapped_column(Boolean, default=False)
    user_provided_label: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING")  # PENDING, CONFIRMED, REJECTED, ALTERNATIVE_SELECTED, UNKNOWN
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 10. target_confirmations
class TargetConfirmation(Base):
    __tablename__ = "target_confirmations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    candidate_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("cell_identity_candidates.id", ondelete="SET NULL"), nullable=True
    )
    target_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("comparison_targets.id", ondelete="SET NULL"), nullable=True
    )
    confirmed_by_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(String(40), nullable=False)  # confirm, reject, select_alternative, mark_unknown
    selected_label: Mapped[str] = mapped_column(String(200), nullable=False)
    rationale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 11. data_availability_records
class DataAvailabilityRecord(Base):
    __tablename__ = "data_availability_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    target_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("comparison_targets.id", ondelete="SET NULL"), nullable=True
    )
    modality: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # AVAILABLE, MISSING, INCOMPATIBLE, INVALID, PENDING
    details_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 12. comparability_assessments
class ComparabilityAssessment(Base):
    __tablename__ = "comparability_assessments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    analysis_dimension: Mapped[str] = mapped_column(String(80), nullable=False)
    classification: Mapped[str] = mapped_column(String(40), nullable=False)
    biological_factors_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    technical_factors_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    required_adjustments_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    limitations_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 13. comparison_plans
class ComparisonPlan(Base):
    __tablename__ = "comparison_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT")  # DRAFT, VALIDATED, CONFIRMED, REJECTED
    validation_errors_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    validation_warnings_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    plan_summary_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    confirmed_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 14. skill_registry
class SkillRegistryEntry(Base):
    __tablename__ = "skill_registry"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    supported_input_types_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    data_requirements_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    dependencies_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    compute_requirements_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    privacy_manifest_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# 15. plan_skill_assignments
class PlanSkillAssignment(Base):
    __tablename__ = "plan_skill_assignments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    plan_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparison_plans.id", ondelete="CASCADE"), index=True)
    skill_name: Mapped[str] = mapped_column(String(100), nullable=False)
    selection_status: Mapped[str] = mapped_column(String(32), nullable=False)  # SELECTED, OPTIONAL, UNAVAILABLE, BLOCKED, DESELECTED_BY_USER
    selection_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    required_data_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    missing_data_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    scientific_limitations_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    selected_tools_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    compute_requirements_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    execution_environment: Mapped[str] = mapped_column(String(40), default="user_local")
    privacy_requirements_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    parameters_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    user_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


# 16. execution_environments
class ExecutionEnvironmentRecord(Base):
    __tablename__ = "execution_environments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    env_type: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_status: Mapped[str] = mapped_column(String(40), nullable=False)  # active, pending_configuration, disabled
    capabilities_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    cost_budget_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cost_spent_usd: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# 17. analysis_jobs
class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("comparison_plans.id", ondelete="SET NULL"), nullable=True
    )
    skill_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    execution_environment: Mapped[str] = mapped_column(String(40), default="user_local")
    compute_provider: Mapped[str] = mapped_column(String(64), default="LocalCPUProvider")
    status: Mapped[str] = mapped_column(String(32), default="QUEUED", index=True)  # QUEUED, RUNNING, COMPLETED, FAILED, CANCELLED, SKIPPED
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    resource_usage_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    error_category: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 18. analysis_results
class AnalysisResult(Base):
    __tablename__ = "analysis_results"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("analysis_jobs.id", ondelete="CASCADE"), index=True)
    skill_name: Mapped[str] = mapped_column(String(100), nullable=False)
    skill_version: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence_level: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="SUCCESS")
    summary_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    tables_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    charts_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    statistical_assumptions_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    limitations_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    reproducibility_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    validation_passed: Mapped[bool] = mapped_column(Boolean, default=True)
    validation_notes_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 19. tool_versions
class ToolVersion(Base):
    __tablename__ = "tool_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    availability_status: Mapped[str] = mapped_column(String(40), default="installed")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (UniqueConstraint("tool_name", "version", name="uq_tool_name_version"),)


# 20. external_authorizations (3-Level Whitelist)
class ExternalAuthorization(Base):
    __tablename__ = "external_authorizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    comparison_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), nullable=True, index=True
    )
    authorization_level: Mapped[str] = mapped_column(String(32), nullable=False)  # service, data, task
    approved_provider: Mapped[str] = mapped_column(String(100), nullable=False)
    service_or_model_id: Mapped[str] = mapped_column(String(150), nullable=False)
    allowed_data_categories_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    allowed_fields_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    no_training_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    zero_retention_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    retention_policy_notes: Mapped[str] = mapped_column(Text, default="Standard API retention policy")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 21. audit_logs
class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    actor_user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)  # ALLOWED, DENIED, ERROR
    details_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# 22. decision_events (Track B — Privacy-Filtered Metadata ONLY)
class DecisionEvent(Base):
    __tablename__ = "decision_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    anonymous_task_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    stage: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    selected_skills_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    tool_versions_json: Mapped[Dict[str, str]] = mapped_column(JSON, default=dict)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    error_category: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    resource_usage_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    decision_summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_refs_json: Mapped[List[str]] = mapped_column(JSON, default=list)
    config_version: Mapped[str] = mapped_column(String(40), default="1.0.0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# 23. configuration_versions
class ConfigurationVersion(Base):
    __tablename__ = "configuration_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    version_tag: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    component: Mapped[str] = mapped_column(String(80), nullable=False)  # agent_config, skill_routing_rules, semantic_mappings
    config_snapshot_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    git_commit_sha: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    released_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    rollback_from_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 24. optimization_suggestions
class OptimizationSuggestion(Base):
    __tablename__ = "optimization_suggestions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    proposal_code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    issue_description: Mapped[str] = mapped_column(Text, nullable=False)
    affected_component: Mapped[str] = mapped_column(String(80), nullable=False)
    proposed_modification_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    unified_diff: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_evidence_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    expected_impact: Mapped[str] = mapped_column(Text, nullable=False)
    risks: Mapped[str] = mapped_column(Text, nullable=False)
    staging_test_results_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="PENDING_REVIEW", index=True)
    # PENDING_REVIEW, UNDER_REVIEW, APPROVED_RELEASED, REJECTED, ROLLED_BACK
    reviewed_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    review_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    released_version_tag: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


# 25. report_records
class ReportRecord(Base):
    __tablename__ = "report_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    report_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    html_storage_uri: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pdf_storage_uri: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reproducibility_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# 26. orchestrator_checkpoints (Pause/Resume Human-in-the-Loop Checkpoints)
class OrchestratorCheckpoint(Base):
    __tablename__ = "orchestrator_checkpoints"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    checkpoint_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    workflow_state: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="AWAITING_REVIEW")  # AWAITING_REVIEW, APPROVED, MODIFIED, REJECTED, AUTO_PASSED
    summary_for_user: Mapped[str] = mapped_column(Text, nullable=False)
    agent_proposal_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    user_resolution_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    was_overridden: Mapped[bool] = mapped_column(Boolean, default=False)
    resolved_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# 27. user_feedback_records (Structured Feedback -> Track B Optimization Signal)
class UserFeedbackRecord(Base):
    __tablename__ = "user_feedback_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    comparison_id: Mapped[str] = mapped_column(String(36), ForeignKey("comparisons.id", ondelete="CASCADE"), index=True)
    anonymous_task_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    checkpoint_type: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"))
    rating: Mapped[int] = mapped_column(Integer, nullable=False)  # 1..5
    issue_category: Mapped[str] = mapped_column(String(64), default="none")
    # none, mapping_accuracy, cell_identification, comparability_logic, statistical_method, report_clarity, latency
    affected_skill: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    sanitized_comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


Index("ix_decision_events_task_stage", DecisionEvent.anonymous_task_id, DecisionEvent.stage)
