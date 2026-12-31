"""Provider-independent Cloud GPU Adapter (Status: PENDING EXTERNAL CONFIGURATION until real provider creds are supplied)."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from backend.database.config import get_settings
from execution_router.provider_interface import ComputeJobResult, ComputeProvider, ResourceSnapshot


class CloudGPUProvider(ComputeProvider):
    """Adapter for an external cloud GPU platform (~USD 100 budget).

    Never fabricates provider specifications, GPU VRAM, or pricing. Remains in
    'pending_configuration' state until GPU_CLOUD_ENABLED=true and real
    provider credentials & endpoint are configured in environment variables.
    """

    name = "CloudGPUProvider"
    env_type = "private_cloud"

    def is_ready(self) -> bool:
        s = get_settings()
        return bool(s.gpu_cloud_enabled and s.gpu_cloud_provider and s.gpu_cloud_endpoint and s.gpu_cloud_api_key)

    def detect_resources(self) -> ResourceSnapshot:
        s = get_settings()
        ready = self.is_ready()
        return ResourceSnapshot(
            provider_name=self.name,
            env_type=self.env_type,
            status="active" if ready else "pending_configuration",
            cpu_cores=0,
            available_ram_mb=0,
            gpu_available=ready,
            gpu_model=s.gpu_cloud_gpu_model or None,
            gpu_vram_mb=None,
            estimated_hourly_cost_usd=0.0,
            budget_limit_usd=s.gpu_cloud_budget_usd,
            details={
                "configured_provider": s.gpu_cloud_provider or "UNCONFIRMED",
                "required_env_vars": [
                    "GPU_CLOUD_ENABLED=true",
                    "GPU_CLOUD_PROVIDER",
                    "GPU_CLOUD_ENDPOINT",
                    "GPU_CLOUD_API_KEY",
                    "GPU_CLOUD_GPU_MODEL",
                ],
                "note": (
                    "GPU acceleration is only required for deep microscopy segmentation (Cellpose/StarDist) "
                    "or very large (>250k cells) deep single-cell models. Standard RNA-seq & pathway analyses run on CPU."
                ),
            },
        )

    def run_callable(
        self,
        fn: Callable[[], Any],
        *,
        timeout_seconds: int = 300,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ComputeJobResult:
        if not self.is_ready():
            return ComputeJobResult(
                provider_name=self.name,
                success=False,
                output=None,
                duration_ms=0,
                resource_usage={"device": "gpu_unconfigured"},
                error_category="PENDING_EXTERNAL_CONFIGURATION",
                error_message=(
                    "CloudGPUProvider is not configured. Supply GPU_CLOUD_PROVIDER, GPU_CLOUD_ENDPOINT, "
                    "and GPU_CLOUD_API_KEY in .env or route workload to LocalCPUProvider."
                ),
            )
        return ComputeJobResult(
            provider_name=self.name,
            success=False,
            output=None,
            duration_ms=0,
            resource_usage={"device": "gpu_remote"},
            error_category="PROVIDER_DRIVER_PENDING",
            error_message="Remote GPU HTTP/SSH job dispatcher requires provider-specific API payload mapping once provider is confirmed.",
        )

    def cancel_job(self, job_id: str) -> bool:
        return False


class InstitutionServerProvider(ComputeProvider):
    """Adapter for institution-hosted SSH/Slurm bioinformatics servers (PENDING EXTERNAL CONFIGURATION)."""

    name = "InstitutionServerProvider"
    env_type = "institution_server"

    def is_ready(self) -> bool:
        s = get_settings()
        return bool(s.institution_server_enabled and s.institution_ssh_host and s.institution_ssh_user)

    def detect_resources(self) -> ResourceSnapshot:
        s = get_settings()
        ready = self.is_ready()
        return ResourceSnapshot(
            provider_name=self.name,
            env_type=self.env_type,
            status="active" if ready else "pending_configuration",
            cpu_cores=0,
            available_ram_mb=0,
            gpu_available=False,
            details={
                "queue_system": s.institution_queue_system,
                "required_env_vars": ["INSTITUTION_SERVER_ENABLED=true", "INSTITUTION_SSH_HOST", "INSTITUTION_SSH_USER"],
            },
        )

    def run_callable(self, fn: Callable[[], Any], *, timeout_seconds: int = 300, metadata: Optional[Dict[str, Any]] = None) -> ComputeJobResult:
        return ComputeJobResult(
            provider_name=self.name,
            success=False,
            output=None,
            duration_ms=0,
            resource_usage={"device": "institution_unconfigured"},
            error_category="PENDING_EXTERNAL_CONFIGURATION",
            error_message="InstitutionServerProvider requires SSH/Slurm cluster credentials before remote execution.",
        )

    def cancel_job(self, job_id: str) -> bool:
        return False
