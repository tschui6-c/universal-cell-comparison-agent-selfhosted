"""Metabolic Comparison Skill supporting direct metabolomics AND explicitly labeled transcriptomic metabolic inference."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

from agent.cell_classifier.classifier import _infer_bulk_sample_groups
from skills.base import ScientificSkill, SkillExecutionContext, SkillExecutionOutput, SkillManifest

METABOLIC_GENE_MODULES = {
    "Glycolysis": ["HK2", "LDHA", "PKM", "PFKP", "GAPDH", "ENO1", "SLC2A1", "ALDOA", "PGK1"],
    "Mitochondrial OXPHOS & Bioenergetics": ["PPARGC1A", "NDUFA1", "NDUFB8", "COX4I1", "ATP5F1A", "SDHA", "UQCRC1", "MT-CO1", "MT-ND1"],
    "Fatty Acid Oxidation & Lipid Metabolism": ["CPT1A", "ACADM", "PPARG", "FABP4", "FASN", "ACLY", "LPL", "APOD"],
    "Redox & Mitochondrial Stress": ["SOD2", "CAT", "GPX1", "PRDX1", "NRF2", "NFE2L2", "GCLC"],
}


class MetabolismSkill(ScientificSkill):
    manifest = SkillManifest(
        name="metabolism",
        version="1.0.0",
        category="metabolism",
        description=(
            "Compares direct metabolite abundances when metabolomics data is present, or computes enzyme/mitochondrial "
            "metabolic shift scores from transcriptomics (explicitly labeled as indirect prediction)."
        ),
        supported_input_types=["metabolomics", "bulk_rnaseq", "scrnaseq"],
        data_requirements={"requires_metabolomics_or_rnaseq": True},
        dependencies=["numpy", "scipy", "pandas"],
        compute_requirements={"cpu_cores": 1, "estimated_ram_mb": 256, "gpu_required": False},
        privacy_manifest={"requires_external_network": False, "max_supported_sensitivity": "RESTRICTED_CLINICAL", "external_fields_sent": []},
        expected_outputs=["metabolic_modules_summary"],
        validation_rules=["Indirect transcriptomic inference must never be labeled DIRECT_OBSERVATION"],
        failure_conditions=["Neither metabolomics nor RNA-seq data available"],
        default_parameters={},
    )

    def execute(self, ctx: SkillExecutionContext) -> SkillExecutionOutput:
        met_ds = [d for d in ctx.datasets if d.get("modality") == "metabolomics"]
        if met_ds:
            ds = met_ds[0]
            p = Path(ds["resolved_path"])
            df = pd.read_parquet(p) if str(p).endswith(".parquet") else pd.read_csv(p)
            id_col = df.columns[0]
            num_cols = [c for c in df.select_dtypes(include=[np.number]).columns if c != id_col]
            groups = list(_infer_bulk_sample_groups(num_cols).items())
            if len(groups) < 2:
                return SkillExecutionOutput(
                    skill_name=self.manifest.name, skill_version=self.manifest.version, status="FAILED",
                    evidence_level="DIRECT_OBSERVATION", summary={"error": "Need >=2 groups in metabolomics dataset."},
                    tables={}, charts={}, statistical_assumptions=[], limitations=[], reproducibility={}, validation_passed=False,
                )
            (g1, c1), (g2, c2) = groups[0], groups[1]
            rows, pvals = [], []
            for _, r in df.iterrows():
                v1 = np.log2(np.maximum(r[c1].to_numpy(dtype=float), 0.0) + 1.0)
                v2 = np.log2(np.maximum(r[c2].to_numpy(dtype=float), 0.0) + 1.0)
                lfc = float(np.mean(v2) - np.mean(v1))
                _, pv = stats.ttest_ind(v2, v1, equal_var=False) if len(v1) >= 2 and len(v2) >= 2 else (0.0, 1.0)
                pv = float(pv) if np.isfinite(pv) else 1.0
                pvals.append(pv)
                rows.append({"metabolite": str(r[id_col]), "log2_fold_change": round(lfc, 4), "p_value": pv})
            _, fdrs, _, _ = multipletests(pvals, method="fdr_bh")
            for row, f in zip(rows, fdrs):
                row["fdr"] = float(f)
            return SkillExecutionOutput(
                skill_name=self.manifest.name, skill_version=self.manifest.version, status="SUCCESS",
                evidence_level="STATISTICAL_RESULT",
                summary={"mode": "direct_metabolomics", "reference_group": g1, "target_group": g2, "metabolites_tested": len(rows)},
                tables={"differential_metabolites": rows}, charts={},
                statistical_assumptions=["Direct metabolite measurement log2(x+1) + Welch t-test + BH FDR"],
                limitations=[], reproducibility={"dataset_sha256": ds.get("sha256_digest")}, validation_passed=True,
            )

        # Fallback: indirect metabolic pathway inference from gene_expression DE table (strictly labeled!)
        de_res = ctx.prior_results.get("gene_expression")
        if not de_res or de_res.get("status") != "SUCCESS":
            return SkillExecutionOutput(
                skill_name=self.manifest.name, skill_version=self.manifest.version, status="UNAVAILABLE",
                evidence_level="AI_HYPOTHESIS",
                summary={"reason": "No metabolomics data or upstream differential expression available."},
                tables={}, charts={}, statistical_assumptions=[], limitations=["Metabolic data missing."],
                reproducibility={}, validation_passed=False,
            )

        de_map = {str(r["gene"]).upper(): r for r in de_res.get("tables", {}).get("differential_expression", [])}
        module_rows = []
        for mod_name, genes in METABOLIC_GENE_MODULES.items():
            matched = [de_map[g] for g in genes if g in de_map]
            if not matched:
                continue
            mean_lfc = float(np.mean([m["log2_fold_change"] for m in matched]))
            sig_genes = [m["gene"] for m in matched if m.get("significant")]
            module_rows.append(
                {
                    "metabolic_module": mod_name,
                    "measured_genes": len(matched),
                    "significant_genes": sig_genes,
                    "mean_enzyme_log2fc": round(mean_lfc, 3),
                    "inferred_shift": "predicted_up" if mean_lfc > 0.5 else ("predicted_down" if mean_lfc < -0.5 else "stable"),
                    "inference_type": "INDIRECT_PREDICTION_FROM_RNA",
                }
            )
        return SkillExecutionOutput(
            skill_name=self.manifest.name,
            skill_version=self.manifest.version,
            status="SUCCESS",
            evidence_level="AI_HYPOTHESIS",
            summary={
                "mode": "indirect_transcriptomic_metabolic_inference",
                "modules_evaluated": len(module_rows),
                "warning": "Inferred from mRNA enzyme expression only; direct metabolomics/Seahorse flux assay required for confirmation.",
            },
            tables={"metabolic_modules": module_rows},
            charts={"metabolic_shift": {"title": "Predicted Metabolic Program Shifts (Indirect RNA Proxy)", "items": module_rows}},
            statistical_assumptions=["Mean log2 fold-change across curated metabolic enzyme gene modules"],
            limitations=[
                "INDIRECT PREDICTION: mRNA abundance of metabolic enzymes does not directly measure metabolite flux or mitochondrial oxygen consumption.",
            ],
            reproducibility={"upstream_skill": "gene_expression"},
            validation_passed=True,
            validation_notes=["Indirect prediction disclaimer enforced."],
        )
