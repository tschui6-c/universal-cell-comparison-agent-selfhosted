"""Evidence-grounded cell & population classifier using canonical Cell Ontology marker panels and Scanpy clustering."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import anndata as ad
import numpy as np
import pandas as pd
import scanpy as sc

# Curated canonical biological marker panels anchored to Cell Ontology (CL) IDs
CANONICAL_CELL_MARKERS: Dict[str, Dict[str, Any]] = {
    "T cell": {
        "ontology_id": "CL:0000084",
        "entity_level": "cell_type",
        "markers": ["CD3D", "CD3E", "CD3G", "IL7R", "CD4", "CD8A", "CD8B", "TRAC", "LCK"],
    },
    "B cell": {
        "ontology_id": "CL:0000236",
        "entity_level": "cell_type",
        "markers": ["MS4A1", "CD79A", "CD79B", "CD19", "HLA-DRA", "BANK1", "PAX5", "IGHM"],
    },
    "Monocyte / Macrophage": {
        "ontology_id": "CL:0000576",
        "entity_level": "cell_type",
        "markers": ["CD14", "LYZ", "S100A8", "S100A9", "FCGR3A", "CSF1R", "CD68", "MARCO"],
    },
    "NK cell": {
        "ontology_id": "CL:0000623",
        "entity_level": "cell_type",
        "markers": ["NKG7", "GNLY", "KLRD1", "NCAM1", "PRF1", "GZMB"],
    },
    "Quiescent Fibroblast": {
        "ontology_id": "CL:0000057",
        "entity_level": "cell_state",
        "markers": ["DCN", "LUM", "CFD", "APOD", "VIM", "PDGFRA", "COL3A1"],
    },
    "Activated Myofibroblast": {
        "ontology_id": "CL:0000186",
        "entity_level": "cell_state",
        "markers": ["ACTA2", "COL1A1", "COL1A2", "FN1", "TAGLN", "POSTN", "LOX", "TIMP1"],
    },
    "Epithelial cell": {
        "ontology_id": "CL:0000066",
        "entity_level": "cell_type",
        "markers": ["EPCAM", "KRT8", "KRT18", "KRT19", "CDH1", "CLDN4"],
    },
    "Endothelial cell": {
        "ontology_id": "CL:0000115",
        "entity_level": "cell_type",
        "markers": ["PECAM1", "VWF", "CDH5", "KDR", "CLDN5", "ENG"],
    },
    "Neuron": {
        "ontology_id": "CL:0000540",
        "entity_level": "cell_type",
        "markers": ["RBFOX3", "MAP2", "SYN1", "TUBB3", "SNAP25", "SYT1"],
    },
    "Pluripotent Stem Cell": {
        "ontology_id": "CL:0000034",
        "entity_level": "cell_state",
        "markers": ["POU5F1", "SOX2", "NANOG", "KLF4", "LIN28A", "MYC"],
    },
}


def _score_expression_profile(gene_means: Dict[str, float], global_means: Dict[str, float]) -> List[Dict[str, Any]]:
    """Score a group's gene expression profile against canonical Cell Ontology marker panels using enrichment z-scores."""
    upper_means = {g.upper(): float(v) for g, v in gene_means.items()}
    upper_global = {g.upper(): float(v) for g, v in global_means.items()}
    results = []
    for cell_name, spec in CANONICAL_CELL_MARKERS.items():
        present = [m for m in spec["markers"] if m in upper_means]
        if not present:
            continue
        ratios = []
        matched_details = []
        for m in present:
            g_val = upper_means[m]
            bg = upper_global.get(m, 0.0)
            # Relative enrichment over dataset average
            enrich = (g_val + 1e-3) / (bg + 1e-3)
            ratios.append(enrich)
            matched_details.append({"gene": m, "group_mean": round(g_val, 3), "dataset_mean": round(bg, 3), "fold_over_bg": round(enrich, 2)})
        mean_enrich = float(np.mean(ratios))
        coverage = len(present) / len(spec["markers"])
        # Bounded evidence score combining enrichment and marker coverage
        raw_score = (min(mean_enrich, 3.0) / 3.0) * 0.72 + coverage * 0.28
        if mean_enrich < 1.05:
            raw_score *= 0.45
        confidence = round(float(np.clip(raw_score, 0.05, 0.97)), 3)
        results.append(
            {
                "proposed_label": cell_name,
                "ontology_id": spec["ontology_id"],
                "entity_level": spec["entity_level"],
                "confidence_score": confidence,
                "mean_marker_enrichment": round(mean_enrich, 3),
                "matched_markers": matched_details,
                "marker_coverage": round(coverage, 3),
            }
        )
    results.sort(key=lambda r: (r["confidence_score"], r["mean_marker_enrichment"]), reverse=True)
    return results


