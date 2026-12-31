"""Checkpointed Workflow Orchestrator implementing the 13-stage UCCA lifecycle + 4 Human-in-the-Loop Checkpoints."""

from __future__ import annotations

import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml

import anndata as ad
import numpy as np
import pandas as pd
import scanpy as sc
import scipy
from sqlalchemy.orm import Session

from agent.cell_classifier.classifier import identify_candidates_for_dataset
from agent.comparison_planning.engine import (
    AnalysisPlanner,
    ComparabilityAssessor,
    DataAvailabilityAnalyzer,
    PlanValidator,
    TargetResolver,
)
from agent.data_optimization.engine import run_data_optimization_pipeline
from agent.report_generator.generator import build_16_section_report, store_report_artifacts
from backend.database.config import REPO_ROOT
from backend.database.models import (
    AnalysisJob,
    AnalysisResult,
    CellIdentityCandidate,
    CellProfile,
    ComparabilityAssessment,
    Comparison,
    ComparisonPlan,
    ComparisonTarget,
    DataAvailabilityRecord,
    DataSource,
    Dataset,
    DatasetVersion,
    OrchestratorCheckpoint,
    PlanSkillAssignment,
    ReportRecord,
    TargetConfirmation,
    UserFeedbackRecord,
)
from backend.database.storage import get_storage
from backend.privacy_gateway.metadata_filter import sanitize_text_for_developer
from execution_router.router import PrivacyAwareExecutionRouter
from monitoring.decision_logger.logger import emit_decision_event
from monitoring.suggestion_engine.engine import run_issue_detection_and_generate_suggestions
from skills.base import SkillExecutionContext
from skills.registry import get_skill_registry

AGENT_CONFIG_PATH = REPO_ROOT / "configs" / "agent_config.yaml"


