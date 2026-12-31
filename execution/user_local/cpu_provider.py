"""Local CPU Compute Provider with real psutil telemetry, timeout control, and clean error reporting."""

from __future__ import annotations

import concurrent.futures
import os
import time
from typing import Any, Callable, Dict, Optional

import psutil

from execution_router.provider_interface import ComputeJobResult, ComputeProvider, ResourceSnapshot


class LocalCPUProvider(ComputeProvider):
    name = "LocalCPUProvider"
    env_type = "user_local"

    def detect_resources(self) -> ResourceSnapshot:
        vm = psutil.virtual_memory()
        return ResourceSnapshot(
            provider_name=self.name,
            env_type=self.env_type,
            status="active",
            cpu_cores=os.cpu_count() or 1,
            available_ram_mb=int(vm.available / (1024 * 1024)),
            gpu_available=False,
            gpu_model=None,
            gpu_vram_mb=None,
            estimated_hourly_cost_usd=0.0,
            details={
                "total_ram_mb": int(vm.total / (1024 * 1024)),
                "cpu_percent": psutil.cpu_percent(interval=None),
                "memory_percent": vm.percent,
            },
        )

    def is_ready(self) -> bool:
        return True

    def run_callable(
        self,
        fn: Callable[[], Any],
        *,
        timeout_seconds: int = 300,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ComputeJobResult:
        t0 = time.perf_counter()
        proc = psutil.Process(os.getpid())
        mem_before = proc.memory_info().rss / (1024 * 1024)
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(fn)
                result = fut.result(timeout=timeout_seconds)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            mem_after = proc.memory_info().rss / (1024 * 1024)
            return ComputeJobResult(
                provider_name=self.name,
                success=True,
                output=result,
                duration_ms=elapsed_ms,
                resource_usage={
                    "device": "cpu",
                    "cpu_cores_host": os.cpu_count() or 1,
                    "rss_before_mb": round(mem_before, 1),
                    "rss_after_mb": round(mem_after, 1),
                    "rss_delta_mb": round(mem_after - mem_before, 1),
                },
                estimated_cost_usd=0.0,
            )
        except concurrent.futures.TimeoutError:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return ComputeJobResult(
                provider_name=self.name,
                success=False,
                output=None,
                duration_ms=elapsed_ms,
                resource_usage={"device": "cpu"},
                error_category="EXECUTION_TIMEOUT",
                error_message=f"Job exceeded timeout of {timeout_seconds} seconds.",
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return ComputeJobResult(
                provider_name=self.name,
                success=False,
                output=None,
                duration_ms=elapsed_ms,
                resource_usage={"device": "cpu"},
                error_category=exc.__class__.__name__,
                error_message=str(exc),
            )

    def cancel_job(self, job_id: str) -> bool:
        return True