def _infer_bulk_sample_groups(sample_columns: List[str]) -> Dict[str, List[str]]:
    """Group bulk RNA-seq sample columns by replicate prefix (e.g., Control_Fibroblast_1 -> Control_Fibroblast)."""
    groups: Dict[str, List[str]] = {}
    for col in sample_columns:
        prefix = re.sub(r"[_\-\s]*(?:rep|r|sample|s)?\d+$", "", col, flags=re.IGNORECASE).strip("_- ")
        if not prefix:
            prefix = col
        groups.setdefault(prefix, []).append(col)
    return groups


def identify_candidates_for_dataset(
    *,
    dataset_id: str,
    dataset_name: str,
    modality: str,
    file_path: Path,
    file_format: str,
    manual_targets: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Run evidence-based cell/population identification and flag conflicts with manual user labels."""
    manual_map = {
        (t.get("group_value") or t.get("label", "")).lower(): t
        for t in (manual_targets or [])
    }
    candidates: List[Dict[str, Any]] = []

    if file_format == "h5ad" or str(file_path).endswith(".h5ad"):
        adata = ad.read_h5ad(file_path)
        work = adata.copy()
        # Normalize temporary copy for marker scoring without mutating disk data
        X_arr = work.X.toarray() if hasattr(work.X, "toarray") else np.asarray(work.X, dtype=float)
        if float(np.max(X_arr)) > 30:
            sc.pp.normalize_total(work, target_sum=1e4)
            sc.pp.log1p(work)
            X_arr = work.X.toarray() if hasattr(work.X, "toarray") else np.asarray(work.X, dtype=float)

        group_col = None
        for col in ("cell_type", "celltype", "cluster", "leiden", "condition", "group", "population"):
            if col in work.obs.columns:
                group_col = col
                break

        if group_col is None:
            # Automatic clustering via Scanpy PCA + neighbors + simple k-means/leiden fallback
            if work.n_obs >= 10 and work.n_vars >= 3:
                n_pcs = min(10, work.n_obs - 1, work.n_vars - 1)
                sc.pp.pca(work, n_comps=max(2, n_pcs))
                from sklearn.cluster import KMeans
                k = min(3, max(2, work.n_obs // 20))
                labels = KMeans(n_clusters=k, n_init=10, random_state=42).fit_predict(work.obsm["X_pca"])
                work.obs["auto_cluster"] = [f"Cluster_{i}" for i in labels]
                group_col = "auto_cluster"
            else:
                work.obs["auto_cluster"] = "Population_All"
                group_col = "auto_cluster"

        genes = [str(g) for g in work.var_names]
        global_means = dict(zip(genes, np.mean(X_arr, axis=0)))
        for grp_val in sorted(work.obs[group_col].astype(str).unique()):
            mask = (work.obs[group_col].astype(str) == grp_val).to_numpy()
            grp_means = dict(zip(genes, np.mean(X_arr[mask], axis=0)))
            scored = _score_expression_profile(grp_means, global_means)
            top = scored[0] if scored else {
                "proposed_label": grp_val,
                "ontology_id": None,
                "entity_level": "cell_cluster",
                "confidence_score": 0.45,
                "matched_markers": [],
                "mean_marker_enrichment": 1.0,
            }
            user_match = manual_map.get(grp_val.lower())
            user_label = user_match.get("label") if user_match else None
            conflict = bool(user_label and user_label.lower() not in top["proposed_label"].lower() and top["proposed_label"].lower() not in user_label.lower() and top["confidence_score"] >= 0.60)
            candidates.append(
                {
                    "dataset_id": dataset_id,
                    "cluster_or_group_key": f"{group_col}:{grp_val}",
                    "group_column": group_col,
                    "group_value": grp_val,
                    "n_observations": int(mask.sum()),
                    "proposed_label": top["proposed_label"],
                    "entity_level": top["entity_level"],
                    "ontology_id": top["ontology_id"],
                    "confidence_score": top["confidence_score"],
                    "evidence": {
                        "method": "scanpy_marker_enrichment",
                        "evidence_level": "STATISTICAL_RESULT",
                        "matched_markers": top.get("matched_markers", []),
                        "mean_marker_enrichment": top.get("mean_marker_enrichment", 1.0),
                        "cell_count": int(mask.sum()),
                    },
                    "alternative_candidates": scored[1:4] if len(scored) > 1 else [],
                    "conflicts_with_user_label": conflict,
                    "user_provided_label": user_label,
                }
            )
        return candidates

    if str(file_path).endswith(".parquet") or file_format in ("csv", "tsv", "txt", "xlsx", "json"):
        df = pd.read_parquet(file_path) if str(file_path).endswith(".parquet") else pd.read_csv(file_path)
        lower_cols = {c.lower(): c for c in df.columns}
        gene_col = lower_cols.get("gene_symbol") or lower_cols.get("gene") or lower_cols.get("gene_name") or lower_cols.get("symbol") or df.columns[0]
        numeric_cols = [c for c in df.select_dtypes(include=[np.number]).columns if c != gene_col]

        # Case A: Observations-by-features table with condition/cell_type column (e.g. spatial or tabular scRNA)
        grp_col = lower_cols.get("cell_type") or lower_cols.get("condition") or lower_cols.get("group")
        if grp_col and grp_col in df.columns and df[grp_col].nunique() >= 2 and df[grp_col].nunique() <= 20:
            for grp_val in sorted(df[grp_col].astype(str).unique()):
                sub = df[df[grp_col].astype(str) == grp_val]
                user_match = manual_map.get(grp_val.lower())
                candidates.append(
                    {
                        "dataset_id": dataset_id,
                        "cluster_or_group_key": f"{grp_col}:{grp_val}",
                        "group_column": grp_col,
                        "group_value": grp_val,
                        "n_observations": int(len(sub)),
                        "proposed_label": grp_val,
                        "entity_level": "cell_type" if "cell" in grp_col.lower() else "experimental_group",
                        "ontology_id": None,
                        "confidence_score": 0.86,
                        "evidence": {
                            "method": "metadata_group_column_extraction",
                            "evidence_level": "DIRECT_OBSERVATION",
                            "group_column": grp_col,
                            "observation_count": int(len(sub)),
                        },
                        "alternative_candidates": [],
                        "conflicts_with_user_label": False,
                        "user_provided_label": user_match.get("label") if user_match else None,
                    }
                )
            return candidates

        # Case B: Genes-by-samples bulk matrix
        if numeric_cols and modality in ("bulk_rnaseq", "proteomics", "metabolomics", "unknown"):
            groups = _infer_bulk_sample_groups(numeric_cols)
            genes = df[gene_col].astype(str).tolist()
            mat = df[numeric_cols].to_numpy(dtype=float)
            # Log2 CPM-like normalization for marker scoring
            col_sums = np.maximum(np.nansum(mat, axis=0), 1.0)
            norm_mat = np.log2((np.maximum(mat, 0.0) / col_sums) * 1e6 + 1.0) if float(np.nanmax(mat)) > 30 else mat
            global_means = dict(zip(genes, np.nanmean(norm_mat, axis=1)))
            col_to_idx = {c: i for i, c in enumerate(numeric_cols)}

            for grp_name, cols in groups.items():
                idxs = [col_to_idx[c] for c in cols]
                grp_means = dict(zip(genes, np.nanmean(norm_mat[:, idxs], axis=1)))
                scored = _score_expression_profile(grp_means, global_means) if modality == "bulk_rnaseq" else []
                top_marker = scored[0] if scored and scored[0]["confidence_score"] >= 0.55 else None
                proposed = top_marker["proposed_label"] if top_marker else grp_name
                # Preserve experimental_group distinction for bulk RNA-seq replicates!
                entity_level = "experimental_group" if modality == "bulk_rnaseq" else "cell_population"
                conf = top_marker["confidence_score"] if top_marker else 0.82
                user_match = manual_map.get(grp_name.lower())
                user_label = user_match.get("label") if user_match else None
                conflict = bool(
                    user_label
                    and top_marker
                    and user_label.lower() not in proposed.lower()
                    and proposed.lower() not in user_label.lower()
                    and conf >= 0.65
                )
                candidates.append(
                    {
                        "dataset_id": dataset_id,
                        "cluster_or_group_key": f"sample_group:{grp_name}",
                        "group_column": "sample_prefix",
                        "group_value": grp_name,
                        "sample_columns": cols,
                        "n_observations": len(cols),
                        "proposed_label": f"{grp_name} ({proposed})" if top_marker and proposed.lower() not in grp_name.lower() else grp_name,
                        "entity_level": entity_level,
                        "ontology_id": top_marker["ontology_id"] if top_marker else None,
                        "confidence_score": conf,
                        "evidence": {
                            "method": "replicate_prefix_and_marker_enrichment",
                            "evidence_level": "STATISTICAL_RESULT" if top_marker else "DIRECT_OBSERVATION",
                            "sample_columns": cols,
                            "replicate_count": len(cols),
                            "matched_markers": top_marker.get("matched_markers", []) if top_marker else [],
                        },
                        "alternative_candidates": scored[:3],
                        "conflicts_with_user_label": conflict,
                        "user_provided_label": user_label,
                    }
                )
            return candidates

    # Microscopy image / FASTA / standalone file target
    candidates.append(
        {
            "dataset_id": dataset_id,
            "cluster_or_group_key": f"dataset:{dataset_name}",
            "group_column": "dataset",
            "group_value": dataset_name,
            "n_observations": 1,
            "proposed_label": dataset_name,
            "entity_level": "experimental_group",
            "ontology_id": None,
            "confidence_score": 0.80,
            "evidence": {
                "method": "dataset_level_target",
                "evidence_level": "DIRECT_OBSERVATION",
                "modality": modality,
            },
            "alternative_candidates": [],
            "conflicts_with_user_label": False,
            "user_provided_label": None,
        }
    )
    return candidates