def load_agent_config() -> Dict[str, Any]:
    with open(AGENT_CONFIG_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def get_runtime_tool_versions() -> Dict[str, str]:
    from importlib.metadata import version as pkg_version

    return {
        "python": platform.python_version(),
        "numpy": np.__version__,
        "scipy": scipy.__version__,
        "pandas": pd.__version__,
        "anndata": pkg_version("anndata"),
        "scanpy": pkg_version("scanpy"),
    }


class ComparisonOrchestrator:
    """State-machine orchestrator with persistent PostgreSQL checkpoints and non-blocking Track B telemetry."""

    def __init__(self) -> None:
        self.router = PrivacyAwareExecutionRouter()
        self.registry = get_skill_registry()

    def _active_config_version(self) -> str:
        return str(load_agent_config().get("version", "1.0.0"))

    def _set_state(self, db: Session, comp: Comparison, new_state: str, *, checkpoint: Optional[str] = None, summary: str = "") -> None:
        comp.status = new_state
        comp.current_checkpoint = checkpoint
        comp.config_version = self._active_config_version()
        db.flush()
        emit_decision_event(
            db,
            anonymous_task_id=comp.anonymous_task_id,
            stage=new_state,
            event_type="state_transition",
            decision_summary=summary or f"Transitioned comparison to {new_state}",
            config_version=comp.config_version,
        )

    def _upsert_checkpoint(
        self,
        db: Session,
        comp: Comparison,
        *,
        checkpoint_type: str,
        workflow_state: str,
        status: str,
        summary_for_user: str,
        agent_proposal: Dict[str, Any],
    ) -> OrchestratorCheckpoint:
        cp = (
            db.query(OrchestratorCheckpoint)
            .filter(
                OrchestratorCheckpoint.comparison_id == comp.id,
                OrchestratorCheckpoint.checkpoint_type == checkpoint_type,
            )
            .order_by(OrchestratorCheckpoint.created_at.desc())
            .first()
        )
        if cp and cp.status == "AWAITING_REVIEW":
            cp.workflow_state = workflow_state
            cp.status = status
            cp.summary_for_user = summary_for_user
            cp.agent_proposal_json = agent_proposal
        else:
            cp = OrchestratorCheckpoint(
                comparison_id=comp.id,
                checkpoint_type=checkpoint_type,
                workflow_state=workflow_state,
                status=status,
                summary_for_user=summary_for_user,
                agent_proposal_json=agent_proposal,
            )
            db.add(cp)
        db.flush()
        return cp

    def _get_datasets(self, db: Session, comparison_id: str) -> List[Dataset]:
        return db.query(Dataset).filter(Dataset.comparison_id == comparison_id).order_by(Dataset.created_at.asc()).all()

    # ------------------------------------------------------------------
    # Stage 1-2: Optimize & QC datasets + Checkpoint 1
    # ------------------------------------------------------------------
    def optimize_datasets(
        self,
        db: Session,
        comp: Comparison,
        *,
        user_mapping_overrides: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        datasets = self._get_datasets(db, comp.id)
        if not datasets:
            raise ValueError("Attach or upload at least one dataset before running data optimization.")

        cfg = load_agent_config()
        cp1_cfg = cfg.get("orchestrator", {}).get("checkpoint_policies", {}).get("cp1_data_optimization", {})
        conf_thresh = float(cp1_cfg.get("require_confirmation_below_confidence", 0.85))
        storage = get_storage()

        self._set_state(db, comp, "OPTIMIZING_DATA", summary=f"Optimizing {len(datasets)} attached dataset(s)")
        reports = []
        any_needs_confirm = False

        for ds in datasets:
            overrides = (user_mapping_overrides or {}).get(ds.id, {})
            report = run_data_optimization_pipeline(
                dataset_id=ds.id,
                original_filename=ds.original_filename,
                file_format=ds.file_format,
                raw_storage_uri=ds.raw_storage_uri,
                storage=storage,
                modality_hint=ds.modality,
                species_hint=ds.species,
                user_mapping_overrides=overrides,
                confidence_threshold=conf_thresh,
            )
            ds.modality = report["detected_data_type"]
            ds.normalization_state = report["identified_schema"]["normalization_state"]
            ds.schema_summary_json = report["identified_schema"]
            ds.optimization_report_json = report
            ds.qc_status = report["quality_control"]["qc_status"]
            ds.standardized_storage_uri = report["standardized_artifact"]["storage_uri"]

            # Append version 2 standardized artifact record
            existing_v = db.query(DatasetVersion).filter(DatasetVersion.dataset_id == ds.id).count()
            db.add(
                DatasetVersion(
                    dataset_id=ds.id,
                    version_number=existing_v + 1,
                    stage="standardized",
                    storage_uri=report["standardized_artifact"]["storage_uri"],
                    sha256_digest=report["standardized_artifact"]["sha256_digest"],
                    transformations_json=report["applied_standardizations"],
                )
            )
            if report["requires_user_confirmation"]:
                any_needs_confirm = True
            reports.append(report)

        self._set_state(db, comp, "QUALITY_CHECKING", summary="Completed format standardization and QC checks")

        cp_status = "AWAITING_REVIEW" if any_needs_confirm else "AUTO_PASSED"
        cp = self._upsert_checkpoint(
            db,
            comp,
            checkpoint_type="CP1_DATA_OPTIMIZATION",
            workflow_state="QUALITY_CHECKING",
            status=cp_status,
            summary_for_user=(
                "Uncertain semantic mappings or QC warnings detected — please inspect and confirm before cell identification."
                if any_needs_confirm
                else "All datasets passed automated standardization and quality control."
            ),
            agent_proposal={
                "datasets_inspected": len(reports),
                "requires_confirmation": any_needs_confirm,
                "uncertain_mappings_count": sum(len(r["uncertain_mappings"]) for r in reports),
                "warnings_count": sum(len(r["warnings"]) for r in reports),
            },
        )
        if any_needs_confirm:
            self._set_state(
                db,
                comp,
                "NEEDS_USER_INPUT",
                checkpoint="CP1_DATA_OPTIMIZATION",
                summary="Paused at Checkpoint 1 awaiting user confirmation of optimization report.",
            )

        emit_decision_event(
            db,
            anonymous_task_id=comp.anonymous_task_id,
            stage="OPTIMIZING_DATA",
            event_type="optimization_completed",
            decision_summary=f"Optimized {len(reports)} datasets; CP1 status={cp_status}",
            tool_versions=get_runtime_tool_versions(),
            evidence_refs=[f"modality:{r['detected_data_type']}" for r in reports],
            config_version=comp.config_version,
        )
        db.flush()
        return {"comparison_status": comp.status, "checkpoint_id": cp.id, "checkpoint_status": cp.status, "reports": reports}

    def resolve_checkpoint_1(
        self,
        db: Session,
        comp: Comparison,
        *,
        user_id: str,
        approved: bool,
        mapping_overrides: Optional[Dict[str, Dict[str, str]]] = None,
        species_updates: Optional[Dict[str, str]] = None,
        comment: str = "",
    ) -> Dict[str, Any]:
        """Resume workflow from Checkpoint 1 without restarting ingestion."""
        datasets = self._get_datasets(db, comp.id)
        was_overridden = bool(mapping_overrides or species_updates)

        if species_updates:
            for ds in datasets:
                if ds.id in species_updates and species_updates[ds.id]:
                    ds.species = species_updates[ds.id]

        if mapping_overrides:
            # Re-apply standardization with user-confirmed mappings
            self.optimize_datasets(db, comp, user_mapping_overrides=mapping_overrides)

        cp = (
            db.query(OrchestratorCheckpoint)
            .filter(
                OrchestratorCheckpoint.comparison_id == comp.id,
                OrchestratorCheckpoint.checkpoint_type == "CP1_DATA_OPTIMIZATION",
            )
            .order_by(OrchestratorCheckpoint.created_at.desc())
            .first()
        )
        if cp:
            cp.status = "MODIFIED" if (approved and was_overridden) else ("APPROVED" if approved else "REJECTED")
            cp.was_overridden = was_overridden or (not approved)
            cp.resolved_by_user_id = user_id
            cp.resolved_at = datetime.now(timezone.utc)
            cp.user_resolution_json = {"approved": approved, "mapping_overrides": mapping_overrides or {}, "species_updates": species_updates or {}, "comment": comment}

        if approved:
            self._set_state(db, comp, "QUALITY_CHECKING", checkpoint=None, summary="Checkpoint 1 resolved; ready for target identification.")
        else:
            self._set_state(db, comp, "CANCELLED", checkpoint=None, summary="User rejected optimization at Checkpoint 1.")

        emit_decision_event(
            db,
            anonymous_task_id=comp.anonymous_task_id,
            stage="CP1_DATA_OPTIMIZATION",
            event_type="checkpoint_resolved",
            decision_summary=f"CP1 resolved approved={approved}, overridden={was_overridden}",
            config_version=comp.config_version,
        )
        db.flush()
        return {"comparison_status": comp.status, "checkpoint_status": cp.status if cp else "APPROVED"}

    # ------------------------------------------------------------------
    # Stage 3: Flexible Hybrid Cell Identification + Checkpoint 2
    # ------------------------------------------------------------------
    def identify_targets(
        self,
        db: Session,
        comp: Comparison,
        *,
        selection_mode: Optional[str] = None,
        manual_targets: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        mode = selection_mode or comp.selection_mode or "hybrid"
        comp.selection_mode = mode
        datasets = self._get_datasets(db, comp.id)
        if not datasets:
            raise ValueError("Upload or link at least one dataset before identifying comparison targets.")

        self._set_state(db, comp, "IDENTIFYING_TARGETS", summary=f"Running {mode} cell/target identification")
        storage = get_storage()

        # Clear previous pending candidates
        db.query(CellIdentityCandidate).filter(CellIdentityCandidate.comparison_id == comp.id).delete()

        created_candidates: List[CellIdentityCandidate] = []
        if mode == "manual" and manual_targets:
            for mt in manual_targets:
                cand = CellIdentityCandidate(
                    comparison_id=comp.id,
                    dataset_id=mt.get("dataset_id") or datasets[0].id,
                    cluster_or_group_key=mt.get("group_value") or mt["label"],
                    proposed_label=mt["label"],
                    entity_level=mt.get("entity_level", "experimental_group"),
                    ontology_id=mt.get("ontology_id"),
                    confidence_score=1.0,
                    evidence_json={"method": "manual_user_specification", "evidence_level": "DIRECT_OBSERVATION"},
                    alternative_candidates_json=[],
                    conflicts_with_user_label=False,
                    user_provided_label=mt["label"],
                    status="PENDING",
                )
                db.add(cand)
                created_candidates.append(cand)
        else:
            for ds in datasets:
                uri = ds.standardized_storage_uri or ds.raw_storage_uri
                # For microscopy/manifest json, point classifier to raw file
                if uri.endswith(".json") and ds.file_format.startswith("image_"):
                    uri = ds.raw_storage_uri
                path = storage.resolve_local_path(uri)
                found = identify_candidates_for_dataset(
                    dataset_id=ds.id,
                    dataset_name=ds.name,
                    modality=ds.modality,
                    file_path=path,
                    file_format=ds.file_format,
                    manual_targets=manual_targets if mode == "hybrid" else None,
                )
                for item in found:
                    cand = CellIdentityCandidate(
                        comparison_id=comp.id,
                        dataset_id=ds.id,
                        cluster_or_group_key=item["cluster_or_group_key"],
                        proposed_label=item["proposed_label"],
                        entity_level=item["entity_level"],
                        ontology_id=item.get("ontology_id"),
                        confidence_score=float(item["confidence_score"]),
                        evidence_json={
                            **item.get("evidence", {}),
                            "group_column": item.get("group_column"),
                            "group_value": item.get("group_value"),
                        },
                        alternative_candidates_json=item.get("alternative_candidates", []),
                        conflicts_with_user_label=bool(item.get("conflicts_with_user_label", False)),
                        user_provided_label=item.get("user_provided_label"),
                        status="PENDING",
                    )
                    db.add(cand)
                    created_candidates.append(cand)

        db.flush()
        conflicts = sum(1 for c in created_candidates if c.conflicts_with_user_label)
        cp = self._upsert_checkpoint(
            db,
            comp,
            checkpoint_type="CP2_CELL_IDENTITY",
            workflow_state="IDENTIFYING_TARGETS",
            status="AWAITING_REVIEW",
            summary_for_user=(
                f"Identified {len(created_candidates)} candidate target(s)"
                + (f" ({conflicts} label conflict(s) with user input!)." if conflicts else ".")
                + " Please confirm, reject, select alternatives, or mark as Unknown."
            ),
            agent_proposal={
                "selection_mode": mode,
                "candidate_count": len(created_candidates),
                "conflict_count": conflicts,
            },
        )
        self._set_state(
            db,
            comp,
            "NEEDS_USER_INPUT",
            checkpoint="CP2_CELL_IDENTITY",
            summary=f"Paused at Checkpoint 2 with {len(created_candidates)} cell identity candidates ({conflicts} conflicts).",
        )
        db.flush()
        return {"comparison_status": comp.status, "checkpoint_id": cp.id, "candidates": created_candidates}

    def confirm_targets(
        self,
        db: Session,
        comp: Comparison,
        *,
        user_id: str,
        decisions: List[Dict[str, Any]],
        save_cell_profiles: bool = True,
    ) -> Dict[str, Any]:
        """Apply user decisions (confirm/reject/select_alternative/mark_unknown) and resolve Checkpoint 2."""
        # Clear prior targets to replace with confirmed set
        db.query(ComparisonTarget).filter(ComparisonTarget.comparison_id == comp.id).delete()
        confirmed_targets: List[ComparisonTarget] = []
        any_override = False

        for dec in decisions:
            action = dec.get("action", "confirm")
            cand_id = dec.get("candidate_id")
            cand = db.query(CellIdentityCandidate).filter(CellIdentityCandidate.id == cand_id).first() if cand_id else None

            if action == "reject":
                if cand:
                    cand.status = "REJECTED"
                any_override = True
                db.add(
                    TargetConfirmation(
                        comparison_id=comp.id,
                        candidate_id=cand.id if cand else None,
                        confirmed_by_user_id=user_id,
                        action="reject",
                        selected_label=dec.get("selected_label") or (cand.proposed_label if cand else "rejected"),
                        rationale=dec.get("rationale"),
                    )
                )
                continue

            if action == "mark_unknown":
                selected_label = dec.get("selected_label") or f"Unknown ({cand.cluster_or_group_key if cand else 'target'})"
                if cand:
                    cand.status = "UNKNOWN"
                any_override = True
            elif action == "select_alternative":
                selected_label = dec.get("selected_label") or (cand.proposed_label if cand else "Alternative")
                if cand:
                    cand.status = "ALTERNATIVE_SELECTED"
                any_override = True
            else:
                selected_label = dec.get("selected_label") or (cand.proposed_label if cand else "Target")
                if cand:
                    cand.status = "CONFIRMED"
                    if selected_label != cand.proposed_label:
                        any_override = True

            entity_level = dec.get("entity_level") or (cand.entity_level if cand else "experimental_group")
            group_col = dec.get("group_column") or (cand.evidence_json.get("group_column") if cand else None)
            group_val = dec.get("group_value") or (cand.evidence_json.get("group_value") if cand else selected_label)
            dataset_id = dec.get("dataset_id") or (cand.dataset_id if cand else None)

            profile_id = None
            if save_cell_profiles:
                markers = [m["gene"] for m in (cand.evidence_json.get("matched_markers", []) if cand else []) if isinstance(m, dict)]
                prof = CellProfile(
                    owner_id=user_id,
                    canonical_name=selected_label,
                    entity_level=entity_level,
                    ontology_id=dec.get("ontology_id") or (cand.ontology_id if cand else None),
                    marker_genes_json=markers,
                    provenance_history_json=[
                        {
                            "comparison_id": comp.id,
                            "action": action,
                            "confirmed_at": datetime.now(timezone.utc).isoformat(),
                            "rationale": dec.get("rationale", ""),
                        }
                    ],
                )
                db.add(prof)
                db.flush()
                profile_id = prof.id

            target = ComparisonTarget(
                comparison_id=comp.id,
                cell_profile_id=profile_id,
                dataset_id=dataset_id,
                label=selected_label,
                entity_level=entity_level,
                selection_source=comp.selection_mode,
                group_column=group_col,
                group_value=group_val,
                biological_metadata_json=dec.get("biological_metadata", {}),
                confirmed=True,
            )
            db.add(target)
            db.flush()
            confirmed_targets.append(target)

            db.add(
                TargetConfirmation(
                    comparison_id=comp.id,
                    candidate_id=cand.id if cand else None,
                    target_id=target.id,
                    confirmed_by_user_id=user_id,
                    action=action,
                    selected_label=selected_label,
                    rationale=dec.get("rationale"),
                )
            )

        cp = (
            db.query(OrchestratorCheckpoint)
            .filter(
                OrchestratorCheckpoint.comparison_id == comp.id,
                OrchestratorCheckpoint.checkpoint_type == "CP2_CELL_IDENTITY",
            )
            .order_by(OrchestratorCheckpoint.created_at.desc())
            .first()
        )
        if cp:
            cp.status = "MODIFIED" if any_override else "APPROVED"
            cp.was_overridden = any_override
            cp.resolved_by_user_id = user_id
            cp.resolved_at = datetime.now(timezone.utc)
            cp.user_resolution_json = {"confirmed_count": len(confirmed_targets), "overridden": any_override}

        self._set_state(
            db,
            comp,
            "PLANNING",
            checkpoint=None,
            summary=f"Checkpoint 2 resolved: {len(confirmed_targets)} confirmed targets (overridden={any_override}).",
        )
        emit_decision_event(
            db,
            anonymous_task_id=comp.anonymous_task_id,
            stage="CP2_CELL_IDENTITY",
            event_type="checkpoint_resolved",
            decision_summary=f"Confirmed {len(confirmed_targets)} targets; overridden={any_override}",
            config_version=comp.config_version,
        )
        db.flush()
        return {"comparison_status": comp.status, "targets": confirmed_targets}

    # ------------------------------------------------------------------
    # Stage 4: Availability, Comparability & Comparison Plan + Checkpoint 3
    # ------------------------------------------------------------------
    def generate_plan(self, db: Session, comp: Comparison) -> Dict[str, Any]:
        datasets = self._get_datasets(db, comp.id)
        targets = db.query(ComparisonTarget).filter(ComparisonTarget.comparison_id == comp.id, ComparisonTarget.confirmed == True).all()  # noqa: E712

        ds_dicts = [
            {
                "id": d.id,
                "name": d.name,
                "modality": d.modality,
                "qc_status": d.qc_status,
                "species": d.species,
                "assay_protocol": d.assay_protocol,
                "reference_genome": d.reference_genome,
                "normalization_state": d.normalization_state,
                "sensitivity": d.sensitivity,
                "schema_summary": d.schema_summary_json or {},
            }
            for d in datasets
        ]
        tgt_dicts = [
            {
                "id": t.id,
                "label": t.label,
                "entity_level": t.entity_level,
                "group_column": t.group_column,
                "group_value": t.group_value,
                "biological_metadata": t.biological_metadata_json or {},
            }
            for t in targets
        ]

        self._set_state(db, comp, "PLANNING", summary="Evaluating target resolution, data availability, and 13-factor comparability")
        resolved = TargetResolver.resolve(tgt_dicts, max_targets_limit=comp.max_targets_limit)
        avail = DataAvailabilityAnalyzer.analyze(ds_dicts, tgt_dicts)
        comp_assess = ComparabilityAssessor.assess(ds_dicts, tgt_dicts, avail)

        # Persist availability & comparability records
        db.query(DataAvailabilityRecord).filter(DataAvailabilityRecord.comparison_id == comp.id).delete()
        for r in avail:
            db.add(
                DataAvailabilityRecord(
                    comparison_id=comp.id,
                    modality=r["modality"],
                    status=r["status"],
                    details_json=r["details"],
                )
            )
        db.query(ComparabilityAssessment).filter(ComparabilityAssessment.comparison_id == comp.id).delete()
        for c in comp_assess:
            db.add(
                ComparabilityAssessment(
                    comparison_id=comp.id,
                    analysis_dimension=c["analysis_dimension"],
                    classification=c["classification"],
                    biological_factors_json=c["biological_factors"],
                    technical_factors_json=c["technical_factors"],
                    required_adjustments_json=c["required_adjustments"],
                    limitations_json=c["limitations"],
                    rationale=c["rationale"],
                )
            )

        plan_dict = AnalysisPlanner.build_plan(
            research_objective=comp.research_objective,
            datasets=ds_dicts,
            targets=tgt_dicts,
            availability_records=avail,
            comparability_assessments=comp_assess,
            execution_env=comp.execution_env,
            skill_manifests=self.registry.list_manifests(),
        )
        self._set_state(db, comp, "VALIDATING_PLAN", summary="Validating generated analysis plan against scientific & privacy invariants")
        valid, val_errors, val_warnings, assignments = PlanValidator.validate(plan_dict)

        ver = db.query(ComparisonPlan).filter(ComparisonPlan.comparison_id == comp.id).count() + 1
        plan_rec = ComparisonPlan(
            comparison_id=comp.id,
            version=ver,
            status="VALIDATED" if valid else "DRAFT",
            validation_errors_json=val_errors,
            validation_warnings_json=val_warnings,
            plan_summary_json={
                "target_resolution": resolved,
                "availability": avail,
                "comparability": comp_assess,
            },
        )
        db.add(plan_rec)
        db.flush()

        for a in assignments:
            db.add(
                PlanSkillAssignment(
                    plan_id=plan_rec.id,
                    skill_name=a["skill_name"],
                    selection_status=a["selection_status"],
                    selection_rationale=a["selection_rationale"],
                    required_data_json=a["required_data"],
                    missing_data_json=a["missing_data"],
                    scientific_limitations_json=a["scientific_limitations"],
                    selected_tools_json=a["selected_tools"],
                    compute_requirements_json=a["compute_requirements"],
                    execution_environment=a["execution_environment"],
                    privacy_requirements_json=a["privacy_requirements"],
                    parameters_json=a["parameters"],
                    user_enabled=a["user_enabled"],
                )
            )

        selected_names = [a["skill_name"] for a in assignments if a["user_enabled"]]
        cp = self._upsert_checkpoint(
            db,
            comp,
            checkpoint_type="CP3_COMPARISON_PLAN",
            workflow_state="VALIDATING_PLAN",
            status="AWAITING_REVIEW",
            summary_for_user=(
                f"Comparison Plan v{ver} ready: {len(selected_names)} skill(s) selected ({', '.join(selected_names) or 'none'}). "
                "Review comparability, privacy, and optional skills before execution."
            ),
            agent_proposal={"plan_id": plan_rec.id, "selected_skills": selected_names, "warnings": val_warnings},
        )
        self._set_state(
            db,
            comp,
            "NEEDS_USER_INPUT",
            checkpoint="CP3_COMPARISON_PLAN",
            summary=f"Paused at Checkpoint 3 awaiting explicit user approval of Plan v{ver}.",
        )
        emit_decision_event(
            db,
            anonymous_task_id=comp.anonymous_task_id,
            stage="PLANNING",
            event_type="plan_generated",
            selected_skills=selected_names,
            decision_summary=f"Generated Plan v{ver} with {len(selected_names)} enabled skills",
            config_version=comp.config_version,
        )
        db.flush()
        return {
            "plan": plan_rec,
            "assignments": assignments,
            "availability": avail,
            "comparability": comp_assess,
            "checkpoint_id": cp.id,
        }

    def confirm_plan(
        self,
        db: Session,
        comp: Comparison,
        *,
        user_id: str,
        skill_edits: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        plan_rec = (
            db.query(ComparisonPlan)
            .filter(ComparisonPlan.comparison_id == comp.id)
            .order_by(ComparisonPlan.version.desc())
            .first()
        )
        if not plan_rec:
            raise ValueError("No comparison plan found. Generate a plan first.")

        db_assignments = db.query(PlanSkillAssignment).filter(PlanSkillAssignment.plan_id == plan_rec.id).all()
        plan_dict = {
            "assignments": [
                {
                    "id": a.id,
                    "skill_name": a.skill_name,
                    "selection_status": a.selection_status,
                    "selection_rationale": a.selection_rationale,
                    "user_enabled": a.user_enabled,
                    "parameters": a.parameters_json or {},
                }
                for a in db_assignments
            ]
        }
        valid, errors, warnings, validated_assignments = PlanValidator.validate(plan_dict, user_edits=skill_edits)
        if not valid:
            raise ValueError("Plan validation rejected illegal override: " + " | ".join(errors))

        was_overridden = False
        val_map = {a["skill_name"]: a for a in validated_assignments}
        for a in db_assignments:
            v = val_map[a.skill_name]
            if a.user_enabled != v["user_enabled"] or (a.parameters_json or {}) != v["parameters"]:
                was_overridden = True
            a.user_enabled = v["user_enabled"]
            a.selection_status = v["selection_status"]
            a.parameters_json = v["parameters"]

        plan_rec.status = "CONFIRMED"
        plan_rec.validation_warnings_json = warnings
        plan_rec.confirmed_by_user_id = user_id
        plan_rec.confirmed_at = datetime.now(timezone.utc)

        cp = (
            db.query(OrchestratorCheckpoint)
            .filter(
                OrchestratorCheckpoint.comparison_id == comp.id,
                OrchestratorCheckpoint.checkpoint_type == "CP3_COMPARISON_PLAN",
            )
            .order_by(OrchestratorCheckpoint.created_at.desc())
            .first()
        )
        if cp:
            cp.status = "MODIFIED" if was_overridden else "APPROVED"
            cp.was_overridden = was_overridden
            cp.resolved_by_user_id = user_id
            cp.resolved_at = datetime.now(timezone.utc)
            cp.user_resolution_json = {"skill_edits": skill_edits or [], "overridden": was_overridden}

        self._set_state(
            db,
            comp,
            "VALIDATING_PLAN",
            checkpoint=None,
            summary=f"Checkpoint 3 resolved: Plan v{plan_rec.version} confirmed (overridden={was_overridden}).",
        )
        emit_decision_event(
            db,
            anonymous_task_id=comp.anonymous_task_id,
            stage="CP3_COMPARISON_PLAN",
            event_type="checkpoint_resolved",
            selected_skills=[a.skill_name for a in db_assignments if a.user_enabled],
            decision_summary=f"Plan v{plan_rec.version} confirmed; overridden={was_overridden}",
            config_version=comp.config_version,
        )
        db.flush()
        return {"plan_id": plan_rec.id, "status": plan_rec.status, "warnings": warnings}

    # ------------------------------------------------------------------
    # Stage 5: Execute Scientific Skills, Validate Results & Generate 16-Section Report
    # ------------------------------------------------------------------
    def execute_comparison(self, db: Session, comp: Comparison) -> Dict[str, Any]:
        plan_rec = (
            db.query(ComparisonPlan)
            .filter(ComparisonPlan.comparison_id == comp.id, ComparisonPlan.status == "CONFIRMED")
            .order_by(ComparisonPlan.version.desc())
            .first()
        )
        if not plan_rec:
            raise ValueError("Comparison plan must be explicitly confirmed at Checkpoint 3 before execution.")

        datasets = self._get_datasets(db, comp.id)
        targets = db.query(ComparisonTarget).filter(ComparisonTarget.comparison_id == comp.id, ComparisonTarget.confirmed == True).all()  # noqa: E712
        assignments = (
            db.query(PlanSkillAssignment)
            .filter(PlanSkillAssignment.plan_id == plan_rec.id, PlanSkillAssignment.user_enabled == True)  # noqa: E712
            .all()
        )
        # Ensure gene_expression / protein_analysis execute before downstream pathway/metabolism/cell_function/literature
        priority_order = {
            "gene_expression": 1,
            "morphology": 2,
            "protein_analysis": 3,
            "spatial_analysis": 4,
            "pathway_analysis": 5,
            "metabolism": 6,
            "cell_function": 7,
            "literature_retrieval": 8,
        }
        assignments.sort(key=lambda a: priority_order.get(a.skill_name, 50))

        storage = get_storage()
        ds_payloads = []
        for d in datasets:
            uri = d.standardized_storage_uri or d.raw_storage_uri
            if uri.endswith(".json") and d.file_format.startswith("image_"):
                uri = d.raw_storage_uri
            resolved_path = storage.resolve_local_path(uri)
            src = db.query(DataSource).filter(DataSource.id == d.data_source_id).first() if d.data_source_id else None
            ds_payloads.append(
                {
                    "id": d.id,
                    "name": d.name,
                    "file_format": d.file_format,
                    "modality": d.modality,
                    "species": d.species,
                    "normalization_state": d.normalization_state,
                    "sensitivity": d.sensitivity,
                    "sha256_digest": d.sha256_digest,
                    "resolved_path": str(resolved_path),
                    "schema_summary": d.schema_summary_json or {},
                    "optimization_report": d.optimization_report_json or {},
                    "qc_status": d.qc_status,
                    "source_type": src.source_type if src else "upload",
                    "source_name": src.source_name if src else "Upload",
                }
            )

        tgt_payloads = [
            {
                "id": t.id,
                "label": t.label,
                "entity_level": t.entity_level,
                "group_column": t.group_column,
                "group_value": t.group_value,
            }
            for t in targets
        ]

        sens_order = {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2, "RESTRICTED_CLINICAL": 3}
        max_sens = max([d["sensitivity"] for d in ds_payloads] or ["INTERNAL"], key=lambda s: sens_order.get(s, 1))

        self._set_state(db, comp, "EXECUTING", summary=f"Executing {len(assignments)} approved scientific skill(s)")

        prior_results: Dict[str, Dict[str, Any]] = {}
        saved_results: List[AnalysisResult] = []
        any_failed = False
        any_succeeded = False

        for assign in assignments:
            skill = self.registry.get(assign.skill_name)
            job = AnalysisJob(
                comparison_id=comp.id,
                plan_id=plan_rec.id,
                skill_name=assign.skill_name,
                execution_environment=assign.execution_environment,
                status="RUNNING",
                started_at=datetime.now(timezone.utc),
            )
            db.add(job)
            db.flush()

            ctx = SkillExecutionContext(
                comparison_id=comp.id,
                research_objective=comp.research_objective,
                targets=tgt_payloads,
                datasets=ds_payloads,
                parameters=assign.parameters_json or {},
                prior_results=prior_results,
            )

            decision, job_res = self.router.execute_skill(
                db,
                owner_id=comp.owner_id,
                skill=skill,
                ctx=ctx,
                requested_env=comp.execution_env,
                dataset_max_sensitivity=max_sens,
                compute_requirements=assign.compute_requirements_json or {},
            )

            job.compute_provider = job_res.provider_name
            job.duration_ms = job_res.duration_ms
            job.resource_usage_json = job_res.resource_usage
            job.estimated_cost_usd = job_res.estimated_cost_usd
            job.completed_at = datetime.now(timezone.utc)

            if job_res.success and job_res.output is not None:
                out = job_res.output
                job.status = "COMPLETED" if out.status == "SUCCESS" else ("SKIPPED" if out.status == "UNAVAILABLE" else "FAILED")
                if out.status == "SUCCESS":
                    any_succeeded = True
                elif out.status == "FAILED":
                    any_failed = True
                    job.error_category = "SKILL_EXECUTION_FAILED"
                    job.error_message = str(out.summary.get("error", ""))
                res_row = AnalysisResult(
                    comparison_id=comp.id,
                    job_id=job.id,
                    skill_name=out.skill_name,
                    skill_version=out.skill_version,
                    evidence_level=out.evidence_level,
                    status=out.status,
                    summary_json=out.summary,
                    tables_json=out.tables,
                    charts_json=out.charts,
                    statistical_assumptions_json=out.statistical_assumptions,
                    limitations_json=out.limitations,
                    reproducibility_json=out.reproducibility,
                    validation_passed=out.validation_passed,
                    validation_notes_json=out.validation_notes,
                )
                db.add(res_row)
                db.flush()
                saved_results.append(res_row)
                prior_results[out.skill_name] = {
                    "status": out.status,
                    "summary": out.summary,
                    "tables": out.tables,
                    "evidence_level": out.evidence_level,
                }
            else:
                job.status = "SKIPPED" if job_res.error_category == "PRIVACY_OR_COMPUTE_BLOCKED" else "FAILED"
                job.error_category = job_res.error_category
                job.error_message = job_res.error_message
                if job.status == "FAILED":
                    any_failed = True
                if job_res.output is not None:
                    out = job_res.output
                    res_row = AnalysisResult(
                        comparison_id=comp.id,
                        job_id=job.id,
                        skill_name=out.skill_name,
                        skill_version=out.skill_version,
                        evidence_level=out.evidence_level,
                        status=out.status,
                        summary_json=out.summary,
                        tables_json=out.tables,
                        charts_json=out.charts,
                        statistical_assumptions_json=out.statistical_assumptions,
                        limitations_json=out.limitations,
                        reproducibility_json=out.reproducibility,
                        validation_passed=out.validation_passed,
                        validation_notes_json=out.validation_notes,
                    )
                    db.add(res_row)
                    saved_results.append(res_row)

            emit_decision_event(
                db,
                anonymous_task_id=comp.anonymous_task_id,
                stage="EXECUTING",
                event_type="skill_executed",
                selected_skills=[assign.skill_name],
                tool_versions=get_runtime_tool_versions(),
                duration_ms=job.duration_ms,
                error_category=job.error_category,
                resource_usage=job.resource_usage_json,
                decision_summary=f"Skill '{assign.skill_name}' finished with status={job.status} via {job.compute_provider}",
                config_version=comp.config_version,
            )

        self._set_state(db, comp, "VALIDATING_RESULTS", summary="Validating scientific outputs and statistical bounds")
        self._set_state(db, comp, "INTERPRETING", summary="Separating observations, statistics, annotations, literature, and hypotheses")
        self._set_state(db, comp, "GENERATING_REPORT", summary="Generating 16-section reproducible Web/HTML/PDF report")

        comp_assess_rows = db.query(ComparabilityAssessment).filter(ComparabilityAssessment.comparison_id == comp.id).all()
        all_plan_assignments = db.query(PlanSkillAssignment).filter(PlanSkillAssignment.plan_id == plan_rec.id).all()
        cp_rows = db.query(OrchestratorCheckpoint).filter(OrchestratorCheckpoint.comparison_id == comp.id).all()

        report_json = build_16_section_report(
            comparison={
                "id": comp.id,
                "anonymous_task_id": comp.anonymous_task_id,
                "title": comp.title,
                "research_objective": comp.research_objective,
                "selection_mode": comp.selection_mode,
                "config_version": comp.config_version,
            },
            targets=tgt_payloads,
            datasets=ds_payloads,
            comparability=[
                {
                    "analysis_dimension": c.analysis_dimension,
                    "classification": c.classification,
                    "biological_factors": c.biological_factors_json,
                    "technical_factors": c.technical_factors_json,
                    "required_adjustments": c.required_adjustments_json,
                    "limitations": c.limitations_json,
                    "rationale": c.rationale,
                }
                for c in comp_assess_rows
            ],
            plan_assignments=[
                {
                    "skill_name": a.skill_name,
                    "selection_status": a.selection_status,
                    "selection_rationale": a.selection_rationale,
                    "execution_environment": a.execution_environment,
                    "parameters": a.parameters_json,
                    "user_enabled": a.user_enabled,
                }
                for a in all_plan_assignments
            ],
            results=[
                {
                    "skill_name": r.skill_name,
                    "skill_version": r.skill_version,
                    "evidence_level": r.evidence_level,
                    "status": r.status,
                    "summary": r.summary_json,
                    "tables": r.tables_json,
                    "charts": r.charts_json,
                    "statistical_assumptions": r.statistical_assumptions_json,
                    "limitations": r.limitations_json,
                    "validation_passed": r.validation_passed,
                }
                for r in saved_results
            ],
            checkpoints=[
                {
                    "checkpoint_type": cp.checkpoint_type,
                    "status": cp.status,
                    "was_overridden": cp.was_overridden,
                }
                for cp in cp_rows
            ],
            tool_versions=get_runtime_tool_versions(),
        )

        rpt_ver = db.query(ReportRecord).filter(ReportRecord.comparison_id == comp.id).count() + 1
        artifacts = store_report_artifacts(comparison_id=comp.id, version=rpt_ver, report=report_json, storage=storage)
        report_rec = ReportRecord(
            comparison_id=comp.id,
            version=rpt_ver,
            title=f"{comp.title} — Report v{rpt_ver}",
            report_json=report_json,
            html_storage_uri=artifacts["html_uri"],
            pdf_storage_uri=artifacts["pdf_uri"],
            reproducibility_hash=artifacts["reproducibility_hash"],
        )
        db.add(report_rec)

        # Register Checkpoint 4 (optional post-run result validation & feedback hook)
        self._upsert_checkpoint(
            db,
            comp,
            checkpoint_type="CP4_RESULT_FEEDBACK",
            workflow_state="VALIDATING_RESULTS",
            status="AWAITING_REVIEW",
            summary_for_user="Analysis complete! Review scientific findings and submit feedback to help developers optimize UCCA.",
            agent_proposal={"report_version": rpt_ver, "skills_completed": sum(1 for r in saved_results if r.status == "SUCCESS")},
        )

        final_state = "FAILED" if (any_failed and not any_succeeded) else ("PARTIALLY_COMPLETED" if any_failed else "COMPLETED")
        self._set_state(db, comp, final_state, checkpoint="CP4_RESULT_FEEDBACK", summary=f"Workflow finished with status={final_state}")

        # Trigger non-blocking Track B issue detection
        try:
            run_issue_detection_and_generate_suggestions(db)
        except Exception:
            pass

        db.flush()
        return {
            "comparison_status": final_state,
            "report_id": report_rec.id,
            "results_count": len(saved_results),
        }

    def record_user_feedback(
        self,
        db: Session,
        comp: Comparison,
        *,
        user_id: str,
        checkpoint_type: str,
        rating: int,
        issue_category: str = "none",
        affected_skill: Optional[str] = None,
        comment: str = "",
    ) -> Dict[str, Any]:
        """Record researcher feedback (privacy-sanitized) and trigger Track B optimization detection."""
        safe_comment = sanitize_text_for_developer(comment)
        fb = UserFeedbackRecord(
            comparison_id=comp.id,
            anonymous_task_id=comp.anonymous_task_id,
            checkpoint_type=checkpoint_type,
            user_id=user_id,
            rating=max(1, min(5, int(rating))),
            issue_category=issue_category,
            affected_skill=affected_skill,
            sanitized_comment=safe_comment,
        )
        db.add(fb)

        cp = (
            db.query(OrchestratorCheckpoint)
            .filter(
                OrchestratorCheckpoint.comparison_id == comp.id,
                OrchestratorCheckpoint.checkpoint_type == checkpoint_type,
            )
            .order_by(OrchestratorCheckpoint.created_at.desc())
            .first()
        )
        if cp and cp.status == "AWAITING_REVIEW":
            cp.status = "APPROVED" if rating >= 4 else "MODIFIED"
            cp.was_overridden = rating < 4 or issue_category != "none"
            cp.resolved_by_user_id = user_id
            cp.resolved_at = datetime.now(timezone.utc)
            cp.user_resolution_json = {"rating": fb.rating, "issue_category": issue_category}

        emit_decision_event(
            db,
            anonymous_task_id=comp.anonymous_task_id,
            stage=checkpoint_type,
            event_type="user_feedback_submitted",
            selected_skills=[affected_skill] if affected_skill else [],
            decision_summary=f"Researcher submitted rating={fb.rating}/5, category={issue_category}",
            config_version=comp.config_version,
        )
        db.flush()
        new_suggestions = run_issue_detection_and_generate_suggestions(db)
        return {
            "feedback_id": fb.id,
            "sanitized_comment": safe_comment,
            "new_developer_suggestions_generated": len(new_suggestions),
        }
