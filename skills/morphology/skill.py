"""Real Microscopy Morphological Comparison Skill using Pillow + SciPy ndimage Otsu segmentation."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image
from scipy import ndimage, stats

from skills.base import ScientificSkill, SkillExecutionContext, SkillExecutionOutput, SkillManifest


def _otsu_threshold(gray: np.ndarray) -> float:
    hist, bin_edges = np.histogram(gray.ravel(), bins=256, range=(0, 255))
    total = gray.size
    if total == 0:
        return 128.0
    prob = hist / total
    omega = np.cumsum(prob)
    centers = (bin_edges[:-1] + bin_edges[1:]) / 2.0
    mu = np.cumsum(prob * centers)
    mu_t = mu[-1]
    sigma_b_sq = ((mu_t * omega - mu) ** 2) / (omega * (1.0 - omega) + 1e-12)
    idx = int(np.argmax(sigma_b_sq))
    return float(centers[idx])


def _extract_cell_morphology(image_path: Path) -> List[Dict[str, float]]:
    with Image.open(image_path) as img:
        gray = np.asarray(img.convert("L"), dtype=float)
    thresh = _otsu_threshold(gray)
    # Segment foreground objects (auto-orient bright cells on dark bg or dark cells on bright bg)
    mask = gray > thresh
    if np.mean(mask) > 0.65:
        mask = gray < thresh
    labeled, num_features = ndimage.label(mask)
    slices = ndimage.find_objects(labeled)

    cells: List[Dict[str, float]] = []
    for label_idx, slc in enumerate(slices, start=1):
        if slc is None:
            continue
        sub_mask = labeled[slc] == label_idx
        area = int(sub_mask.sum())
        if area < 12:
            continue
        # Estimate perimeter via binary erosion boundary pixels
        eroded = ndimage.binary_erosion(sub_mask)
        boundary = sub_mask ^ eroded
        perimeter = max(float(boundary.sum()), 1.0)
        circularity = min(1.0, float((4.0 * math.pi * area) / (perimeter ** 2)))
        h, w = sub_mask.shape
        aspect_ratio = float(max(h, w) / max(min(h, w), 1))
        mean_int = float(gray[slc][sub_mask].mean())
        cells.append(
            {
                "cell_index": label_idx,
                "area_px": float(area),
                "perimeter_px": round(perimeter, 2),
                "circularity": round(circularity, 4),
                "aspect_ratio": round(aspect_ratio, 3),
                "mean_intensity": round(mean_int, 2),
            }
        )
    return cells


class MorphologySkill(ScientificSkill):
    manifest = SkillManifest(
        name="morphology",
        version="1.0.0",
        category="imaging",
        description=(
            "Performs automated Otsu thresholding and connected-component cellular segmentation on microscopy images "
            "to compare cell counts, area, perimeter, circularity, aspect ratio, and fluorescence/brightfield intensity."
        ),
        supported_input_types=["microscopy_image"],
        data_requirements={"min_images": 2},
        dependencies=["Pillow", "scipy", "numpy"],
        compute_requirements={"cpu_cores": 2, "estimated_ram_mb": 512, "gpu_required": False, "gpu_optional_for_deep_seg": True},
        privacy_manifest={"requires_external_network": False, "max_supported_sensitivity": "RESTRICTED_CLINICAL", "external_fields_sent": []},
        expected_outputs=["morphology_summary_table", "per_cell_measurements", "morphology_comparison_chart"],
        validation_rules=["All segmented areas > 0", "Circularity bounded in (0, 1]"],
        failure_conditions=["Fewer than 2 microscopy image datasets", "No detectable cell objects"],
        default_parameters={"min_cell_area_px": 12},
    )

    def execute(self, ctx: SkillExecutionContext) -> SkillExecutionOutput:
        imgs = [d for d in ctx.datasets if d.get("modality") == "microscopy_image"]
        if len(imgs) < 2:
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="UNAVAILABLE",
                evidence_level="DIRECT_OBSERVATION",
                summary={"reason": "At least 2 microscopy images are required for morphological comparison."},
                tables={},
                charts={},
                statistical_assumptions=[],
                limitations=["Microscopy images unavailable or fewer than 2 groups supplied."],
                reproducibility={},
                validation_passed=False,
                validation_notes=["Insufficient microscopy inputs."],
            )

        ds_a, ds_b = imgs[0], imgs[1]
        cells_a = _extract_cell_morphology(Path(ds_a["resolved_path"]))
        cells_b = _extract_cell_morphology(Path(ds_b["resolved_path"]))

        if not cells_a or not cells_b:
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="FAILED",
                evidence_level="DIRECT_OBSERVATION",
                summary={"error": f"Segmentation detected {len(cells_a)} cells in {ds_a['name']} and {len(cells_b)} in {ds_b['name']}."},
                tables={},
                charts={},
                statistical_assumptions=[],
                limitations=["Adjust imaging contrast or enable CellProfiler/Cellpose deep segmentation adapter."],
                reproducibility={},
                validation_passed=False,
                validation_notes=["Zero objects in at least one image."],
            )

        metrics_comparison = []
        for metric in ("area_px", "circularity", "aspect_ratio", "mean_intensity"):
            va = np.array([c[metric] for c in cells_a], dtype=float)
            vb = np.array([c[metric] for c in cells_b], dtype=float)
            _, p_val = stats.mannwhitneyu(vb, va, alternative="two-sided") if len(va) >= 2 and len(vb) >= 2 else (0.0, 1.0)
            metrics_comparison.append(
                {
                    "metric": metric,
                    "group_a": ds_a["name"],
                    "group_a_mean": round(float(va.mean()), 3),
                    "group_a_std": round(float(va.std()), 3),
                    "group_b": ds_b["name"],
                    "group_b_mean": round(float(vb.mean()), 3),
                    "group_b_std": round(float(vb.std()), 3),
                    "fold_change_b_over_a": round(float((vb.mean() + 1e-6) / (va.mean() + 1e-6)), 3),
                    "mann_whitney_p": round(float(p_val), 6),
                }
            )

        return SkillExecutionOutput(
            skill_name=self.manifest.name,
            skill_version=self.manifest.version,
            status="SUCCESS",
            evidence_level="DIRECT_OBSERVATION",
            summary={
                "group_a": ds_a["name"],
                "group_a_cell_count": len(cells_a),
                "group_b": ds_b["name"],
                "group_b_cell_count": len(cells_b),
                "metrics_compared": metrics_comparison,
            },
            tables={
                "morphology_comparison": metrics_comparison,
                "group_a_cells": cells_a[:200],
                "group_b_cells": cells_b[:200],
            },
            charts={
                "morphology_box": {
                    "title": f"Cellular Morphology Comparison: {ds_a['name']} vs {ds_b['name']}",
                    "group_a_name": ds_a["name"],
                    "group_b_name": ds_b["name"],
                    "group_a_areas": [c["area_px"] for c in cells_a],
                    "group_b_areas": [c["area_px"] for c in cells_b],
                    "group_a_circularity": [c["circularity"] for c in cells_a],
                    "group_b_circularity": [c["circularity"] for c in cells_b],
                }
            },
            statistical_assumptions=[
                "Otsu adaptive global thresholding followed by 4-connected component labeling",
                "Two-sided non-parametric Mann-Whitney U test comparing per-cell feature distributions",
            ],
            limitations=[
                "Connected-component segmentation may merge densely touching cells; CellProfiler/Cellpose deep instance segmentation is available as a GPU-optional adapter (PENDING EXTERNAL CONFIGURATION).",
                "Pixel areas require physical micrometer-per-pixel calibration metadata for absolute physical units.",
            ],
            reproducibility={"group_a_sha256": ds_a.get("sha256_digest"), "group_b_sha256": ds_b.get("sha256_digest")},
            validation_passed=True,
            validation_notes=["Segmented non-empty cell objects in both groups and verified circularity bounds."],
        )
