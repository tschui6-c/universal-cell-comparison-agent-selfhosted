"""FastAPI Backend Application for Universal Cell Comparison Agent (UCCA).

Implements all Master Prompt Section 17 REST endpoints with strict RBAC separation
between Researcher Workspace and Developer Metadata-Only Monitoring Dashboard.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import redis
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from agent.data_parser.ingestion import PublicDatabaseConnectors, ingest_bytes_as_dataset, ingest_from_url
from agent.orchestrator.engine import ComparisonOrchestrator, load_agent_config
from backend.authentication.auth_service import (
    create_access_token,
    get_current_user,
    hash_password,
    require_any_authenticated,
    require_developer,
    require_researcher,
    verify_password,
)
from backend.database.config import REPO_ROOT, get_settings
from backend.database.models import (
    AnalysisJob,
    AnalysisResult,
    AuditLog,
    CellIdentityCandidate,
    CellProfile,
    ComparabilityAssessment,
    Comparison,
    ComparisonPlan,
    ComparisonTarget,
    ConfigurationVersion,
    DataAvailabilityRecord,
    DataSource,
    Dataset,
    DecisionEvent,
    ExternalAuthorization,
    OptimizationSuggestion,
    OrchestratorCheckpoint,
    Organization,
    PlanSkillAssignment,
    ReportRecord,
    SkillRegistryEntry,
    User,
    UserFeedbackRecord,
)
from backend.database.session import check_db_health, get_db, session_scope
from backend.database.storage import get_storage
from execution_router.router import PrivacyAwareExecutionRouter
from monitoring.decision_logger.logger import compute_developer_metrics, render_prometheus_metrics
from monitoring.suggestion_engine.engine import (
    approve_and_release_suggestion,
    rollback_configuration_version,
    run_issue_detection_and_generate_suggestions,
)
from scripts.seed_db import seed_database
from security.access_control.tenant import assert_comparison_access, assert_dataset_access
from security.audit.audit_logger import record_audit_event
from security.url_guard import UnsafeURLError
from skills.registry import get_skill_registry

settings = get_settings()
app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="Modular, privacy-aware scientific bioinformatics platform for multi-modal cell comparison.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

orchestrator = ComparisonOrchestrator()
exec_router = PrivacyAwareExecutionRouter()


@app.on_event("startup")
def _on_startup() -> None:
    try:
        with session_scope() as db:
            seed_database(db)
    except Exception:
        pass


# ==============================================================================
# Pydantic Request Schemas
# ==============================================================================


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(default="researcher")  # researcher or developer


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str


class CreateComparisonRequest(BaseModel):
    title: str = Field(min_length=2, max_length=255)
    research_objective: str = Field(min_length=5)
    selection_mode: str = Field(default="hybrid")
    execution_env: str = Field(default="user_local")
    max_targets_limit: Optional[int] = None


class UrlDatasetRequest(BaseModel):
    url: str
    sensitivity: str = "PUBLIC"
    species: Optional[str] = None
    assay_protocol: Optional[str] = None
    modality_hint: Optional[str] = None
    user_annotations: Dict[str, Any] = Field(default_factory=dict)


class LoadBenchmarkRequest(BaseModel):
    benchmark_key: str  # bulk_rnaseq, scrnaseq, morphology_pair, spatial, proteomics
    sensitivity: str = "PUBLIC"


class OptimizeDataRequest(BaseModel):
    mapping_overrides: Dict[str, Dict[str, str]] = Field(default_factory=dict)


class ResolveCheckpoint1Request(BaseModel):
    approved: bool = True
    mapping_overrides: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    species_updates: Dict[str, str] = Field(default_factory=dict)
    comment: str = ""


class IdentifyTargetsRequest(BaseModel):
    selection_mode: Optional[str] = None
    manual_targets: List[Dict[str, Any]] = Field(default_factory=list)


class ConfirmTargetsRequest(BaseModel):
    decisions: List[Dict[str, Any]]
    save_cell_profiles: bool = True


class ConfirmPlanRequest(BaseModel):
    skill_edits: List[Dict[str, Any]] = Field(default_factory=list)


class SubmitFeedbackRequest(BaseModel):
    checkpoint_type: str = "CP4_RESULT_FEEDBACK"
    rating: int = Field(ge=1, le=5)
    issue_category: str = "none"
    affected_skill: Optional[str] = None
    comment: str = ""


class CreateAuthorizationRequest(BaseModel):
    comparison_id: Optional[str] = None
    authorization_level: str  # service, data, task
    approved_provider: str
    service_or_model_id: str
    allowed_data_categories: List[str] = Field(default_factory=list)
    allowed_fields: List[str] = Field(default_factory=list)
    purpose: str
    no_training_verified: bool = True
    zero_retention_verified: bool = False
    retention_policy_notes: str = "No-training API tier verified"
    expires_in_hours: int = Field(default=168, ge=1, le=8760)


class DeveloperReviewRequest(BaseModel):
    comment: str = ""


class RollbackRequest(BaseModel):
    target_version_tag: str
    reason: str = "Developer rollback requested"


# ==============================================================================
# Health, System & Public Catalog Endpoints
# ==============================================================================


@app.get("/health")
def health_check():
    db_status = check_db_health()
    try:
        r = redis.from_url(settings.redis_url, socket_connect_timeout=1)
        r.ping()
        redis_status = "connected"
    except Exception:
        redis_status = "unavailable"
    cfg_ver = str(load_agent_config().get("version", "1.0.0"))
    return {
        "status": "ok" if db_status == "connected" else "degraded",
        "database": db_status,
        "redis": redis_status,
        "active_config_version": cfg_ver,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/v1/system/compute")
def get_compute_resources(current_user: User = Depends(require_any_authenticated)):
    return {
        "providers": exec_router.get_all_provider_snapshots(),
        "default_env": settings.default_execution_env,
    }


@app.get("/api/v1/skills")
def list_skills(current_user: User = Depends(require_any_authenticated)):
    return {"skills": list(get_skill_registry().list_manifests().values())}


@app.get("/api/v1/connectors")
def list_database_connectors(current_user: User = Depends(require_researcher)):
    return {"connectors": PublicDatabaseConnectors.CONNECTOR_CATALOG}


@app.get("/api/v1/connectors/{connector_id}/lookup")
def lookup_public_database(
    connector_id: str,
    query: str = Query(..., min_length=1),
    current_user: User = Depends(require_researcher),
):
    return PublicDatabaseConnectors.lookup(connector_id, query)


# ==============================================================================
# Authentication & RBAC
# ==============================================================================


@app.post("/api/v1/auth/register", status_code=201)
def register_user(req: RegisterRequest, db: Session = Depends(get_db)):
    if req.role not in ("researcher", "developer"):
        raise HTTPException(status_code=400, detail="Role must be 'researcher' or 'developer'.")
    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(status_code=409, detail="Email already registered.")
    org = db.query(Organization).first()
    user = User(
        organization_id=org.id if org else None,
        email=req.email,
        full_name=req.full_name,
        password_hash=hash_password(req.password),
        role=req.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role},
    }


@app.post("/api/v1/auth/login")
def login_user(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
    user.last_login_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        actor_user_id=user.id,
        actor_role=user.role,
        action="user_login",
        resource_type="user",
        resource_id=user.id,
        outcome="ALLOWED",
    )
    db.commit()
    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user.id, "email": user.email, "full_name": user.full_name, "role": user.role},
    }


@app.get("/api/v1/auth/me")
def get_me(current_user: User = Depends(require_any_authenticated)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "organization_id": current_user.organization_id,
    }


# ==============================================================================
# Comparisons Core Workflow (Master Prompt Section 17)
# ==============================================================================


@app.post("/api/v1/comparisons", status_code=201)
def create_comparison(
    req: CreateComparisonRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    cfg_ver = str(load_agent_config().get("version", "1.0.0"))
    comp = Comparison(
        owner_id=current_user.id,
        organization_id=current_user.organization_id,
        title=req.title,
        research_objective=req.research_objective,
        selection_mode=req.selection_mode,
        execution_env=req.execution_env,
        status="CREATED",
        config_version=cfg_ver,
        max_targets_limit=req.max_targets_limit,
    )
    db.add(comp)
    db.commit()
    db.refresh(comp)
    return _serialize_comparison(comp)


@app.get("/api/v1/comparisons")
def list_comparisons(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    q = db.query(Comparison)
    if current_user.role != "sysadmin":
        q = q.filter(Comparison.owner_id == current_user.id)
    comps = q.order_by(Comparison.updated_at.desc()).limit(100).all()
    return {"comparisons": [_serialize_comparison(c) for c in comps]}


@app.get("/api/v1/comparisons/{comparison_id}/status")
def get_comparison_status(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    datasets = db.query(Dataset).filter(Dataset.comparison_id == comp.id).all()
    targets = db.query(ComparisonTarget).filter(ComparisonTarget.comparison_id == comp.id).all()
    jobs = db.query(AnalysisJob).filter(AnalysisJob.comparison_id == comp.id).order_by(AnalysisJob.created_at.asc()).all()
    checkpoints = (
        db.query(OrchestratorCheckpoint)
        .filter(OrchestratorCheckpoint.comparison_id == comp.id)
        .order_by(OrchestratorCheckpoint.created_at.asc())
        .all()
    )
    return {
        "comparison": _serialize_comparison(comp),
        "datasets": [_serialize_dataset(d) for d in datasets],
        "targets": [
            {
                "id": t.id,
                "label": t.label,
                "entity_level": t.entity_level,
                "selection_source": t.selection_source,
                "group_column": t.group_column,
                "group_value": t.group_value,
                "confirmed": t.confirmed,
            }
            for t in targets
        ],
        "checkpoints": [
            {
                "id": cp.id,
                "checkpoint_type": cp.checkpoint_type,
                "workflow_state": cp.workflow_state,
                "status": cp.status,
                "summary_for_user": cp.summary_for_user,
                "agent_proposal": cp.agent_proposal_json,
                "user_resolution": cp.user_resolution_json,
                "was_overridden": cp.was_overridden,
                "created_at": cp.created_at.isoformat() if cp.created_at else None,
                "resolved_at": cp.resolved_at.isoformat() if cp.resolved_at else None,
            }
            for cp in checkpoints
        ],
        "jobs": [
            {
                "id": j.id,
                "skill_name": j.skill_name,
                "execution_environment": j.execution_environment,
                "compute_provider": j.compute_provider,
                "status": j.status,
                "duration_ms": j.duration_ms,
                "resource_usage": j.resource_usage_json,
                "error_category": j.error_category,
                "error_message": j.error_message,
            }
            for j in jobs
        ],
    }


@app.post("/api/v1/comparisons/{comparison_id}/cancel")
def cancel_comparison(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    comp.status = "CANCELLED"
    comp.current_checkpoint = None
    db.commit()
    return {"id": comp.id, "status": comp.status}


# ==============================================================================
# Dataset Upload, Secure URL Ingestion, Built-In Benchmarks & Retrieval
# ==============================================================================


@app.post("/api/v1/comparisons/{comparison_id}/datasets", status_code=201)
async def upload_dataset(
    comparison_id: str,
    file: UploadFile = File(...),
    sensitivity: str = Form("INTERNAL"),
    species: Optional[str] = Form(None),
    assay_protocol: Optional[str] = Form(None),
    reference_genome: Optional[str] = Form(None),
    modality_hint: Optional[str] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    raw_bytes = await file.read()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds max upload size ({settings.max_upload_mb} MB).")
    try:
        comp.status = "INGESTING"
        ds = ingest_bytes_as_dataset(
            db,
            owner_id=current_user.id,
            organization_id=current_user.organization_id,
            comparison_id=comp.id,
            filename=file.filename or "dataset.csv",
            raw_bytes=raw_bytes,
            source_type="upload",
            source_name="Direct File Upload",
            sensitivity=sensitivity,
            species=species,
            assay_protocol=assay_protocol,
            reference_genome=reference_genome,
            modality_hint=modality_hint,
        )
        comp.status = "CLASSIFYING"
        db.commit()
        db.refresh(ds)
        return _serialize_dataset(ds)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/comparisons/{comparison_id}/datasets/url", status_code=201)
def ingest_dataset_url(
    comparison_id: str,
    req: UrlDatasetRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    try:
        comp.status = "INGESTING"
        ds = ingest_from_url(
            db,
            owner_id=current_user.id,
            organization_id=current_user.organization_id,
            comparison_id=comp.id,
            url=req.url,
            sensitivity=req.sensitivity,
            species=req.species,
            assay_protocol=req.assay_protocol,
            modality_hint=req.modality_hint,
            user_annotations=req.user_annotations,
        )
        comp.status = "CLASSIFYING"
        db.commit()
        db.refresh(ds)
        return _serialize_dataset(ds)
    except UnsafeURLError as exc:
        db.commit()  # persist audit denial record
        raise HTTPException(status_code=400, detail=f"URL rejected by SSRF/security guard: {exc}") from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/comparisons/{comparison_id}/datasets/benchmark", status_code=201)
def attach_reference_benchmark(
    comparison_id: str,
    req: LoadBenchmarkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    """Attach one of the built-in ground-truth scientific reference datasets for immediate real computation."""
    comp = assert_comparison_access(db, comparison_id, current_user)
    fixtures = REPO_ROOT / "tests" / "fixtures"
    if not (fixtures / "bulk_rnaseq_reference.csv").exists():
        from scripts.generate_benchmarks import generate_all_reference_datasets
        generate_all_reference_datasets(fixtures)

    specs: Dict[str, List[Dict[str, Any]]] = {
        "bulk_rnaseq": [
            {
                "path": fixtures / "bulk_rnaseq_reference.csv",
                "species": "Homo sapiens",
                "protocol": "Bulk polyA RNA-seq",
                "genome": "GRCh38",
                "modality": "bulk_rnaseq",
            }
        ],
        "scrnaseq": [
            {
                "path": fixtures / "scrnaseq_pbmc_reference.h5ad",
                "species": "Homo sapiens",
                "protocol": "10x Genomics 3' scRNA-seq",
                "genome": "GRCh38",
                "modality": "scrnaseq",
            }
        ],
        "morphology_pair": [
            {
                "path": fixtures / "morphology_control.png",
                "species": "Homo sapiens",
                "protocol": "Fluorescence Microscopy",
                "genome": None,
                "modality": "microscopy_image",
            },
            {
                "path": fixtures / "morphology_treated.png",
                "species": "Homo sapiens",
                "protocol": "Fluorescence Microscopy",
                "genome": None,
                "modality": "microscopy_image",
            },
        ],
        "spatial": [
            {
                "path": fixtures / "spatial_tissue_reference.csv",
                "species": "Homo sapiens",
                "protocol": "Spatial Transcriptomics",
                "genome": "GRCh38",
                "modality": "spatial_transcriptomics",
            }
        ],
        "proteomics": [
            {
                "path": fixtures / "proteomics_reference.csv",
                "species": "Homo sapiens",
                "protocol": "LC-MS/MS Label-Free Proteomics",
                "genome": "UniProt Human",
                "modality": "proteomics",
            }
        ],
    }
    if req.benchmark_key not in specs:
        raise HTTPException(status_code=400, detail=f"Unknown benchmark_key. Choices: {sorted(specs.keys())}")

    attached = []
    for item in specs[req.benchmark_key]:
        p: Path = item["path"]
        ds = ingest_bytes_as_dataset(
            db,
            owner_id=current_user.id,
            organization_id=current_user.organization_id,
            comparison_id=comp.id,
            filename=p.name,
            raw_bytes=p.read_bytes(),
            source_type="benchmark",
            source_name=f"Reference Benchmark ({req.benchmark_key})",
            origin_reference=f"fixture:{p.name}",
            sensitivity=req.sensitivity,
            species=item["species"],
            assay_protocol=item["protocol"],
            reference_genome=item["genome"],
            modality_hint=item["modality"],
        )
        attached.append(ds)
    comp.status = "CLASSIFYING"
    db.commit()
    return {"datasets": [_serialize_dataset(d) for d in attached]}


@app.get("/api/v1/datasets")
def list_datasets(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    q = db.query(Dataset)
    if current_user.role != "sysadmin":
        q = q.filter(Dataset.owner_id == current_user.id)
    rows = q.order_by(Dataset.created_at.desc()).limit(100).all()
    return {"datasets": [_serialize_dataset(d) for d in rows]}


@app.get("/api/v1/datasets/{dataset_id}/download")
def download_raw_dataset(
    dataset_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    ds = assert_dataset_access(db, dataset_id, current_user)
    raw_bytes = get_storage().read_bytes(ds.raw_storage_uri)
    return Response(
        content=raw_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{ds.original_filename}"'},
    )


# ==============================================================================
# Data Optimization & Checkpoint 1
# ==============================================================================


@app.post("/api/v1/comparisons/{comparison_id}/optimize-data")
def optimize_comparison_data(
    comparison_id: str,
    req: Optional[OptimizeDataRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    try:
        res = orchestrator.optimize_datasets(
            db,
            comp,
            user_mapping_overrides=(req.mapping_overrides if req else None),
        )
        db.commit()
        return res
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/comparisons/{comparison_id}/optimization-report")
def get_optimization_report(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    datasets = db.query(Dataset).filter(Dataset.comparison_id == comp.id).all()
    cp1 = (
        db.query(OrchestratorCheckpoint)
        .filter(
            OrchestratorCheckpoint.comparison_id == comp.id,
            OrchestratorCheckpoint.checkpoint_type == "CP1_DATA_OPTIMIZATION",
        )
        .order_by(OrchestratorCheckpoint.created_at.desc())
        .first()
    )
    return {
        "comparison_id": comp.id,
        "checkpoint": {
            "id": cp1.id,
            "status": cp1.status,
            "summary": cp1.summary_for_user,
            "was_overridden": cp1.was_overridden,
        }
        if cp1
        else None,
        "reports": [d.optimization_report_json for d in datasets if d.optimization_report_json],
    }


@app.post("/api/v1/comparisons/{comparison_id}/checkpoints/cp1/resolve")
def resolve_cp1(
    comparison_id: str,
    req: ResolveCheckpoint1Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    res = orchestrator.resolve_checkpoint_1(
        db,
        comp,
        user_id=current_user.id,
        approved=req.approved,
        mapping_overrides=req.mapping_overrides,
        species_updates=req.species_updates,
        comment=req.comment,
    )
    db.commit()
    return res


# ==============================================================================
# Cell Selection & Identification (Checkpoint 2)
# ==============================================================================


@app.post("/api/v1/comparisons/{comparison_id}/identify")
def identify_comparison_targets(
    comparison_id: str,
    req: Optional[IdentifyTargetsRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    try:
        res = orchestrator.identify_targets(
            db,
            comp,
            selection_mode=req.selection_mode if req else None,
            manual_targets=req.manual_targets if req else None,
        )
        db.commit()
        return {
            "comparison_status": res["comparison_status"],
            "checkpoint_id": res["checkpoint_id"],
            "candidates": [_serialize_candidate(c) for c in res["candidates"]],
        }
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/comparisons/{comparison_id}/candidates")
def get_candidates(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    cands = db.query(CellIdentityCandidate).filter(CellIdentityCandidate.comparison_id == comp.id).all()
    return {"candidates": [_serialize_candidate(c) for c in cands]}


@app.post("/api/v1/comparisons/{comparison_id}/confirm-targets")
def confirm_comparison_targets(
    comparison_id: str,
    req: ConfirmTargetsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    res = orchestrator.confirm_targets(
        db,
        comp,
        user_id=current_user.id,
        decisions=req.decisions,
        save_cell_profiles=req.save_cell_profiles,
    )
    db.commit()
    return {
        "comparison_status": res["comparison_status"],
        "targets": [
            {
                "id": t.id,
                "label": t.label,
                "entity_level": t.entity_level,
                "group_column": t.group_column,
                "group_value": t.group_value,
                "cell_profile_id": t.cell_profile_id,
                "confirmed": t.confirmed,
            }
            for t in res["targets"]
        ],
    }


@app.get("/api/v1/cell-profiles")
def list_cell_profiles(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    profiles = (
        db.query(CellProfile)
        .filter(CellProfile.owner_id == current_user.id)
        .order_by(CellProfile.updated_at.desc())
        .limit(50)
        .all()
    )
    return {
        "cell_profiles": [
            {
                "id": p.id,
                "canonical_name": p.canonical_name,
                "entity_level": p.entity_level,
                "ontology_id": p.ontology_id,
                "marker_genes": p.marker_genes_json,
                "provenance_history": p.provenance_history_json,
            }
            for p in profiles
        ]
    }


# ==============================================================================
# Availability, Comparability, Planning (Checkpoint 3) & Execution
# ==============================================================================


@app.get("/api/v1/comparisons/{comparison_id}/availability")
def get_availability(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    rows = db.query(DataAvailabilityRecord).filter(DataAvailabilityRecord.comparison_id == comp.id).all()
    comps = db.query(ComparabilityAssessment).filter(ComparabilityAssessment.comparison_id == comp.id).all()
    return {
        "availability": [
            {"modality": r.modality, "status": r.status, "details": r.details_json} for r in rows
        ],
        "comparability": [
            {
                "analysis_dimension": c.analysis_dimension,
                "classification": c.classification,
                "biological_factors": c.biological_factors_json,
                "technical_factors": c.technical_factors_json,
                "required_adjustments": c.required_adjustments_json,
                "limitations": c.limitations_json,
                "rationale": c.rationale,
            }
            for c in comps
        ],
    }


@app.post("/api/v1/comparisons/{comparison_id}/plan")
def create_comparison_plan(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    try:
        res = orchestrator.generate_plan(db, comp)
        db.commit()
        return {
            "plan_id": res["plan"].id,
            "version": res["plan"].version,
            "status": res["plan"].status,
            "checkpoint_id": res["checkpoint_id"],
            "validation_errors": res["plan"].validation_errors_json,
            "validation_warnings": res["plan"].validation_warnings_json,
            "availability": res["availability"],
            "comparability": res["comparability"],
            "assignments": res["assignments"],
        }
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/comparisons/{comparison_id}/plan")
def get_comparison_plan(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    plan = (
        db.query(ComparisonPlan)
        .filter(ComparisonPlan.comparison_id == comp.id)
        .order_by(ComparisonPlan.version.desc())
        .first()
    )
    if not plan:
        raise HTTPException(status_code=404, detail="No plan generated for this comparison yet.")
    assigns = db.query(PlanSkillAssignment).filter(PlanSkillAssignment.plan_id == plan.id).all()
    return {
        "plan_id": plan.id,
        "version": plan.version,
        "status": plan.status,
        "validation_errors": plan.validation_errors_json,
        "validation_warnings": plan.validation_warnings_json,
        "plan_summary": plan.plan_summary_json,
        "assignments": [
            {
                "skill_name": a.skill_name,
                "selection_status": a.selection_status,
                "selection_rationale": a.selection_rationale,
                "required_data": a.required_data_json,
                "missing_data": a.missing_data_json,
                "scientific_limitations": a.scientific_limitations_json,
                "selected_tools": a.selected_tools_json,
                "compute_requirements": a.compute_requirements_json,
                "execution_environment": a.execution_environment,
                "privacy_requirements": a.privacy_requirements_json,
                "parameters": a.parameters_json,
                "user_enabled": a.user_enabled,
            }
            for a in assigns
        ],
    }


@app.post("/api/v1/comparisons/{comparison_id}/plan/confirm")
def confirm_comparison_plan(
    comparison_id: str,
    req: Optional[ConfirmPlanRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    try:
        res = orchestrator.confirm_plan(
            db,
            comp,
            user_id=current_user.id,
            skill_edits=req.skill_edits if req else None,
        )
        db.commit()
        return res
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/comparisons/{comparison_id}/execute")
def execute_comparison(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    try:
        res = orchestrator.execute_comparison(db, comp)
        db.commit()
        return res
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/v1/comparisons/{comparison_id}/results")
def get_comparison_results(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    rows = db.query(AnalysisResult).filter(AnalysisResult.comparison_id == comp.id).order_by(AnalysisResult.created_at.asc()).all()
    return {
        "comparison_id": comp.id,
        "status": comp.status,
        "results": [
            {
                "id": r.id,
                "skill_name": r.skill_name,
                "skill_version": r.skill_version,
                "evidence_level": r.evidence_level,
                "status": r.status,
                "summary": r.summary_json,
                "tables": r.tables_json,
                "charts": r.charts_json,
                "statistical_assumptions": r.statistical_assumptions_json,
                "limitations": r.limitations_json,
                "reproducibility": r.reproducibility_json,
                "validation_passed": r.validation_passed,
                "validation_notes": r.validation_notes_json,
            }
            for r in rows
        ],
    }


@app.post("/api/v1/comparisons/{comparison_id}/feedback", status_code=201)
def submit_comparison_feedback(
    comparison_id: str,
    req: SubmitFeedbackRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    res = orchestrator.record_user_feedback(
        db,
        comp,
        user_id=current_user.id,
        checkpoint_type=req.checkpoint_type,
        rating=req.rating,
        issue_category=req.issue_category,
        affected_skill=req.affected_skill,
        comment=req.comment,
    )
    db.commit()
    return res


# ==============================================================================
# Reports (Web JSON, HTML, PDF)
# ==============================================================================


@app.get("/api/v1/comparisons/{comparison_id}/report")
def get_comparison_report(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    rpt = (
        db.query(ReportRecord)
        .filter(ReportRecord.comparison_id == comp.id)
        .order_by(ReportRecord.version.desc())
        .first()
    )
    if not rpt:
        raise HTTPException(status_code=404, detail="Report not yet generated for this comparison.")
    return {
        "id": rpt.id,
        "comparison_id": rpt.comparison_id,
        "version": rpt.version,
        "title": rpt.title,
        "reproducibility_hash": rpt.reproducibility_hash,
        "created_at": rpt.created_at.isoformat() if rpt.created_at else None,
        "report": rpt.report_json,
    }


@app.get("/api/v1/comparisons/{comparison_id}/report/pdf")
def download_comparison_report_pdf(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    rpt = (
        db.query(ReportRecord)
        .filter(ReportRecord.comparison_id == comp.id)
        .order_by(ReportRecord.version.desc())
        .first()
    )
    if not rpt or not rpt.pdf_storage_uri:
        raise HTTPException(status_code=404, detail="PDF report unavailable.")
    pdf_bytes = get_storage().read_bytes(rpt.pdf_storage_uri)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="UCCA_Report_{comp.id[:8]}_v{rpt.version}.pdf"'},
    )


@app.get("/api/v1/comparisons/{comparison_id}/report/html")
def download_comparison_report_html(
    comparison_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    comp = assert_comparison_access(db, comparison_id, current_user)
    rpt = (
        db.query(ReportRecord)
        .filter(ReportRecord.comparison_id == comp.id)
        .order_by(ReportRecord.version.desc())
        .first()
    )
    if not rpt or not rpt.html_storage_uri:
        raise HTTPException(status_code=404, detail="HTML report unavailable.")
    html_text = get_storage().read_bytes(rpt.html_storage_uri).decode("utf-8")
    return HTMLResponse(content=html_text)


@app.get("/api/v1/reports")
def list_reports(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    q = db.query(ReportRecord).join(Comparison, ReportRecord.comparison_id == Comparison.id)
    if current_user.role != "sysadmin":
        q = q.filter(Comparison.owner_id == current_user.id)
    rows = q.order_by(ReportRecord.created_at.desc()).limit(50).all()
    return {
        "reports": [
            {
                "id": r.id,
                "comparison_id": r.comparison_id,
                "version": r.version,
                "title": r.title,
                "reproducibility_hash": r.reproducibility_hash,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


# ==============================================================================
# Privacy Settings & 3-Level External API Whitelist
# ==============================================================================


@app.get("/api/v1/privacy/authorizations")
def list_external_authorizations(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    rows = (
        db.query(ExternalAuthorization)
        .filter(ExternalAuthorization.owner_id == current_user.id)
        .order_by(ExternalAuthorization.created_at.desc())
        .all()
    )
    return {
        "authorizations": [
            {
                "id": a.id,
                "comparison_id": a.comparison_id,
                "authorization_level": a.authorization_level,
                "approved_provider": a.approved_provider,
                "service_or_model_id": a.service_or_model_id,
                "allowed_data_categories": a.allowed_data_categories_json,
                "allowed_fields": a.allowed_fields_json,
                "purpose": a.purpose,
                "no_training_verified": a.no_training_verified,
                "zero_retention_verified": a.zero_retention_verified,
                "retention_policy_notes": a.retention_policy_notes,
                "expires_at": a.expires_at.isoformat(),
                "revoked": a.revoked,
            }
            for a in rows
        ]
    }


@app.post("/api/v1/privacy/authorizations", status_code=201)
def create_external_authorization(
    req: CreateAuthorizationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    if req.authorization_level not in ("service", "data", "task"):
        raise HTTPException(status_code=400, detail="authorization_level must be 'service', 'data', or 'task'.")
    auth = ExternalAuthorization(
        owner_id=current_user.id,
        comparison_id=req.comparison_id,
        authorization_level=req.authorization_level,
        approved_provider=req.approved_provider,
        service_or_model_id=req.service_or_model_id,
        allowed_data_categories_json=req.allowed_data_categories,
        allowed_fields_json=req.allowed_fields,
        purpose=req.purpose,
        no_training_verified=req.no_training_verified,
        zero_retention_verified=req.zero_retention_verified,
        retention_policy_notes=req.retention_policy_notes,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=req.expires_in_hours),
    )
    db.add(auth)
    record_audit_event(
        db,
        actor_user_id=current_user.id,
        actor_role=current_user.role,
        action="external_authorization_created",
        resource_type="external_authorization",
        resource_id=f"{req.approved_provider}:{req.authorization_level}",
        outcome="ALLOWED",
    )
    db.commit()
    db.refresh(auth)
    return {"id": auth.id, "authorization_level": auth.authorization_level, "approved_provider": auth.approved_provider}


@app.post("/api/v1/privacy/authorizations/{auth_id}/revoke")
def revoke_external_authorization(
    auth_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_researcher),
):
    auth = db.query(ExternalAuthorization).filter(ExternalAuthorization.id == auth_id, ExternalAuthorization.owner_id == current_user.id).first()
    if not auth:
        raise HTTPException(status_code=404, detail="Authorization not found.")
    auth.revoked = True
    db.commit()
    return {"id": auth.id, "revoked": True}


# ==============================================================================
# Track B: Developer Monitoring, Suggestions, Approval & Rollback (METADATA ONLY)
# ==============================================================================


@app.get("/api/v1/developer/overview")
def developer_overview(
    db: Session = Depends(get_db),
    dev_user: User = Depends(require_developer),
):
    """Strictly Metadata-Only Developer Monitoring Overview (ZERO raw biological files, matrices, or user PII)."""
    metrics = compute_developer_metrics(db)
    recent_events = (
        db.query(DecisionEvent)
        .order_by(DecisionEvent.created_at.desc())
        .limit(40)
        .all()
    )
    recent_feedback = (
        db.query(UserFeedbackRecord)
        .order_by(UserFeedbackRecord.created_at.desc())
        .limit(30)
        .all()
    )
    versions = (
        db.query(ConfigurationVersion)
        .order_by(ConfigurationVersion.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "metrics": metrics,
        "compute_providers": exec_router.get_all_provider_snapshots(),
        "recent_decision_events": [
            {
                "id": e.id,
                "anonymous_task_id": e.anonymous_task_id,
                "stage": e.stage,
                "event_type": e.event_type,
                "selected_skills": e.selected_skills_json,
                "duration_ms": e.duration_ms,
                "error_category": e.error_category,
                "resource_usage": e.resource_usage_json,
                "decision_summary": e.decision_summary,
                "config_version": e.config_version,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in recent_events
        ],
        "sanitized_feedback_stream": [
            {
                "id": f.id,
                "anonymous_task_id": f.anonymous_task_id,
                "checkpoint_type": f.checkpoint_type,
                "rating": f.rating,
                "issue_category": f.issue_category,
                "affected_skill": f.affected_skill,
                "sanitized_comment": f.sanitized_comment,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in recent_feedback
        ],
        "configuration_versions": [
            {
                "id": v.id,
                "version_tag": v.version_tag,
                "component": v.component,
                "git_commit_sha": v.git_commit_sha,
                "is_active": v.is_active,
                "rollback_from_version": v.rollback_from_version,
                "notes": v.notes,
                "created_at": v.created_at.isoformat() if v.created_at else None,
            }
            for v in versions
        ],
    }


@app.post("/api/v1/developer/suggestions/detect")
def trigger_suggestion_detection(
    db: Session = Depends(get_db),
    dev_user: User = Depends(require_developer),
):
    new_sugs = run_issue_detection_and_generate_suggestions(db)
    db.commit()
    return {"generated_count": len(new_sugs), "suggestions": [_serialize_suggestion(s) for s in new_sugs]}


@app.get("/api/v1/developer/suggestions")
def list_developer_suggestions(
    db: Session = Depends(get_db),
    dev_user: User = Depends(require_developer),
):
    rows = db.query(OptimizationSuggestion).order_by(OptimizationSuggestion.created_at.desc()).all()
    return {"suggestions": [_serialize_suggestion(s) for s in rows]}


@app.post("/api/v1/developer/suggestions/{suggestion_id}/review")
def review_suggestion(
    suggestion_id: str,
    req: DeveloperReviewRequest,
    db: Session = Depends(get_db),
    dev_user: User = Depends(require_developer),
):
    sug = db.query(OptimizationSuggestion).filter(OptimizationSuggestion.id == suggestion_id).first()
    if not sug:
        raise HTTPException(status_code=404, detail="Suggestion not found.")
    sug.status = "UNDER_REVIEW"
    sug.reviewed_by_user_id = dev_user.id
    sug.review_comment = req.comment
    db.commit()
    return _serialize_suggestion(sug)


@app.post("/api/v1/developer/suggestions/{suggestion_id}/approve")
def approve_suggestion(
    suggestion_id: str,
    req: DeveloperReviewRequest,
    db: Session = Depends(get_db),
    dev_user: User = Depends(require_developer),
):
    try:
        sug, cfg_ver = approve_and_release_suggestion(
            db,
            suggestion_id=suggestion_id,
            developer_user_id=dev_user.id,
            comment=req.comment,
        )
        db.commit()
        return {
            "suggestion": _serialize_suggestion(sug),
            "released_version": {
                "version_tag": cfg_ver.version_tag,
                "component": cfg_ver.component,
                "is_active": cfg_ver.is_active,
                "notes": cfg_ver.notes,
            },
        }
    except (ValueError, PermissionError) as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/v1/developer/suggestions/{suggestion_id}/reject")
def reject_suggestion(
    suggestion_id: str,
    req: DeveloperReviewRequest,
    db: Session = Depends(get_db),
    dev_user: User = Depends(require_developer),
):
    sug = db.query(OptimizationSuggestion).filter(OptimizationSuggestion.id == suggestion_id).first()
    if not sug:
        raise HTTPException(status_code=404, detail="Suggestion not found.")
    sug.status = "REJECTED"
    sug.reviewed_by_user_id = dev_user.id
    sug.review_comment = req.comment
    record_audit_event(
        db,
        actor_user_id=dev_user.id,
        actor_role=dev_user.role,
        action="config_suggestion_rejected",
        resource_type="optimization_suggestion",
        resource_id=sug.proposal_code,
        outcome="ALLOWED",
        details={"comment": req.comment},
    )
    db.commit()
    return _serialize_suggestion(sug)


@app.post("/api/v1/developer/configurations/rollback")
def rollback_configuration(
    req: RollbackRequest,
    db: Session = Depends(get_db),
    dev_user: User = Depends(require_developer),
):
    try:
        rb = rollback_configuration_version(
            db,
            target_version_tag=req.target_version_tag,
            developer_user_id=dev_user.id,
            reason=req.reason,
        )
        db.commit()
        return {
            "version_tag": rb.version_tag,
            "component": rb.component,
            "rollback_from_version": rb.rollback_from_version,
            "is_active": rb.is_active,
            "notes": rb.notes,
        }
    except (ValueError, PermissionError) as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics(db: Session = Depends(get_db)):
    return render_prometheus_metrics(db)


# ==============================================================================
# Serializers
# ==============================================================================


def _serialize_comparison(c: Comparison) -> Dict[str, Any]:
    return {
        "id": c.id,
        "anonymous_task_id": c.anonymous_task_id,
        "title": c.title,
        "research_objective": c.research_objective,
        "selection_mode": c.selection_mode,
        "execution_env": c.execution_env,
        "status": c.status,
        "current_checkpoint": c.current_checkpoint,
        "config_version": c.config_version,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def _serialize_dataset(d: Dataset) -> Dict[str, Any]:
    return {
        "id": d.id,
        "comparison_id": d.comparison_id,
        "name": d.name,
        "original_filename": d.original_filename,
        "file_format": d.file_format,
        "modality": d.modality,
        "sensitivity": d.sensitivity,
        "species": d.species,
        "assay_protocol": d.assay_protocol,
        "reference_genome": d.reference_genome,
        "normalization_state": d.normalization_state,
        "file_size_bytes": d.file_size_bytes,
        "sha256_digest": d.sha256_digest,
        "qc_status": d.qc_status,
        "schema_summary": d.schema_summary_json,
        "has_optimization_report": d.optimization_report_json is not None,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


def _serialize_candidate(c: CellIdentityCandidate) -> Dict[str, Any]:
    return {
        "id": c.id,
        "dataset_id": c.dataset_id,
        "cluster_or_group_key": c.cluster_or_group_key,
        "proposed_label": c.proposed_label,
        "entity_level": c.entity_level,
        "ontology_id": c.ontology_id,
        "confidence_score": c.confidence_score,
        "evidence": c.evidence_json,
        "alternative_candidates": c.alternative_candidates_json,
        "conflicts_with_user_label": c.conflicts_with_user_label,
        "user_provided_label": c.user_provided_label,
        "status": c.status,
    }


def _serialize_suggestion(s: OptimizationSuggestion) -> Dict[str, Any]:
    return {
        "id": s.id,
        "proposal_code": s.proposal_code,
        "issue_description": s.issue_description,
        "affected_component": s.affected_component,
        "proposed_modification": s.proposed_modification_json,
        "unified_diff": s.unified_diff,
        "rationale": s.rationale,
        "supporting_evidence": s.supporting_evidence_json,
        "expected_impact": s.expected_impact,
        "risks": s.risks,
        "staging_test_results": s.staging_test_results_json,
        "status": s.status,
        "review_comment": s.review_comment,
        "released_version_tag": s.released_version_tag,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }
