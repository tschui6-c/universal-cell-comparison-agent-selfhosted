"""Configuration-Level Optimization Suggestion Engine & Git-Backed Version Manager with Rollback.

HARD SECURITY INVARIANT:
- Suggestions may ONLY target agent_config, skill_routing_rules, or semantic_mappings.
- Security, privacy, access control, authentication, and external whitelist policies can NEVER be
  modified or released by the Agent or Suggestion Engine.
- The Agent NEVER auto-publishes suggestions to production; explicit developer review, staging test
  pass, and developer approval are mandatory.
"""

from __future__ import annotations

import copy
import difflib
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml
from sqlalchemy.orm import Session

from backend.database.config import REPO_ROOT
from backend.database.models import ConfigurationVersion, OptimizationSuggestion
from monitoring.decision_logger.logger import compute_developer_metrics
from security.audit.audit_logger import record_audit_event

ALLOWED_OPTIMIZABLE_COMPONENTS = {
    "agent_config": REPO_ROOT / "configs" / "agent_config.yaml",
    "skill_routing_rules": REPO_ROOT / "configs" / "skill_routing_rules.yaml",
    "semantic_mappings": REPO_ROOT / "configs" / "semantic_mappings.yaml",
}

FORBIDDEN_POLICY_COMPONENTS = {"privacy", "security", "access_control", "authentication", "whitelist", "rbac"}


