"""File inspection module supporting CSV, TSV, TXT, XLSX, JSON, H5AD, HDF5, FASTA, and Microscopy images."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import anndata as ad
import h5py
import numpy as np
import pandas as pd
import polars as pl
from PIL import Image


def _detect_numeric_scale(values: np.ndarray) -> str:
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return "empty"
    min_v = float(np.min(finite))
    max_v = float(np.max(finite))
    if min_v < 0:
        return "zscore_or_log_ratio"
    # Check if values look like non-negative raw integer counts
    frac = np.abs(finite - np.round(finite))
    if float(np.mean(frac < 1e-6)) > 0.98 and max_v >= 20:
        return "raw_counts"
    if max_v <= 25.0:
        return "log_normalized"
    return "normalized_continuous_tpm_or_intensity"


def _load_tabular(path: Path, file_format: str) -> pd.DataFrame:
    if file_format == "csv":
        try:
            return pl.read_csv(path, infer_schema_length=1000).to_pandas()
        except Exception:
            return pd.read_csv(path)
    if file_format in ("tsv", "txt"):
        sep = "\t"
        first_line = path.read_text(encoding="utf-8", errors="ignore").splitlines()[0] if path.stat().st_size > 0 else ""
        if "\t" not in first_line and "," in first_line:
            sep = ","
        return pd.read_csv(path, sep=sep)
    if file_format == "xlsx":
        return pd.read_excel(path)
    if file_format == "json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return pd.DataFrame(raw)
        if isinstance(raw, dict):
            for k in ("data", "records", "rows", "matrix"):
                if isinstance(raw.get(k), list):
                    return pd.DataFrame(raw[k])
            return pd.DataFrame([raw])
    raise ValueError(f"Format '{file_format}' is not tabular.")


def inspect_file(path: Path, file_format: str, modality_hint: str = "unknown") -> Dict[str, Any]:
    """Inspect biological dataset file structure, dimensions, columns, missing values, duplicates, and modality."""
    file_size = path.stat().st_size

    if file_format == "h5ad":
        adata = ad.read_h5ad(path)
        X = adata.X
        is_sparse = not isinstance(X, np.ndarray)
        sample_vals = X.data[:50000] if is_sparse else np.asarray(X).ravel()[:50000]
        scale = _detect_numeric_scale(np.asarray(sample_vals, dtype=float))
        n_obs, n_vars = adata.shape
        obs_cols = list(adata.obs.columns)
        var_cols = list(adata.var.columns)
        dup_obs = int(adata.obs_names.duplicated().sum())
        dup_vars = int(adata.var_names.duplicated().sum())
        modality = "spatial_transcriptomics" if ("spatial" in adata.obsm or {"x", "y"}.issubset({c.lower() for c in obs_cols})) else "scrnaseq"
        if modality_hint and modality_hint != "unknown":
            modality = modality_hint
        return {
            "file_format": file_format,
            "file_size_bytes": file_size,
            "detected_modality": modality,
            "dimensions": {"n_cells": int(n_obs), "n_genes": int(n_vars)},
            "matrix_structure": "sparse_csr_csc" if is_sparse else "dense_matrix",
            "normalization_state": scale,
            "columns": obs_cols,
            "var_columns": var_cols,
            "dtypes": {c: str(adata.obs[c].dtype) for c in obs_cols},
            "missing_values_total": int(adata.obs.isna().sum().sum()),
            "duplicate_records": dup_obs + dup_vars,
            "duplicate_obs": dup_obs,
            "duplicate_vars": dup_vars,
            "metadata": {
                "uns_keys": list(adata.uns.keys()),
                "obsm_keys": list(adata.obsm.keys()),
                "layers": list(adata.layers.keys()),
                "sample_obs_preview": adata.obs.head(3).astype(str).to_dict(orient="records"),
            },
        }

    if file_format == "hdf5":
        keys: List[str] = []
        shapes: Dict[str, Any] = {}
        with h5py.File(path, "r") as hf:
            def _visit(name, obj):
                keys.append(name)
                if isinstance(obj, h5py.Dataset):
                    shapes[name] = {"shape": list(obj.shape), "dtype": str(obj.dtype)}
            hf.visititems(_visit)
        return {
            "file_format": file_format,
            "file_size_bytes": file_size,
            "detected_modality": modality_hint if modality_hint != "unknown" else "scrnaseq",
            "dimensions": {"datasets_count": len(shapes)},
            "matrix_structure": "hdf5_hierarchical",
            "normalization_state": "unknown",
            "columns": keys[:50],
            "dtypes": {k: v["dtype"] for k, v in list(shapes.items())[:30]},
            "missing_values_total": 0,
            "duplicate_records": 0,
            "metadata": {"hdf5_datasets": shapes},
        }

    if file_format == "fasta":
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        headers, lengths = [], []
        cur_len = 0
        gc_count = 0
        total_bp = 0
        for line in lines:
            s = line.strip()
            if not s:
                continue
            if s.startswith(">"):
                if headers:
                    lengths.append(cur_len)
                headers.append(s[1:].split()[0])
                cur_len = 0
            else:
                cur_len += len(s)
                total_bp += len(s)
                upper = s.upper()
                gc_count += upper.count("G") + upper.count("C")
        if headers:
            lengths.append(cur_len)
        return {
            "file_format": file_format,
            "file_size_bytes": file_size,
            "detected_modality": "fasta_sequence",
            "dimensions": {"n_sequences": len(headers), "total_residues": total_bp},
            "matrix_structure": "sequence_records",
            "normalization_state": "not_applicable",
            "columns": ["sequence_id", "sequence"],
            "dtypes": {"sequence_id": "string", "sequence": "string"},
            "missing_values_total": 0,
            "duplicate_records": len(headers) - len(set(headers)),
            "metadata": {
                "mean_length": float(np.mean(lengths)) if lengths else 0.0,
                "gc_fraction": round(gc_count / total_bp, 4) if total_bp else 0.0,
                "sample_headers": headers[:10],
            },
        }

    if file_format.startswith("image_"):
        with Image.open(path) as img:
            arr = np.asarray(img.convert("L"), dtype=float)
            return {
                "file_format": file_format,
                "file_size_bytes": file_size,
                "detected_modality": "microscopy_image",
                "dimensions": {"width_px": int(img.width), "height_px": int(img.height), "mode": img.mode},
                "matrix_structure": "2d_image_raster",
                "normalization_state": "pixel_intensity",
                "columns": ["pixel_intensity"],
                "dtypes": {"pixel_intensity": str(arr.dtype)},
                "missing_values_total": 0,
                "duplicate_records": 0,
                "metadata": {
                    "mean_intensity": round(float(arr.mean()), 2),
                    "std_intensity": round(float(arr.std()), 2),
                    "min_intensity": float(arr.min()),
                    "max_intensity": float(arr.max()),
                },
            }

    # Tabular: CSV / TSV / TXT / XLSX / JSON
    df = _load_tabular(path, file_format)
    cols = [str(c) for c in df.columns]
    lower_cols = {c.lower() for c in cols}
    numeric_df = df.select_dtypes(include=[np.number])
    scale = _detect_numeric_scale(numeric_df.to_numpy(dtype=float)) if not numeric_df.empty else "non_numeric"

    # Modality heuristic detection
    modality = modality_hint if modality_hint and modality_hint != "unknown" else "unknown"
    if modality == "unknown":
        if {"x", "y"}.issubset(lower_cols) or {"spatial_x", "spatial_y"}.issubset(lower_cols) or {"coord_x", "coord_y"}.issubset(lower_cols):
            modality = "spatial_transcriptomics"
        elif any(k in lower_cols for k in ("protein_id", "uniprot", "uniprot_id", "protein", "protein_name")):
            modality = "proteomics"
        elif any(k in lower_cols for k in ("metabolite", "metabolite_id", "hmdb_id", "compound")):
            modality = "metabolomics"
        elif any(k in lower_cols for k in ("assay_metric", "proliferation_rate", "migration_speed", "viability_pct")):
            modality = "functional_assay"
        elif any(k in lower_cols for k in ("cell_id", "barcode", "cell_barcode")) and len(df) >= 20:
            modality = "scrnaseq"
        elif any(k in lower_cols for k in ("gene", "gene_symbol", "gene_name", "symbol", "hgnc_symbol", "gene_id")) or numeric_df.shape[1] >= 2:
            modality = "bulk_rnaseq"

    # Detect orientation for tabular expression matrices
    orientation = "long_or_metadata_table"
    if modality == "bulk_rnaseq" and any(k in lower_cols for k in ("gene", "gene_symbol", "gene_name", "symbol", "gene_id")):
        orientation = "genes_by_samples"
    elif any(k in lower_cols for k in ("sample_id", "cell_id", "barcode")) and numeric_df.shape[1] >= 5:
        orientation = "observations_by_features"

    missing_per_col = {str(k): int(v) for k, v in df.isna().sum().to_dict().items() if int(v) > 0}
    dup_rows = int(df.duplicated().sum())
    first_col_dups = int(df.iloc[:, 0].duplicated().sum()) if df.shape[1] > 0 else 0

    return {
        "file_format": file_format,
        "file_size_bytes": file_size,
        "detected_modality": modality,
        "dimensions": {"rows": int(df.shape[0]), "columns": int(df.shape[1]), "numeric_columns": int(numeric_df.shape[1])},
        "matrix_structure": orientation,
        "normalization_state": scale,
        "columns": cols,
        "dtypes": {str(c): str(df[c].dtype) for c in df.columns},
        "missing_values_total": int(df.isna().sum().sum()),
        "missing_by_column": missing_per_col,
        "duplicate_records": dup_rows,
        "duplicate_primary_keys": first_col_dups,
        "metadata": {
            "sample_preview": df.head(3).fillna("").astype(str).to_dict(orient="records"),
        },
    }
