"""Optional R DESeq2 / edgeR external compute adapter (Status: PENDING EXTERNAL CONFIGURATION when R is not installed)."""

from __future__ import annotations

import shutil
from typing import Dict, Any


def check_r_deseq2_availability() -> Dict[str, Any]:
    rscript = shutil.which("Rscript")
    return {
        "adapter": "r_deseq2_edger",
        "rscript_path": rscript,
        "status": "installed" if rscript else "PENDING_EXTERNAL_CONFIGURATION",
        "install_note": (
            "Install R >= 4.3 with Bioconductor packages DESeq2 and edgeR (or enable docker/Dockerfile.r-worker) "
            "to run negative-binomial GLM shrinkage alongside Python native Bulk RNA-seq statistics."
        ),
    }
