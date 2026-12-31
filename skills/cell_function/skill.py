"""Cellular Function Comparison Skill strictly distinguishing direct functional assays from indirect transcriptomic predictions."""

from __future__ import annotations

import numpy as np

from skills.base import ScientificSkill, SkillExecutionContext, SkillExecutionOutput, SkillManifest

FUNCTIONAL_PROGRAMS = {
    "Proliferation & Cell Cycle": ["MKI67", "TOP2A", "CDK1", "CCNB1", "PCNA", "MCM2", "BIRC5"],
    "Differentiation & Lineage Maturation": ["ACTA2", "COL1A1", "POSTN", "DCN", "LUM", "PAX5", "CD3D", "EPCAM"],
    "Migration & EMT Motility": ["VIM", "FN1", "TAGLN", "LOX", "SNAI1", "TWIST1", "MMP2", "MMP9"],
    "Immune Activation & Signaling": ["CD3D", "CD3E", "MS4A1", "CD79A", "CD14", "LYZ", "IL7R", "HLA-DRA", "S100A8", "S100A9"],
    "Cell Death & Apoptosis": ["BAX", "BCL2", "CASP3", "CASP8", "TP53", "FAS", "BBC3"],
    "Cellular Activity & Remodeling": ["TIMP1", "COL1A2", "HK2", "LDHA", "PPARGC1A", "SOD2"],
}


class CellFunctionSkill(ScientificSkill):
    manifest = SkillManifest(
        name="cell_function",
        version="1.0.0",
        category="functional_biology",
        description=(
            "Evaluates cellular functional programs (proliferation, differentiation, migration, immune response, "
            "cell death, activity). Explicitly tags expression-derived conclusions as INDIRECT_PREDICTION."
        ),
        supported_input_types=["functional_assay", "bulk_rnaseq", "scrnaseq"],
        data_requirements={"requires_functional_assay_or_rnaseq": True},
        dependencies=["numpy"],
        compute_requirements={"cpu_cores": 1, "estimated_ram_mb": 256, "gpu_required": False},
        privacy_manifest={"requires_external_network": False, "max_supported_sensitivity": "RESTRICTED_CLINICAL", "external_fields_sent": []},
        expected_outputs=["functional_program_scores"],
        validation_rules=["Expression-inferred functions MUST carry INDIRECT_PREDICTION label"],
        failure_conditions=["No functional assay or differential expression results available"],
        default_parameters={},
    )

    def execute(self, ctx: SkillExecutionContext) -> SkillExecutionOutput:
        de_res = ctx.prior_results.get("gene_expression")
        if not de_res or de_res.get("status") != "SUCCESS":
            return SkillExecutionOutput(
                skill_name=self.manifest.name, skill_version=self.manifest.version, status="UNAVAILABLE",
                evidence_level="AI_HYPOTHESIS",
                summary={"reason": "No direct functional assay or upstream gene expression results available."},
                tables={}, charts={}, statistical_assumptions=[], limitations=["No functional evidence provided."],
                reproducibility={}, validation_passed=False,
            )

        de_map = {str(r["gene"]).upper(): r for r in de_res.get("tables", {}).get("differential_expression", [])}
        rows = []
        for program, genes in FUNCTIONAL_PROGRAMS.items():
            matched = [de_map[g] for g in genes if g in de_map]
            if not matched:
                continue
            mean_lfc = float(np.mean([m["log2_fold_change"] for m in matched]))
            sig = [m["gene"] for m in matched if m.get("significant")]
            rows.append(
                {
                    "functional_program": program,
                    "genes_detected": len(matched),
                    "significant_markers": sig,
                    "mean_log2fc": round(mean_lfc, 3),
                    "predicted_direction": "higher_in_target" if mean_lfc > 0.5 else ("lower_in_target" if mean_lfc < -0.5 else "no_clear_shift"),
                    "evidence_classification": "INDIRECT_PREDICTION",
                }
            )
        return SkillExecutionOutput(
            skill_name=self.manifest.name,
            skill_version=self.manifest.version,
            status="SUCCESS",
            evidence_level="AI_HYPOTHESIS",
            summary={
                "inference_mode": "INDIRECT_PREDICTION_FROM_GENE_EXPRESSION",
                "programs_scored": len(rows),
                "disclaimer": "All functional scores below are indirect transcriptomic predictions, NOT direct functional measurements.",
            },
            tables={"functional_predictions": rows},
            charts={"functional_radar": {"title": "Indirect Functional Program Predictions (Transcriptomic Proxy)", "items": rows}},
            statistical_assumptions=["Composite mean log2 fold change over curated functional signature markers"],
            limitations=[
                "INDIRECT PREDICTION: Gene expression signatures cannot substitute for direct proliferation (EdU/BrdU), migration (Transwell), cytotoxicity, or apoptosis (Annexin V) assays.",
            ],
            reproducibility={"upstream_skill": "gene_expression"},
            validation_passed=True,
            validation_notes=["All functional conclusions labeled INDIRECT_PREDICTION."],
        )
