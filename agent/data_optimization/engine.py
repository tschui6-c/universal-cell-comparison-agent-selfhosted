"""Format converter & quality control engine preserving immutable raw data and sparse AnnData matrices."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import anndata as ad
import numpy as np
import pandas as pd
import scanpy as sc
from PIL import Image

from agent.data_optimization.inspector import _load_tabular, inspect_file
from agent.data_optimization.semantic_mapper import map_columns_semantically
from backend.database.storage import ObjectStorageAdapter

GENE_SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,30}$")


def run_quality_control(path: Path, inspection: Dict[str, Any], semantic: Dict[str, Any]) -> Dict[str, Any]:
    """Run modality-appropriate quality control checks without silently altering scientific values."""
    modality = inspection["detected_modality"]
    file_format = inspection["file_format"]
    warnings: List[str] = []
    errors: List[str] = []
    metrics: Dict[str, Any] = {}

    if inspection["file_size_bytes"] == 0:
        errors.append("File is empty (0 bytes).")

    if inspection.get("missing_values_total", 0) > 0:
        warnings.append(f"Detected {inspection['missing_values_total']} missing value(s); values preserved without silent imputation.")

    if inspection.get("duplicate_records", 0) > 0:
        warnings.append(f"Detected {inspection['duplicate_records']} duplicate record(s)/identifier(s).")

    if modality == "scrnaseq" and file_format == "h5ad":
        adata = ad.read_h5ad(path)
        if adata.n_obs == 0 or adata.n_vars == 0:
            errors.append("Empty AnnData expression matrix (0 cells or 0 genes).")
        else:
            adata_qc = adata.copy()
            adata_qc.var["mt"] = adata_qc.var_names.str.upper().str.startswith(("MT-", "MT_"))
            sc.pp.calculate_qc_metrics(adata_qc, qc_vars=["mt"], percent_top=None, log1p=False, inplace=True)
            median_genes = float(np.median(adata_qc.obs["n_genes_by_counts"]))
            median_counts = float(np.median(adata_qc.obs["total_counts"]))
            mean_mt = float(np.mean(adata_qc.obs["pct_counts_mt"])) if "pct_counts_mt" in adata_qc.obs else 0.0
            high_mt_cells = int((adata_qc.obs["pct_counts_mt"] > 20.0).sum()) if "pct_counts_mt" in adata_qc.obs else 0
            zero_count_cells = int((adata_qc.obs["total_counts"] <= 0).sum())

            metrics = {
                "n_cells": int(adata.n_obs),
                "n_genes": int(adata.n_vars),
                "median_genes_per_cell": round(median_genes, 2),
                "median_counts_per_cell": round(median_counts, 2),
                "mean_pct_mitochondrial": round(mean_mt, 2),
                "high_mito_cells_gt_20pct": high_mt_cells,
                "zero_count_cells": zero_count_cells,
                "batch_column_detected": any(
                    m["canonical_field"] == "batch" for m in semantic.get("mapped_fields", [])
                ),
            }
            if zero_count_cells > 0:
                warnings.append(f"{zero_count_cells} empty/zero-count cell barcodes detected.")
            if high_mt_cells > 0:
                warnings.append(f"{high_mt_cells} cells exceed 20% mitochondrial counts; flagged for QC review.")
            if not metrics["batch_column_detected"]:
                warnings.append("No explicit batch/donor column detected in obs metadata; batch effect adjustment may be limited.")

    elif file_format in ("csv", "tsv", "txt", "xlsx", "json"):
        df = _load_tabular(path, file_format)
        if df.empty:
            errors.append("Tabular dataset contains 0 rows.")
        else:
            numeric_df = df.select_dtypes(include=[np.number])
            if numeric_df.empty and modality in ("bulk_rnaseq", "scrnaseq", "proteomics", "metabolomics"):
                errors.append(f"No numeric measurement columns detected for modality '{modality}'.")
            else:
                arr = numeric_df.to_numpy(dtype=float)
                inf_count = int(np.isinf(arr).sum()) if arr.size else 0
                neg_count = int((arr < 0).sum()) if arr.size else 0
                zero_var_rows = int((np.nanstd(arr, axis=1) == 0).sum()) if arr.ndim == 2 and arr.shape[1] > 1 else 0
                if inf_count > 0:
                    errors.append(f"Detected {inf_count} infinite numeric value(s).")
                if neg_count > 0 and inspection.get("normalization_state") == "raw_counts":
                    warnings.append(f"Detected {neg_count} negative values incompatible with raw counts.")

                # Check gene identifiers if present
                gene_col = next(
                    (m["source_column"] for m in semantic.get("mapped_fields", []) if m["canonical_field"] == "gene_symbol"),
                    df.columns[0] if modality == "bulk_rnaseq" else None,
                )
                invalid_genes = 0
                dup_genes = 0
                if gene_col and gene_col in df.columns:
                    vals = df[gene_col].astype(str)
                    invalid_genes = int((~vals.str.match(GENE_SYMBOL_RE)).sum())
                    dup_genes = int(vals.duplicated().sum())
                    if invalid_genes > 0:
                        warnings.append(f"{invalid_genes} non-standard gene identifier(s) found in '{gene_col}'.")
                    if dup_genes > 0:
                        warnings.append(f"{dup_genes} duplicate gene identifier(s) found in '{gene_col}'.")

                sample_cols = [c for c in numeric_df.columns]
                lib_sizes = {str(c): round(float(np.nansum(numeric_df[c].to_numpy(dtype=float))), 2) for c in sample_cols[:20]}
                metrics = {
                    "n_rows": int(df.shape[0]),
                    "n_numeric_columns": int(numeric_df.shape[1]),
                    "zero_variance_features": zero_var_rows,
                    "invalid_gene_identifiers": invalid_genes,
                    "duplicate_gene_identifiers": dup_genes,
                    "infinite_values": inf_count,
                    "library_sizes_preview": lib_sizes,
                    "normalization_state": inspection.get("normalization_state"),
                }
                if modality == "bulk_rnaseq" and numeric_df.shape[1] < 4:
                    warnings.append(
                        f"Only {numeric_df.shape[1]} numeric sample column(s) found; bulk RNA-seq statistical power is limited without >=2 replicates per group."
                    )

    elif modality == "microscopy_image":
        with Image.open(path) as img:
            arr = np.asarray(img.convert("L"), dtype=float)
            snr = float(arr.mean() / (arr.std() + 1e-6))
            metrics = {
                "width_px": img.width,
                "height_px": img.height,
                "mean_intensity": round(float(arr.mean()), 2),
                "std_intensity": round(float(arr.std()), 2),
                "signal_to_noise_estimate": round(snr, 3),
            }
            if img.width < 32 or img.height < 32:
                warnings.append("Image resolution is very small (<32 px); morphological metrics may be inaccurate.")
            if arr.std() < 1.0:
                warnings.append("Near-uniform pixel intensity detected; image may be blank or saturated.")

    elif modality == "fasta_sequence":
        metrics = inspection.get("metadata", {})
        if inspection["dimensions"].get("n_sequences", 0) == 0:
            errors.append("No valid FASTA sequence records starting with '>' detected.")

    qc_status = "FAILED" if errors else ("WARNING" if warnings else "PASSED")
    return {
        "qc_status": qc_status,
        "metrics": metrics,
        "warnings": warnings,
        "errors": errors,
    }


def standardize_dataset_file(
    *,
    dataset_id: str,
    raw_path: Path,
    inspection: Dict[str, Any],
    semantic: Dict[str, Any],
    storage: ObjectStorageAdapter,
) -> Tuple[str, str, List[Dict[str, Any]]]:
    """Convert dataset into standardized canonical internal storage while leaving raw source immutable.

    - scRNA-seq H5AD preserves AnnData & sparse matrix representations (never flattened to CSV).
    - Tabular datasets convert to columnar Parquet with standardized canonical metadata.
    - Microscopy/FASTA retain lossless original representation plus standardized JSON manifest.
    """
    file_format = inspection["file_format"]
    transformations: List[Dict[str, Any]] = []

    if file_format == "h5ad":
        adata = ad.read_h5ad(raw_path)
        rename_map = {
            m["source_column"]: m["canonical_field"]
            for m in semantic.get("mapped_fields", [])
            if m["source_column"] in adata.obs.columns
            and m["canonical_field"] not in ("sample_measurement_column", m["source_column"])
            and m["canonical_field"] not in adata.obs.columns
        }
        if rename_map:
            adata.obs = adata.obs.rename(columns=rename_map)
            transformations.append(
                {
                    "step": "canonical_obs_column_standardization",
                    "mapping": rename_map,
                    "rationale": "Aligned obs metadata columns to canonical biological ontology fields without altering counts.",
                }
            )
        transformations.append(
            {
                "step": "preserve_anndata_sparse_structure",
                "matrix_structure": inspection["matrix_structure"],
                "rationale": "Preserved AnnData H5AD structure and sparse count matrix without flattening to CSV.",
            }
        )
        with tempfile.NamedTemporaryFile(suffix=".h5ad", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            adata.write_h5ad(tmp_path)
            uri, digest = storage.put_bytes(f"standardized/{dataset_id}/v2_standardized.h5ad", tmp_path.read_bytes())
        finally:
            tmp_path.unlink(missing_ok=True)
        return uri, digest, transformations

    if file_format in ("csv", "tsv", "txt", "xlsx", "json"):
        df = _load_tabular(raw_path, file_format)
        rename_map = {}
        for m in semantic.get("mapped_fields", []):
            src = m["source_column"]
            dst = m["canonical_field"]
            if src in df.columns and dst not in ("sample_measurement_column", src) and dst not in df.columns and dst not in rename_map.values():
                rename_map[src] = dst
        if rename_map:
            df = df.rename(columns=rename_map)
            transformations.append(
                {
                    "step": "canonical_column_standardization",
                    "mapping": rename_map,
                    "rationale": "Mapped equivalent biological column names to ontology-backed canonical names; numerical values untouched.",
                }
            )
        transformations.append(
            {
                "step": "canonical_parquet_conversion",
                "source_format": file_format,
                "target_format": "parquet",
                "rationale": "Converted tabular input to typed PyArrow Parquet while keeping immutable raw file archived.",
            }
        )
        with tempfile.NamedTemporaryFile(suffix=".parquet", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            df.to_parquet(tmp_path, index=False)
            uri, digest = storage.put_bytes(f"standardized/{dataset_id}/v2_standardized.parquet", tmp_path.read_bytes())
        finally:
            tmp_path.unlink(missing_ok=True)
        return uri, digest, transformations

    # Microscopy images, HDF5, FASTA -> retain lossless original + canonical JSON metadata manifest
    manifest = {
        "dataset_id": dataset_id,
        "preserved_raw_format": file_format,
        "detected_modality": inspection["detected_modality"],
        "dimensions": inspection["dimensions"],
        "metadata": inspection.get("metadata", {}),
    }
    transformations.append(
        {
            "step": "lossless_manifest_registration",
            "rationale": f"Retained original {file_format} binary/sequence data untouched and generated canonical metadata manifest.",
        }
    )
    uri, digest = storage.put_bytes(
        f"standardized/{dataset_id}/v2_manifest.json",
        json.dumps(manifest, indent=2).encode("utf-8"),
    )
    return uri, digest, transformations


def run_data_optimization_pipeline(
    *,
    dataset_id: str,
    original_filename: str,
    file_format: str,
    raw_storage_uri: str,
    storage: ObjectStorageAdapter,
    modality_hint: str = "unknown",
    species_hint: Optional[str] = None,
    user_mapping_overrides: Optional[Dict[str, str]] = None,
    confidence_threshold: float = 0.85,
) -> Dict[str, Any]:
    """Execute complete Phase 2 Data Optimization & Standardization pipeline and return traceable OptimizationReport."""
    raw_path = storage.resolve_local_path(raw_storage_uri)
    inspection = inspect_file(raw_path, file_format, modality_hint=modality_hint)
    semantic = map_columns_semantically(
        inspection.get("columns", []),
        confidence_threshold=confidence_threshold,
        user_overrides=user_mapping_overrides,
    )
    qc = run_quality_control(raw_path, inspection, semantic)
    std_uri, std_digest, transformations = standardize_dataset_file(
        dataset_id=dataset_id,
        raw_path=raw_path,
        inspection=inspection,
        semantic=semantic,
        storage=storage,
    )

    missing_info: List[str] = []
    if not species_hint and not any(m["canonical_field"] == "species" for m in semantic["mapped_fields"]):
        missing_info.append("Species annotation not explicitly specified (recommended before cross-dataset comparison).")
    if inspection["detected_modality"] == "unknown":
        missing_info.append("Biological modality could not be conclusively inferred; manual confirmation recommended.")

    requires_confirmation = (
        semantic["requires_user_confirmation"]
        or qc["qc_status"] in ("WARNING", "FAILED")
        or len(missing_info) > 0
    )

    return {
        "dataset_id": dataset_id,
        "original_file_info": {
            "filename": original_filename,
            "file_format": file_format,
            "file_size_bytes": inspection["file_size_bytes"],
            "raw_storage_uri": raw_storage_uri,
            "raw_preserved_immutable": True,
        },
        "detected_data_type": inspection["detected_modality"],
        "identified_schema": {
            "dimensions": inspection["dimensions"],
            "matrix_structure": inspection["matrix_structure"],
            "normalization_state": inspection["normalization_state"],
            "columns": inspection["columns"],
            "dtypes": inspection["dtypes"],
        },
        "semantic_mapping": semantic,
        "applied_standardizations": transformations,
        "standardized_artifact": {
            "storage_uri": std_uri,
            "sha256_digest": std_digest,
        },
        "quality_control": qc,
        "warnings": qc["warnings"],
        "errors": qc["errors"],
        "missing_information": missing_info,
        "uncertain_mappings": semantic["uncertain_mappings"],
        "requires_user_confirmation": requires_confirmation,
    }
