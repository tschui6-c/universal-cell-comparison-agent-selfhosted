"""Provider-independent Compute Provider Interface for CPU, Institution Server, and Cloud GPU execution."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional


@dataclass
class ResourceSnapshot:
    provider_name: str
    env_type: str
    status: str  # active, pending_configuration, unavailable
    cpu_cores: int
    available_ram_mb: int
    gpu_available: bool
    gpu_model: Optional[str] = None
    gpu_vram_mb: Optional[int] = None
    estimated_hourly_cost_usd: float = 0.0
    budget_limit_usd: Optional[float] = None
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ComputeJobResult:
    provider_name: str
    success: bool
    output: Any
    duration_ms: int
    resource_usage: Dict[str, Any]
    estimated_cost_usd: float = 0.0
    error_category: Optional[str] = None
    error_message: Optional[str] = None


class ComputeProvider(ABC):
    name: str
    env_type: str

    @abstractmethod
    def detect_resources(self) -> ResourceSnapshot:
        """Inspect available CPU/RAM/GPU resources and readiness status."""

    @abstractmethod
    def is_ready(self) -> bool:
        """Return True only if provider is genuinely configured and operational."""

    @abstractmethod
    def run_callable(self, fn: Callable[[], Any], *, timeout_seconds: int = 300, metadata: Optional[Dict[str, Any]] = None) -> ComputeJobResult:
        """Execute a scientific computation unit with timing, memory tracking, timeout, and error capture."""

    @abstractmethod
    def cancel_job(self, job_id: str) -> bool:
        """Attempt cancellation of a running job."""