def _load_yaml(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _dump_yaml(data: Dict[str, Any]) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def _deep_merge(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _get_git_sha() -> Optional[str]:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.stdout.strip() if res.returncode == 0 else None
    except Exception:
        return None


def ensure_initial_config_versions(db: Session) -> None:
    """Seed v1.0.0 baseline configuration snapshots into PostgreSQL if missing."""
    for comp, path in ALLOWED_OPTIMIZABLE_COMPONENTS.items():
        exists = db.query(ConfigurationVersion).filter(ConfigurationVersion.component == comp).first()
        if not exists and path.exists():
            snap = _load_yaml(path)
            db.add(
                ConfigurationVersion(
                    version_tag=f"{comp}-v1.0.0",
                    component=comp,
                    config_snapshot_json=snap,
                    git_commit_sha=_get_git_sha(),
                    is_active=True,
                    notes="Initial baseline configuration version.",
                )
            )
    db.flush()


def run_issue_detection_and_generate_suggestions(db: Session) -> List[OptimizationSuggestion]:
    """Scan Track B metadata metrics, checkpoint overrides, and user feedback to generate actionable optimization proposals."""
    metrics = compute_developer_metrics(db)
    created: List[OptimizationSuggestion] = []

    def _create_if_new(
        *,
        issue_key: str,
        issue_desc: str,
        component: str,
        patch: Dict[str, Any],
        rationale: str,
        evidence: Dict[str, Any],
        expected_impact: str,
        risks: str,
    ) -> None:
        if any(f in component.lower() for f in FORBIDDEN_POLICY_COMPONENTS) or component not in ALLOWED_OPTIMIZABLE_COMPONENTS:
            raise PermissionError(f"Security invariant violated: component '{component}' cannot be modified by suggestions.")

        existing = (
            db.query(OptimizationSuggestion)
            .filter(
                OptimizationSuggestion.affected_component == component,
                OptimizationSuggestion.status.in_(["PENDING_REVIEW", "UNDER_REVIEW"]),
                OptimizationSuggestion.issue_description == issue_desc,
            )
            .first()
        )
        if existing:
            return

        cfg_path = ALLOWED_OPTIMIZABLE_COMPONENTS[component]
        before_obj = _load_yaml(cfg_path)
        after_obj = _deep_merge(before_obj, patch)
        before_txt = _dump_yaml(before_obj).splitlines(keepends=True)
        after_txt = _dump_yaml(after_obj).splitlines(keepends=True)
        diff_str = "".join(
            difflib.unified_diff(
                before_txt,
                after_txt,
                fromfile=f"a/configs/{cfg_path.name}",
                tofile=f"b/configs/{cfg_path.name}",
            )
        )
        if not diff_str.strip():
            return

        # Automated staging validation check (schema integrity & safety invariant check)
        staging_checks = _run_staging_validation(component, after_obj)

        prop = OptimizationSuggestion(
            proposal_code=f"OPT-{uuid.uuid4().hex[:8].upper()}",
            issue_description=issue_desc,
            affected_component=component,
            proposed_modification_json=patch,
            unified_diff=diff_str,
            rationale=rationale,
            supporting_evidence_json=evidence,
            expected_impact=expected_impact,
            risks=risks,
            staging_test_results_json=staging_checks,
            status="PENDING_REVIEW",
        )
        db.add(prop)
        db.flush()
        created.append(prop)

    # Detector 1: High CP-1 Data Optimization override rate or mapping feedback issues
    cp1 = metrics["checkpoint_analytics"].get("CP1_DATA_OPTIMIZATION", {})
    mapping_fb = metrics["feedback_summary"]["issue_category_counts"].get("mapping_accuracy", 0)
    if cp1.get("override_rate", 0.0) >= 0.30 or mapping_fb >= 1:
        _create_if_new(
            issue_key="cp1_mapping_threshold",
            issue_desc="Elevated Checkpoint 1 mapping overrides or user-reported column mapping friction detected.",
            component="agent_config",
            patch={
                "orchestrator": {
                    "checkpoint_policies": {
                        "cp1_data_optimization": {
                            "require_confirmation_below_confidence": 0.90,
                            "pause_on_qc_warnings": True,
                        }
                    }
                }
            },
            rationale=(
                "Raising CP-1 semantic confirmation threshold from 0.85 to 0.90 surfaces borderline column aliases "
                "earlier for researcher review before downstream planning."
            ),
            evidence={"cp1_analytics": cp1, "mapping_feedback_count": mapping_fb},
            expected_impact="Reduces silent borderline column mis-mappings and improves downstream group resolution accuracy.",
            risks="Slightly increases Checkpoint 1 review pauses on non-standard header tables.",
        )

    # Detector 2: High CP-2 Cell Identity conflict/override rate or cell_identification feedback
    cp2 = metrics["checkpoint_analytics"].get("CP2_CELL_IDENTITY", {})
    cell_fb = metrics["feedback_summary"]["issue_category_counts"].get("cell_identification", 0)
    if cp2.get("override_rate", 0.0) >= 0.25 or cell_fb >= 1:
        _create_if_new(
            issue_key="cp2_cell_confidence",
            issue_desc="Frequent Checkpoint 2 cell identity overrides or researcher cell-annotation feedback detected.",
            component="agent_config",
            patch={
                "orchestrator": {
                    "checkpoint_policies": {
                        "cp2_cell_identity": {
                            "require_confirmation_below_confidence": 0.88,
                            "always_confirm_on_conflict": True,
                        }
                    }
                }
            },
            rationale=(
                "Increasing automatic cell identity confidence gate to 0.88 ensures marker-ambiguous populations "
                "always prompt explicit candidate selection."
            ),
            evidence={"cp2_analytics": cp2, "cell_identification_feedback_count": cell_fb},
            expected_impact="Improves cell identity precision across heterogeneous tissues and cell states.",
            risks="More candidate groups require explicit confirmation at Checkpoint 2.",
        )

    # Detector 3: Statistical method feedback or low overall feedback rating
    avg_rating = metrics["feedback_summary"].get("average_rating")
    stat_fb = metrics["feedback_summary"]["issue_category_counts"].get("statistical_method", 0)
    if stat_fb >= 1 or (avg_rating is not None and avg_rating < 3.5):
        _create_if_new(
            issue_key="stat_fdr_tuning",
            issue_desc="Researcher feedback flagged statistical stringency or differential expression robustness concerns.",
            component="agent_config",
            patch={
                "scientific_defaults": {
                    "bulk_rnaseq": {
                        "run_leave_one_out_robustness": True,
                        "log2fc_threshold": 0.75,
                    },
                    "pathway": {
                        "gsea_permutations": 200,
                    },
                }
            },
            rationale=(
                "Increasing GSEA permutation depth to 200 improves tail p-value resolution while keeping CPU execution fast; "
                "retaining Leave-One-Out robustness prevents single-sample outliers from distorting results."
            ),
            evidence={"average_rating": avg_rating, "statistical_method_feedback_count": stat_fb},
            expected_impact="Finer GSEA significance resolution and improved biological sensitivity.",
            risks="Adds ~40ms average CPU execution time to pathway_analysis skill.",
        )

    # Detector 4: High skill error rate -> add retry / routing adjustment
    for sname, sdata in metrics["skill_performance"].items():
        if sdata.get("executions", 0) >= 2 and sdata.get("error_rate", 0.0) >= 0.25:
            _create_if_new(
                issue_key=f"skill_retry_{sname}",
                issue_desc=f"Elevated error rate ({sdata['error_rate']:.0%}) observed in skill '{sname}'.",
                component="agent_config",
                patch={"orchestrator": {"max_retries": 3}},
                rationale=f"Raising orchestrator retry limit to 3 mitigates transient failures observed in '{sname}'.",
                evidence={"skill": sname, "stats": sdata},
                expected_impact="Improves task completion resilience without modifying scientific logic.",
                risks="Longer failure duration for deterministic invalid inputs.",
            )
            break

    return created


def _run_staging_validation(component: str, candidate_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Run deterministic staging validation suite on candidate configuration before developer approval."""
    checks = []
    passed = True

    if component == "agent_config":
        cp3 = candidate_cfg.get("orchestrator", {}).get("checkpoint_policies", {}).get("cp3_comparison_plan", {})
        if cp3.get("allow_bypass_not_comparable") is True or cp3.get("allow_bypass_privacy_block") is True:
            passed = False
            checks.append({"check": "scientific_and_privacy_guardrail_preserved", "passed": False})
        else:
            checks.append({"check": "scientific_and_privacy_guardrail_preserved", "passed": True})

        retries = candidate_cfg.get("orchestrator", {}).get("max_retries", 2)
        ok_retries = isinstance(retries, int) and 0 <= retries <= 5
        passed = passed and ok_retries
        checks.append({"check": "retry_bounds_valid", "passed": ok_retries})

        fdr = candidate_cfg.get("scientific_defaults", {}).get("bulk_rnaseq", {}).get("fdr_threshold", 0.05)
        ok_fdr = isinstance(fdr, (int, float)) and 0.0001 <= fdr <= 0.25
        passed = passed and ok_fdr
        checks.append({"check": "fdr_threshold_scientifically_valid", "passed": ok_fdr})
    else:
        checks.append({"check": "yaml_schema_valid", "passed": isinstance(candidate_cfg, dict) and len(candidate_cfg) > 0})

    checks.append({"check": "no_security_or_privacy_policy_modified", "passed": component in ALLOWED_OPTIMIZABLE_COMPONENTS})
    return {
        "passed": passed,
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "checks": checks,
    }


def approve_and_release_suggestion(
    db: Session,
    *,
    suggestion_id: str,
    developer_user_id: str,
    comment: str = "",
) -> tuple[OptimizationSuggestion, ConfigurationVersion]:
    """Developer-only approval & versioned production configuration release (with Git-ready YAML update)."""
    sug = db.query(OptimizationSuggestion).filter(OptimizationSuggestion.id == suggestion_id).first()
    if not sug:
        raise ValueError("Optimization suggestion not found.")
    if sug.affected_component not in ALLOWED_OPTIMIZABLE_COMPONENTS:
        raise PermissionError("Security policy prevents releasing modifications to non-whitelisted components.")
    if not sug.staging_test_results_json.get("passed", False):
        raise ValueError("Cannot approve suggestion: staging validation checks did not pass.")

    cfg_path = ALLOWED_OPTIMIZABLE_COMPONENTS[sug.affected_component]
    current_cfg = _load_yaml(cfg_path)
    merged_cfg = _deep_merge(current_cfg, sug.proposed_modification_json)

    # Bump patch version
    existing_count = db.query(ConfigurationVersion).filter(ConfigurationVersion.component == sug.affected_component).count()
    new_ver = f"1.0.{existing_count}"
    merged_cfg["version"] = new_ver
    merged_cfg["updated_at"] = datetime.now(timezone.utc).isoformat()
    cfg_path.write_text(_dump_yaml(merged_cfg), encoding="utf-8")

    # Deactivate prior versions for this component
    db.query(ConfigurationVersion).filter(
        ConfigurationVersion.component == sug.affected_component,
        ConfigurationVersion.is_active == True,  # noqa: E712
    ).update({"is_active": False})

    version_tag = f"{sug.affected_component}-v{new_ver}"
    cfg_ver = ConfigurationVersion(
        version_tag=version_tag,
        component=sug.affected_component,
        config_snapshot_json=merged_cfg,
        git_commit_sha=_get_git_sha(),
        is_active=True,
        released_by_user_id=developer_user_id,
        notes=f"Released from {sug.proposal_code}: {comment or sug.rationale[:160]}",
    )
    db.add(cfg_ver)

    sug.status = "APPROVED_RELEASED"
    sug.reviewed_by_user_id = developer_user_id
    sug.review_comment = comment
    sug.released_version_tag = version_tag

    record_audit_event(
        db,
        actor_user_id=developer_user_id,
        actor_role="developer",
        action="config_suggestion_approved_released",
        resource_type="configuration_version",
        resource_id=version_tag,
        outcome="ALLOWED",
        details={"proposal_code": sug.proposal_code, "component": sug.affected_component},
    )
    db.flush()
    return sug, cfg_ver


def rollback_configuration_version(
    db: Session,
    *,
    target_version_tag: str,
    developer_user_id: str,
    reason: str = "Developer rollback",
) -> ConfigurationVersion:
    """Restore an earlier verified ConfigurationVersion snapshot on disk and in PostgreSQL."""
    target = db.query(ConfigurationVersion).filter(ConfigurationVersion.version_tag == target_version_tag).first()
    if not target:
        raise ValueError(f"Configuration version '{target_version_tag}' not found.")
    if target.component not in ALLOWED_OPTIMIZABLE_COMPONENTS:
        raise PermissionError("Cannot rollback non-whitelisted component.")

    current_active = (
        db.query(ConfigurationVersion)
        .filter(ConfigurationVersion.component == target.component, ConfigurationVersion.is_active == True)  # noqa: E712
        .first()
    )
    cfg_path = ALLOWED_OPTIMIZABLE_COMPONENTS[target.component]
    cfg_path.write_text(_dump_yaml(target.config_snapshot_json), encoding="utf-8")

    db.query(ConfigurationVersion).filter(
        ConfigurationVersion.component == target.component,
        ConfigurationVersion.is_active == True,  # noqa: E712
    ).update({"is_active": False})

    count = db.query(ConfigurationVersion).filter(ConfigurationVersion.component == target.component).count()
    rb_tag = f"{target.component}-rb{count}"
    rb_ver = ConfigurationVersion(
        version_tag=rb_tag,
        component=target.component,
        config_snapshot_json=target.config_snapshot_json,
        git_commit_sha=_get_git_sha(),
        is_active=True,
        released_by_user_id=developer_user_id,
        rollback_from_version=current_active.version_tag if current_active else None,
        notes=f"Rolled back to {target_version_tag}: {reason}",
    )
    db.add(rb_ver)
    record_audit_event(
        db,
        actor_user_id=developer_user_id,
        actor_role="developer",
        action="config_version_rollback",
        resource_type="configuration_version",
        resource_id=rb_tag,
        outcome="ALLOWED",
        details={"restored_version": target_version_tag, "reason": reason},
    )
    db.flush()
    return rb_ver
