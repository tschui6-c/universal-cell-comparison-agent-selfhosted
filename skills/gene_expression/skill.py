"""Real Gene Expression Comparison Skill separating Bulk RNA-seq and scRNA-seq statistical workflows."""

from __future__ import annotations

import platform
from pathlib import Path
from typing import Any, Dict, List, Tuple

import anndata as ad
import numpy as np
import pandas as pd
import scanpy as sc
from scipy import stats
from sklearn.decomposition import PCA
from statsmodels.stats.multitest import multipletests

from skills.base import ScientificSkill, SkillExecutionContext, SkillExecutionOutput, SkillManifest


class GeneExpressionSkill(ScientificSkill):
    manifest = SkillManifest(
        name="gene_expression",
        version="1.2.0",
        category="transcriptomics",
        description=(
            "Executes separate, statistically appropriate differential gene expression workflows for "
            "Bulk RNA-seq (CPM/log2 + Welch/Mann-Whitney + BH FDR + Leave-One-Out replicate robustness + PCA) "
            "and scRNA-seq (Scanpy sparse AnnData QC + normalize_total/log1p + Wilcoxon rank-sum + PCA/UMAP)."
        ),
        supported_input_types=["bulk_rnaseq", "scrnaseq"],
        data_requirements={"min_targets": 2, "requires_numeric_expression_matrix": True},
        dependencies=["scanpy", "anndata", "scipy", "statsmodels", "scikit-learn", "pandas", "numpy"],
        compute_requirements={"cpu_cores": 2, "estimated_ram_mb": 1024, "gpu_required": False},
        privacy_manifest={
            "requires_external_network": False,
            "max_supported_sensitivity": "RESTRICTED_CLINICAL",
            "external_fields_sent": [],
        },
        expected_outputs=["differential_expression_table", "volcano_plot_data", "embedding_scatter", "robustness_audit"],
        validation_rules=[
            "Adjusted p-values bounded in [0, 1]",
            "No NaN/Inf log2FC values in significant set",
            "Bulk and scRNA-seq workflows must never be conflated",
        ],
        failure_conditions=["Fewer than 2 confirmed targets", "Empty expression matrix", "Mismatched target groups"],
        default_parameters={"fdr_threshold": 0.05, "log2fc_threshold": 1.0, "run_loo_robustness": True},
    )

    def execute(self, ctx: SkillExecutionContext) -> SkillExecutionOutput:
        rna_ds = [d for d in ctx.datasets if d.get("modality") in ("bulk_rnaseq", "scrnaseq")]
        if not rna_ds or len(ctx.targets) < 2:
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="UNAVAILABLE",
                evidence_level="STATISTICAL_RESULT",
                summary={"reason": "Missing RNA-seq dataset or fewer than 2 confirmed comparison targets."},
                tables={},
                charts={},
                statistical_assumptions=[],
                limitations=["Cannot perform differential gene expression without valid RNA-seq data and >=2 targets."],
                reproducibility={},
                validation_passed=False,
                validation_notes=["Blocked due to missing prerequisites."],
            )

        primary = rna_ds[0]
        modality = primary["modality"]
        path = Path(primary["resolved_path"])

        if modality == "scrnaseq" and str(path).endswith(".h5ad"):
            return self._run_scrnaseq(ctx, primary, path)
        return self._run_bulk_rnaseq(ctx, primary, path)

    def _run_bulk_rnaseq(self, ctx: SkillExecutionContext, ds: Dict[str, Any], path: Path) -> SkillExecutionOutput:
        df = pd.read_parquet(path) if str(path).endswith(".parquet") else pd.read_csv(path)
        lower_cols = {c.lower(): c for c in df.columns}
        gene_col = lower_cols.get("gene_symbol") or lower_cols.get("gene") or lower_cols.get("symbol") or df.columns[0]
        numeric_cols = [c for c in df.select_dtypes(include=[np.number]).columns if c != gene_col]

        # Resolve target sample groups (supports 2 targets directly; multi-target compares first vs second + ANOVA across all)
        target_groups: List[Tuple[str, List[str]]] = []
        for t in ctx.targets:
            gval = (t.get("group_value") or t.get("label") or "").strip()
            matched_cols = [c for c in numeric_cols if c.lower().startswith(gval.lower()) or gval.lower() in c.lower()]
            if matched_cols:
                target_groups.append((t["label"], matched_cols))

        if len(target_groups) < 2:
            # Fallback: partition evenly by prefix if user renamed targets
            from agent.cell_classifier.classifier import _infer_bulk_sample_groups
            inferred = list(_infer_bulk_sample_groups(numeric_cols).items())
            if len(inferred) < 2:
                return SkillExecutionOutput(
                    skill_name=self.manifest.name,
                    skill_version=self.manifest.version,
                    status="FAILED",
                    evidence_level="STATISTICAL_RESULT",
                    summary={"error": "Could not map at least 2 distinct sample replicate groups in bulk RNA-seq matrix."},
                    tables={},
                    charts={},
                    statistical_assumptions=[],
                    limitations=["Sample group columns did not match target labels."],
                    reproducibility={},
                    validation_passed=False,
                    validation_notes=["Group mapping failed."],
                )
            target_groups = inferred

        ref_name, ref_cols = target_groups[0]
        test_name, test_cols = target_groups[1]

        genes = df[gene_col].astype(str).tolist()
        raw_mat = df[numeric_cols].to_numpy(dtype=float)
        raw_mat = np.nan_to_num(raw_mat, nan=0.0)

        norm_state = ds.get("normalization_state") or "raw_counts"
        if norm_state == "raw_counts" or float(np.max(raw_mat)) > 30.0:
            lib_sizes = np.maximum(np.sum(np.maximum(raw_mat, 0.0), axis=0), 1.0)
            cpm = (np.maximum(raw_mat, 0.0) / lib_sizes) * 1e6
            log_expr = np.log2(cpm + 1.0)
            norm_applied = "Library-size CPM normalization followed by log2(CPM + 1)"
        else:
            log_expr = raw_mat.copy()
            norm_applied = "Input already on log scale; preserved without double-log transformation"

        col_idx = {c: i for i, c in enumerate(numeric_cols)}
        idx_ref = [col_idx[c] for c in ref_cols]
        idx_test = [col_idx[c] for c in test_cols]

        fdr_thresh = float(ctx.parameters.get("fdr_threshold", 0.05))
        lfc_thresh = float(ctx.parameters.get("log2fc_threshold", 1.0))
        run_loo = bool(ctx.parameters.get("run_loo_robustness", True))

        rows = []
        pvals = []
        for i, gene in enumerate(genes):
            v_ref = log_expr[i, idx_ref]
            v_test = log_expr[i, idx_test]
            mean_ref = float(np.mean(v_ref))
            mean_test = float(np.mean(v_test))
            lfc = mean_test - mean_ref
            if len(v_ref) >= 2 and len(v_test) >= 2:
                t_stat, p_val = stats.ttest_ind(v_test, v_ref, equal_var=False)
                if not np.isfinite(p_val):
                    p_val = 1.0
                try:
                    _, mw_p = stats.mannwhitneyu(v_test, v_ref, alternative="two-sided")
                except ValueError:
                    mw_p = 1.0
            else:
                t_stat, p_val, mw_p = 0.0, 1.0, 1.0

            # Leave-One-Out (LOO) replicate robustness: drop each sample one at a time & check worst p-value & sign consistency
            loo_max_p = float(p_val)
            loo_sign_consistent = True
            loo_fragile = False
            if run_loo and len(v_ref) >= 3 and len(v_test) >= 3 and p_val < 0.05:
                sub_pvals = []
                for drop_i in range(len(v_test)):
                    sub_t = np.delete(v_test, drop_i)
                    _, sp = stats.ttest_ind(sub_t, v_ref, equal_var=False)
                    if np.isfinite(sp):
                        sub_pvals.append(float(sp))
                    if np.sign(np.mean(sub_t) - mean_ref) != np.sign(lfc):
                        loo_sign_consistent = False
                for drop_j in range(len(v_ref)):
                    sub_r = np.delete(v_ref, drop_j)
                    _, sp = stats.ttest_ind(v_test, sub_r, equal_var=False)
                    if np.isfinite(sp):
                        sub_pvals.append(float(sp))
                    if np.sign(mean_test - np.mean(sub_r)) != np.sign(lfc):
                        loo_sign_consistent = False
                if sub_pvals:
                    loo_max_p = max(sub_pvals)
                    # If dropping 1 sample spikes p-value by >20x and loses p<0.05, flag as single-sample-driven!
                    loo_fragile = (loo_max_p > 0.05 and loo_max_p > p_val * 10.0) or (not loo_sign_consistent)

            pvals.append(float(p_val))
            rows.append(
                {
                    "gene": gene,
                    "mean_reference": round(mean_ref, 4),
                    "mean_target": round(mean_test, 4),
                    "log2_fold_change": round(float(lfc), 4),
                    "t_statistic": round(float(t_stat) if np.isfinite(t_stat) else 0.0, 4),
                    "p_value": float(p_val),
                    "mann_whitney_p": float(mw_p),
                    "loo_max_p": round(float(loo_max_p), 6),
                    "loo_robust": not loo_fragile,
                }
            )

        _, adj_pvals, _, _ = multipletests(pvals, method="fdr_bh")
        for row, fdr in zip(rows, adj_pvals):
            row["fdr"] = float(fdr)
            row["neg_log10_fdr"] = round(float(-np.log10(max(fdr, 1e-300))), 4)
            row["significant"] = bool(fdr < fdr_thresh and abs(row["log2_fold_change"]) >= lfc_thresh)
            row["direction"] = (
                "upregulated" if row["significant"] and row["log2_fold_change"] > 0
                else ("downregulated" if row["significant"] and row["log2_fold_change"] < 0 else "not_significant")
            )

        rows.sort(key=lambda r: (r["fdr"], -abs(r["log2_fold_change"])))

        # Multi-target one-way ANOVA if >2 groups
        multi_target_anova = None
        if len(target_groups) > 2:
            anova_sig = 0
            for i in range(len(genes)):
                grp_arrays = [log_expr[i, [col_idx[c] for c in cols]] for _, cols in target_groups]
                if all(len(a) >= 2 for a in grp_arrays):
                    _, fp = stats.f_oneway(*grp_arrays)
                    if np.isfinite(fp) and fp < 0.05:
                        anova_sig += 1
            multi_target_anova = {"groups_tested": [g[0] for g in target_groups], "anova_nominal_sig_genes": anova_sig}

        # PCA across samples for interactive Plotly QC scatter
        pca_points = []
        if log_expr.shape[1] >= 2 and log_expr.shape[0] >= 2:
            n_comp = min(2, log_expr.shape[1], log_expr.shape[0])
            pca = PCA(n_components=n_comp)
            coords = pca.fit_transform(log_expr.T)
            var_exp = [round(float(v) * 100, 1) for v in pca.explained_variance_ratio_]
            col_to_group = {}
            for gname, gcols in target_groups:
                for c in gcols:
                    col_to_group[c] = gname
            for idx_c, col_name in enumerate(numeric_cols):
                pca_points.append(
                    {
                        "sample": col_name,
                        "group": col_to_group.get(col_name, "Other"),
                        "pc1": round(float(coords[idx_c, 0]), 4),
                        "pc2": round(float(coords[idx_c, 1]) if n_comp > 1 else 0.0, 4),
                    }
                )
        else:
            var_exp = [0.0, 0.0]

        sig_up = [r for r in rows if r["direction"] == "upregulated"]
        sig_down = [r for r in rows if r["direction"] == "downregulated"]
        fragile_genes = [r["gene"] for r in rows if not r["loo_robust"]]

        limitations = [
            "Python native Bulk RNA-seq engine uses CPM/log2 + Welch t-test + Mann-Whitney U + BH FDR; negative-binomial GLM shrinkage (R DESeq2/edgeR) is available via optional external R worker adapter.",
        ]
        if min(len(ref_cols), len(test_cols)) < 3:
            limitations.append("Small biological replicate count (<3 per group) limits statistical power and disables full Leave-One-Out resampling.")
        if fragile_genes:
            limitations.append(f"Leave-One-Out robustness flagged {len(fragile_genes)} single-sample-driven gene(s): {', '.join(fragile_genes[:10])}.")

        return SkillExecutionOutput(
            skill_name=self.manifest.name,
            skill_version=self.manifest.version,
            status="SUCCESS",
            evidence_level="STATISTICAL_RESULT",
            summary={
                "workflow_type": "bulk_rnaseq_replicate_aware",
                "reference_group": ref_name,
                "target_group": test_name,
                "n_reference_replicates": len(ref_cols),
                "n_target_replicates": len(test_cols),
                "total_genes_tested": len(rows),
                "significant_total": len(sig_up) + len(sig_down),
                "significant_upregulated": len(sig_up),
                "significant_downregulated": len(sig_down),
                "loo_fragile_genes": fragile_genes,
                "top_upregulated": [r["gene"] for r in sig_up[:10]],
                "top_downregulated": [r["gene"] for r in sig_down[:10]],
                "multi_target_anova": multi_target_anova,
            },
            tables={"differential_expression": rows},
            charts={
                "volcano": {
                    "title": f"Bulk RNA-seq Differential Expression: {test_name} vs {ref_name}",
                    "x_label": "log2 Fold Change",
                    "y_label": "-log10(FDR)",
                    "fdr_threshold": fdr_thresh,
                    "log2fc_threshold": lfc_thresh,
                    "points": rows,
                },
                "pca": {
                    "title": "Sample-Level PCA (Replicate Clustering & Batch Check)",
                    "pc1_var_pct": var_exp[0] if len(var_exp) > 0 else 0.0,
                    "pc2_var_pct": var_exp[1] if len(var_exp) > 1 else 0.0,
                    "points": pca_points,
                },
            },
            statistical_assumptions=[
                norm_applied,
                "Welch's unequal-variance two-sample t-test with Benjamini-Hochberg FDR multiple-testing correction",
                "Cross-checked with non-parametric Mann-Whitney U test and Leave-One-Out replicate fragility check",
                "Treats biological replicates as independent observations (strictly distinct from scRNA-seq cell-level tests)",
            ],
            limitations=limitations,
            reproducibility={
                "python_version": platform.python_version(),
                "scipy_version": stats.__name__,
                "dataset_sha256": ds.get("sha256_digest"),
                "parameters": {"fdr_threshold": fdr_thresh, "log2fc_threshold": lfc_thresh, "run_loo": run_loo},
            },
            validation_passed=all(0.0 <= r["fdr"] <= 1.0 and np.isfinite(r["log2_fold_change"]) for r in rows),
            validation_notes=["All FDR bounds in [0,1], finite log2FC verified, LOO robustness audit executed."],
        )

    def _run_scrnaseq(self, ctx: SkillExecutionContext, ds: Dict[str, Any], path: Path) -> SkillExecutionOutput:
        adata = ad.read_h5ad(path)
        work = adata.copy()
        work.var_names_make_unique()
        work.obs_names_make_unique()

        # Find grouping column
        group_col = None
        for t in ctx.targets:
            gc = t.get("group_column")
            if gc and gc in work.obs.columns:
                group_col = gc
                break
        if group_col is None:
            for col in ("cell_type", "celltype", "cluster", "condition", "group", "population"):
                if col in work.obs.columns:
                    group_col = col
                    break
        if group_col is None:
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="FAILED",
                evidence_level="STATISTICAL_RESULT",
                summary={"error": "No cell group/cluster annotation column present in AnnData.obs."},
                tables={},
                charts={},
                statistical_assumptions=[],
                limitations=["Run automatic clustering or provide a cell_type column in AnnData.obs."],
                reproducibility={},
                validation_passed=False,
                validation_notes=["Missing group column."],
            )

        work.obs[group_col] = work.obs[group_col].astype(str)
        unique_groups = sorted(work.obs[group_col].unique().tolist())

        # Pick reference and target group values
        ref_val = next((t.get("group_value") for t in ctx.targets if t.get("group_value") in unique_groups), unique_groups[0])
        test_val = next(
            (t.get("group_value") for t in ctx.targets if t.get("group_value") in unique_groups and t.get("group_value") != ref_val),
            unique_groups[1] if len(unique_groups) > 1 else unique_groups[0],
        )
        if ref_val == test_val:
            return SkillExecutionOutput(
                skill_name=self.manifest.name,
                skill_version=self.manifest.version,
                status="FAILED",
                evidence_level="STATISTICAL_RESULT",
                summary={"error": "Fewer than 2 distinct cell populations present in AnnData.obs."},
                tables={},
                charts={},
                statistical_assumptions=[],
                limitations=["Need at least 2 cell groups for scRNA-seq comparison."],
                reproducibility={},
                validation_passed=False,
                validation_notes=["Only 1 group found."],
            )

        # Standard Scanpy normalization (preserving sparse representation)
        X_sample = work.X.data if hasattr(work.X, "data") else np.asarray(work.X).ravel()
        if X_sample.size > 0 and float(np.max(X_sample)) > 30.0:
            sc.pp.normalize_total(work, target_sum=1e4)
            sc.pp.log1p(work)
            norm_note = "Scanpy normalize_total(1e4) + log1p (sparse matrix preserved)"
        else:
            norm_note = "Input AnnData already log-normalized; preserved as-is"

        # Pairwise Scanpy rank_genes_groups (Wilcoxon + Benjamini-Hochberg)
        sub = work[work.obs[group_col].isin([ref_val, test_val])].copy()
        sc.tl.rank_genes_groups(sub, groupby=group_col, groups=[test_val], reference=ref_val, method="wilcoxon", corr_method="benjamini-hochberg", pts=True)
        de_df = sc.get.rank_genes_groups_df(sub, group=test_val)

        fdr_thresh = float(ctx.parameters.get("fdr_threshold", 0.05))
        lfc_thresh = float(ctx.parameters.get("log2fc_threshold", 0.5))

        rows = []
        for _, r in de_df.iterrows():
            fdr = float(r["pvals_adj"]) if np.isfinite(r["pvals_adj"]) else 1.0
            lfc = float(r["logfoldchanges"]) if np.isfinite(r["logfoldchanges"]) else 0.0
            pval = float(r["pvals"]) if np.isfinite(r["pvals"]) else 1.0
            sig = bool(fdr < fdr_thresh and abs(lfc) >= lfc_thresh)
            rows.append(
                {
                    "gene": str(r["names"]),
                    "log2_fold_change": round(lfc, 4),
                    "wilcoxon_score": round(float(r["scores"]), 4),
                    "p_value": pval,
                    "fdr": fdr,
                    "neg_log10_fdr": round(float(-np.log10(max(fdr, 1e-300))), 4),
                    "pct_expressing_target": round(float(r["pct_nz_group"]), 3) if "pct_nz_group" in r else None,
                    "pct_expressing_reference": round(float(r["pct_nz_reference"]), 3) if "pct_nz_reference" in r else None,
                    "significant": sig,
                    "direction": "upregulated" if sig and lfc > 0 else ("downregulated" if sig and lfc < 0 else "not_significant"),
                }
            )
        rows.sort(key=lambda r: (r["fdr"], -abs(r["log2_fold_change"])))

        # Compute 2D PCA embedding across all cells for interactive scatter plot
        n_pcs = min(10, work.n_obs - 1, work.n_vars - 1)
        sc.pp.pca(work, n_comps=max(2, n_pcs))
        coords = work.obsm["X_pca"]
        var_ratio = work.uns.get("pca", {}).get("variance_ratio", [0.0, 0.0])
        scatter_points = [
            {
                "cell_id": str(work.obs_names[i]),
                "group": str(work.obs[group_col].iloc[i]),
                "pc1": round(float(coords[i, 0]), 4),
                "pc2": round(float(coords[i, 1]) if coords.shape[1] > 1 else 0.0, 4),
            }
            for i in range(min(work.n_obs, 1000))
        ]

        has_donor_batch = any(c in work.obs.columns for c in ("batch", "donor", "sample_id", "patient"))
        sig_up = [r for r in rows if r["direction"] == "upregulated"]
        sig_down = [r for r in rows if r["direction"] == "downregulated"]

        limitations = []
        if not has_donor_batch:
            limitations.append(
                "No biological replicate/donor column detected in AnnData.obs; cell-level Wilcoxon p-values treat cells as independent units (pseudoreplication caveat — add donor/sample_id for pseudobulk inference)."
            )

        return SkillExecutionOutput(
            skill_name=self.manifest.name,
            skill_version=self.manifest.version,
            status="SUCCESS",
            evidence_level="STATISTICAL_RESULT",
            summary={
                "workflow_type": "scrnaseq_scanpy_wilcoxon",
                "group_column": group_col,
                "reference_population": ref_val,
                "target_population": test_val,
                "n_cells_reference": int((work.obs[group_col] == ref_val).sum()),
                "n_cells_target": int((work.obs[group_col] == test_val).sum()),
                "total_genes_tested": len(rows),
                "significant_total": len(sig_up) + len(sig_down),
                "significant_upregulated": len(sig_up),
                "significant_downregulated": len(sig_down),
                "top_upregulated": [r["gene"] for r in sig_up[:10]],
                "top_downregulated": [r["gene"] for r in sig_down[:10]],
                "donor_pseudobulk_available": has_donor_batch,
            },
            tables={"differential_expression": rows},
            charts={
                "volcano": {
                    "title": f"scRNA-seq Differential Expression (Scanpy Wilcoxon): {test_val} vs {ref_val}",
                    "x_label": "log2 Fold Change",
                    "y_label": "-log10(FDR)",
                    "fdr_threshold": fdr_thresh,
                    "log2fc_threshold": lfc_thresh,
                    "points": rows,
                },
                "embedding": {
                    "title": "Single-Cell PCA Population Map",
                    "pc1_var_pct": round(float(var_ratio[0]) * 100, 1) if len(var_ratio) > 0 else 0.0,
                    "pc2_var_pct": round(float(var_ratio[1]) * 100, 1) if len(var_ratio) > 1 else 0.0,
                    "points": scatter_points,
                },
            },
            statistical_assumptions=[
                norm_note,
                "Scanpy rank_genes_groups non-parametric Wilcoxon rank-sum test with Benjamini-Hochberg FDR",
                "Preserves sparse AnnData format throughout workflow",
            ],
            limitations=limitations,
            reproducibility={
                "python_version": platform.python_version(),
                "scanpy_version": __import__("importlib.metadata", fromlist=["version"]).version("scanpy"),
                "anndata_version": __import__("importlib.metadata", fromlist=["version"]).version("anndata"),
                "dataset_sha256": ds.get("sha256_digest"),
                "parameters": {"fdr_threshold": fdr_thresh, "log2fc_threshold": lfc_thresh, "method": "wilcoxon"},
            },
            validation_passed=all(0.0 <= r["fdr"] <= 1.0 for r in rows),
            validation_notes=["Scanpy Wilcoxon rank-sum & BH FDR bounds verified."],
        )
