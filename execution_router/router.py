"""Privacy-Aware & Resource-Aware Execution Router enforcing fail-closed policies before any Skill runs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from execution.private_cloud.gpu_cloud_adapter import CloudGPUProvider, InstitutionServerProvider
from execution.user_local.cpu_provider import LocalCPUProvider
from execution_router.provider_interface import ComputeJobResult, ComputeProvider, ResourceSnapshot
from security.audit.audit_logger import record_audit_event
from security.authorization.whitelist import evaluate_external_authorization
from skills.base import ScientificSkill, SkillExecutionContext, SkillExecutionOutput


@dataclass
class RoutingDecision:
    allowed: bool
    provider: Optional[ComputeProvider]
    execution_env: str
    allow_external_network: bool
    reason: str
    matched_authorization_ids: List[str]


class PrivacyAwareExecutionRouter:
    """Evaluates data sensitivity, skill privacy manifest, 3-level external whitelist, and compute tier (fail-closed)."""

    def __init__(self) -> None:
        self.local_cpu = LocalCPUProvider()
        self.institution = InstitutionServerProvider()
        self.cloud_gpu = CloudGPUProvider()

    def get_all_provider_snapshots(self) -> List[Dict[str, Any]]:
        snaps: List[ResourceSnapshot] = [
            self.local_cpu.detect_resources(),
            self.institution.detect_resources(),
            self.cloud_gpu.detect_resources(),
        ]
        return [
            {
                "provider_name": s.provider_name,
                "env_type": s.env_type,
                "status": s.status,
                "cpu_cores": s.cpu_cores,
                "available_ram_mb": s.available_ram_mb,
                "gpu_available": s.gpu_available,
                "gpu_model": s.gpu_model,
                "budget_limit_usd": s.budget_limit_usd,
                "details": s.details,
            }
            for s in snaps
        ]

    def route_skill(
        self,
        db: Session,
        *,
        owner_id: str,
        comparison_id: str,
        skill: ScientificSkill,
        requested_env: str,
        dataset_max_sensitivity: str,
        compute_requirements: Dict[str, Any],
    ) -> RoutingDecision:
        manifest = skill.manifest.privacy_manifest
        requires_ext = bool(manifest.get("requires_external_network", False))

        # 1. Evaluate external network authorization (fail-closed!)
        allow_ext = False
        matched_ids: List[str] = []
        if requires_ext:
            auth_res = evaluate_external_authorization(
                db,
                owner_id=owner_id,
                comparison_id=comparison_id,
                provider=manifest.get("external_provider", "unknown"),
                service_or_model_id=manifest.get("service_or_model_id", "unknown"),
                data_category=manifest.get("data_category", "public_biological_identifiers"),
                requested_fields=manifest.get("external_fields_sent", []),
                dataset_sensitivity=dataset_max_sensitivity,
                require_zero_retention=(dataset_max_sensitivity == "CONFIDENTIAL"),
            )
            if not auth_res.allowed:
                return RoutingDecision(
                    allowed=False,
                    provider=None,
                    execution_env="external_services",
                    allow_external_network=False,
                    reason=auth_res.reason,
                    matched_authorization_ids=[],
                )
            allow_ext = True
            matched_ids = auth_res.matched_authorization_ids

        # 2. Select compute provider based on requested environment & actual GPU necessity
        gpu_required = bool(compute_requirements.get("gpu_required", False))
        if gpu_required:
            if self.cloud_gpu.is_ready():
                provider: ComputeProvider = self.cloud_gpu
                env = "private_cloud"
            else:
                record_audit_event(
                    db,
                    actor_user_id=owner_id,
                    actor_role="system",
                    action="compute_route",
                    resource_type="skill",
                    resource_id=skill.manifest.name,
                    outcome="DENIED",
                    details={"reason": "GPU required but CloudGPUProvider is pending configuration."},
                )
                return RoutingDecision(
                    allowed=False,
                    provider=None,
                    execution_env="private_cloud",
                    allow_external_network=allow_ext,
                    reason="Skill requires GPU acceleration, but CloudGPUProvider is PENDING EXTERNAL CONFIGURATION.",
                    matched_authorization_ids=matched_ids,
                )
        elif requested_env == "institution_server" and self.institution.is_ready():
            provider = self.institution
            env = "institution_server"
        elif requested_env == "private_cloud" and self.cloud_gpu.is_ready():
            provider = self.cloud_gpu
            env = "private_cloud"
        else:
            provider = self.local_cpu
            env = "user_local"

        record_audit_event(
            db,
            actor_user_id=owner_id,
            actor_role="system",
            action="compute_route",
            resource_type="skill",
            resource_id=skill.manifest.name,
            outcome="ALLOWED",
            details={"provider": provider.name, "env": env, "external_network": allow_ext},
        )
        return RoutingDecision(
            allowed=True,
            provider=provider,
            execution_env=env,
            allow_external_network=allow_ext,
            reason=f"Routed to {provider.name} ({env}); external_network={allow_ext}.",
            matched_authorization_ids=matched_ids,
        )

    def execute_skill(
        self,
        db: Session,
        *,
        owner_id: str,
        skill: ScientificSkill,
        ctx: SkillExecutionContext,
        requested_env: str,
        dataset_max_sensitivity: str,
        compute_requirements: Dict[str, Any],
        timeout_seconds: int = 180,
    ) -> tuple[RoutingDecision, ComputeJobResult]:
        decision = self.route_skill(
            db,
            owner_id=owner_id,
            comparison_id=ctx.comparison_id,
            skill=skill,
            requested_env=requested_env,
            dataset_max_sensitivity=dataset_max_sensitivity,
            compute_requirements=compute_requirements,
        )
        if not decision.allowed or decision.provider is None:
            blocked_output = SkillExecutionOutput(
                skill_name=skill.manifest.name,
                skill_version=skill.manifest.version,
                status="UNAVAILABLE",
                evidence_level="STATISTICAL_RESULT",
                summary={"blocked_by_privacy_or_compute_router": True, "reason": decision.reason},
                tables={},
                charts={},
                statistical_assumptions=[],
                limitations=[decision.reason],
                reproducibility={},
                validation_passed=True,
                validation_notes=["Fail-closed router enforced."],
            )
            return decision, ComputeJobResult(
                provider_name="PrivacyRouterBlocked",
                success=False,
                output=blocked_output,
                duration_ms=0,
                resource_usage={"device": "none"},
                error_category="PRIVACY_OR_COMPUTE_BLOCKED",
                error_message=decision.reason,
            )

        ctx.allow_external_network = decision.allow_external_network
        job_result = decision.provider.run_callable(
            lambda: skill.execute(ctx),
            timeout_seconds=timeout_seconds,
            metadata={"skill": skill.manifest.name, "comparison_id": ctx.comparison_id},
        )
        return decision, job_result
