"""Track B Parallel Non-Blocking Developer Monitoring: Metadata-Only Decision Event Logger & Prometheus Metrics."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.database.models import (
    AnalysisJob,
    Comparison,
    DecisionEvent,
    OrchestratorCheckpoint,
    UserFeedbackRecord,
)
from backend.privacy_gateway.metadata_filter import filter_metadata_payload, sanitize_text_for_developer

logger = logging.getLogger("ucca.monitoring")


def emit_decision_event(
    db: Session,
    *,
    anonymous_task_id: str,
    stage: str,
    event_type: str,
    decision_summary: str,
    selected_skills: Optional[List[str]] = None,
    tool_versions: Optional[Dict[str, str]] = None,
    duration_ms: Optional[int] = None,
    error_category: Optional[str] = None,
    resource_usage: Optional[Dict[str, Any]] = None,
    evidence_refs: Optional[List[str]] = None,
    config_version: str = "1.0.0",
) -> Optional[DecisionEvent]:
    """Non-blocking, privacy-filtered Track B decision logger. Never interrupts Track A on monitoring error."""
    try:
        safe_summary = sanitize_text_for_developer(decision_summary)
        safe_resources = filter_metadata_payload(resource_usage or {})
        safe_refs = [sanitize_text_for_developer(r) for r in (evidence_refs or [])[:20]]
        event = DecisionEvent(
            anonymous_task_id=anonymous_task_id,
            stage=stage,
            event_type=event_type,
            selected_skills_json=list(selected_skills or []),
            tool_versions_json=dict(tool_versions or {}),
            duration_ms=duration_ms,
            error_category=error_category,
            resource_usage_json=safe_resources,
            decision_summary=safe_summary,
            evidence_refs_json=safe_refs,
            config_version=config_version,
        )
        db.add(event)
        db.flush()
        return event
    except Exception as exc:
        logger.warning("Non-blocking Track B monitoring write skipped due to error: %s", exc)
        return None


def compute_developer_metrics(db: Session) -> Dict[str, Any]:
    """Compute strictly metadata-only developer observability metrics (zero user PII or raw data)."""
    total_tasks = db.query(func.count(Comparison.id)).scalar() or 0
    status_rows = db.query(Comparison.status, func.count(Comparison.id)).group_by(Comparison.status).all()
    status_breakdown = {str(s): int(c) for s, c in status_rows}

    jobs = db.query(AnalysisJob).all()
    skill_stats: Dict[str, Dict[str, Any]] = {}
    error_counts: Dict[str, int] = {}
    for j in jobs:
        st = skill_stats.setdefault(
            j.skill_name,
            {"executions": 0, "completed": 0, "failed": 0, "total_duration_ms": 0, "avg_duration_ms": 0},
        )
        st["executions"] += 1
        if j.status == "COMPLETED":
            st["completed"] += 1
        elif j.status == "FAILED":
            st["failed"] += 1
        if j.duration_ms is not None:
            st["total_duration_ms"] += j.duration_ms
        if j.error_category:
            error_counts[j.error_category] = error_counts.get(j.error_category, 0) + 1

    for st in skill_stats.values():
        st["avg_duration_ms"] = int(st["total_duration_ms"] / st["executions"]) if st["executions"] else 0
        st["error_rate"] = round(st["failed"] / st["executions"], 3) if st["executions"] else 0.0

    # Checkpoint override & friction analytics (critical for early Agent optimization!)
    checkpoints = db.query(OrchestratorCheckpoint).all()
    cp_stats: Dict[str, Dict[str, Any]] = {}
    for cp in checkpoints:
        cs = cp_stats.setdefault(cp.checkpoint_type, {"total": 0, "overridden": 0, "awaiting": 0, "override_rate": 0.0})
        cs["total"] += 1
        if cp.was_overridden:
            cs["overridden"] += 1
        if cp.status == "AWAITING_REVIEW":
            cs["awaiting"] += 1
    for cs in cp_stats.values():
        cs["override_rate"] = round(cs["overridden"] / cs["total"], 3) if cs["total"] else 0.0

    # User feedback analytics (sanitized metadata only)
    feedbacks = db.query(UserFeedbackRecord).all()
    avg_rating = round(sum(f.rating for f in feedbacks) / len(feedbacks), 2) if feedbacks else None
    issue_dist: Dict[str, int] = {}
    for f in feedbacks:
        if f.issue_category and f.issue_category != "none":
            issue_dist[f.issue_category] = issue_dist.get(f.issue_category, 0) + 1

    total_jobs = len(jobs)
    failed_jobs = sum(1 for j in jobs if j.status == "FAILED")

    return {
        "privacy_mode": "METADATA_ONLY_ISOLATED",
        "total_tasks": int(total_tasks),
        "task_status_breakdown": status_breakdown,
        "total_skill_jobs": total_jobs,
        "overall_job_error_rate": round(failed_jobs / total_jobs, 3) if total_jobs else 0.0,
        "skill_performance": skill_stats,
        "error_categories": error_counts,
        "checkpoint_analytics": cp_stats,
        "feedback_summary": {
            "total_feedbacks": len(feedbacks),
            "average_rating": avg_rating,
            "issue_category_counts": issue_dist,
        },
    }


def render_prometheus_metrics(db: Session) -> str:
    """Export Prometheus text exposition format metrics for Track B observability."""
    m = compute_developer_metrics(db)
    lines = [
        "# HELP ucca_comparisons_total Total comparison workflows by lifecycle state",
        "# TYPE ucca_comparisons_total gauge",
    ]
    for st, cnt in m["task_status_breakdown"].items():
        lines.append(f'ucca_comparisons_total{{status="{st}"}} {cnt}')
    lines.append("# HELP ucca_skill_executions_total Skill executions and errors")
    lines.append("# TYPE ucca_skill_executions_total counter")
    for sname, sdata in m["skill_performance"].items():
        lines.append(f'ucca_skill_executions_total{{skill="{sname}",outcome="completed"}} {sdata["completed"]}')
        lines.append(f'ucca_skill_executions_total{{skill="{sname}",outcome="failed"}} {sdata["failed"]}')
        lines.append(f'ucca_skill_avg_duration_ms{{skill="{sname}"}} {sdata["avg_duration_ms"]}')
    lines.append("# HELP ucca_checkpoint_override_rate Fraction of checkpoint pauses overridden by researchers")
    lines.append("# TYPE ucca_checkpoint_override_rate gauge")
    for cp, cdata in m["checkpoint_analytics"].items():
        lines.append(f'ucca_checkpoint_override_rate{{checkpoint="{cp}"}} {cdata["override_rate"]}')
    return "\n".join(lines) + "\n"
