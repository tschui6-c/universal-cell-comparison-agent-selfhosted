"""Scientific validation tests against deterministic ground-truth bioinformatics benchmarks."""

from __future__ import annotations

from pathlib import Path

from agent.cell_classifier.classifier import identify_candidates_for_dataset
from skills.base import SkillExecutionContext
from skills.cell_function.skill import CellFunctionSkill
from skills.gene_expression.skill import GeneExpressionSkill
from skills.morphology.skill import MorphologySkill
from skills.pathway_analysis.skill import PathwayAnalysisSkill
from skills.protein_analysis.skill import ProteinAnalysisSkill
from skills.spatial_analysis.skill import SpatialAnalysisSkill

FIXTURES = Path("tests/fixtures")


def test_bulk_rnaseq_ground_truth_de_loo_and_pathway():
    bulk_path = FIXTURES / "bulk_rnaseq_reference.csv"
    ctx = SkillExecutionContext(
        comparison_id="bench-bulk",
        research_objective="Validate Bulk RNA-seq DE, LOO outlier detection, and ORA/GSEA pathways",
        targets=[
            {"label": "Control_Fibroblast", "entity_level": "experimental_group", "group_value": "Control_Fibroblast"},
            {"label": "Activated_Myofibroblast", "entity_level": "experimental_group", "group_value": "Activated_Myofibroblast"},
        ],
        datasets=[
            {
                "id": "ds-bulk",
                "name": "bulk_rnaseq_reference",
                "modality": "bulk_rnaseq",
                "normalization_state": "raw_counts",
                "sha256_digest": "bench",
                "resolved_path": str(bulk_path),
            }
        ],
        parameters={"fdr_threshold": 0.05, "log2fc_threshold": 1.0, "run_loo_robustness": True},
    )
    de_out = GeneExpressionSkill().execute(ctx)
    assert de_out.status == "SUCCESS"
    assert de_out.validation_passed is True
    assert de_out.summary["workflow_type"] == "bulk_rnaseq_replicate_aware"

    de_by_gene = {r["gene"]: r for r in de_out.tables["differential_expression"]}
    # Ground-truth upregulated myofibroblast/ECM & glycolysis genes
    for g in ("ACTA2", "COL1A1", "COL1A2", "FN1", "HK2", "LDHA"):
        assert de_by_gene[g]["significant"] is True, f"Expected {g} to be significant"
        assert de_by_gene[g]["log2_fold_change"] > 1.5
        assert de_by_gene[g]["loo_robust"] is True

    # Ground-truth downregulated quiescent genes
    for g in ("DCN", "LUM", "PPARGC1A", "CPT1A"):
        assert de_by_gene[g]["significant"] is True
        assert de_by_gene[g]["log2_fold_change"] < -1.5

    # Housekeeping genes should NOT be falsely called significant
    assert de_by_gene["GAPDH"]["significant"] is False
    assert de_by_gene["ACTB"]["significant"] is False

    # Single-sample outlier gene should NOT be robust under Leave-One-Out (or fails Welch significance)
    outlier = de_by_gene["OUTLIER_SPIKE"]
    assert (outlier["loo_robust"] is False) or (outlier["significant"] is False)

    # Downstream Pathway Enrichment (ORA + GSEA)
    pw_ctx = SkillExecutionContext(
        comparison_id="bench-bulk",
        research_objective=ctx.research_objective,
        targets=ctx.targets,
        datasets=ctx.datasets,
        parameters={"gsea_permutations": 100},
        prior_results={"gene_expression": {"status": "SUCCESS", "tables": de_out.tables, "summary": de_out.summary}},
    )
    pw_out = PathwayAnalysisSkill().execute(pw_ctx)
    assert pw_out.status == "SUCCESS"
    top_names = " ".join(pw_out.summary["top_pathways"])
    assert "Extracellular Matrix" in top_names or "Glycolysis" in top_names

    # Indirect functional inference MUST be labeled AI_HYPOTHESIS / INDIRECT_PREDICTION
    fn_out = CellFunctionSkill().execute(pw_ctx)
    assert fn_out.status == "SUCCESS"
    assert fn_out.evidence_level == "AI_HYPOTHESIS"
    assert "INDIRECT" in fn_out.summary["inference_mode"]


def test_scrnaseq_scanpy_marker_identification_and_de():
    h5ad_path = FIXTURES / "scrnaseq_pbmc_reference.h5ad"
    cands = identify_candidates_for_dataset(
        dataset_id="ds-sc",
        dataset_name="pbmc_ref",
        modality="scrnaseq",
        file_path=h5ad_path,
        file_format="h5ad",
    )
    labels_by_grp = {c["group_value"]: c["proposed_label"] for c in cands}
    assert "T cell" in labels_by_grp["T_cell"]
    assert "B cell" in labels_by_grp["B_cell"]
    assert "Monocyte" in labels_by_grp["Monocyte"]

    ctx = SkillExecutionContext(
        comparison_id="bench-sc",
        research_objective="Compare T cells vs B cells in PBMC scRNA-seq",
        targets=[
            {"label": "B cell", "entity_level": "cell_type", "group_column": "cell_type", "group_value": "B_cell"},
            {"label": "T cell", "entity_level": "cell_type", "group_column": "cell_type", "group_value": "T_cell"},
        ],
        datasets=[
            {
                "id": "ds-sc",
                "name": "pbmc_ref",
                "modality": "scrnaseq",
                "normalization_state": "raw_counts",
                "sha256_digest": "bench-sc",
                "resolved_path": str(h5ad_path),
            }
        ],
        parameters={"fdr_threshold": 0.05, "log2fc_threshold": 0.5},
    )
    out = GeneExpressionSkill().execute(ctx)
    assert out.status == "SUCCESS"
    assert out.summary["workflow_type"] == "scrnaseq_scanpy_wilcoxon"
    assert "CD3D" in out.summary["top_upregulated"] or "CD3E" in out.summary["top_upregulated"]
    assert "MS4A1" in out.summary["top_downregulated"] or "CD79A" in out.summary["top_downregulated"]


def test_morphology_segmentation_ground_truth():
    ctx = SkillExecutionContext(
        comparison_id="bench-morph",
        research_objective="Compare round control cells vs elongated treated cells",
        targets=[{"label": "Control"}, {"label": "Treated"}],
        datasets=[
            {"id": "img1", "name": "Control", "modality": "microscopy_image", "resolved_path": str(FIXTURES / "morphology_control.png")},
            {"id": "img2", "name": "Treated", "modality": "microscopy_image", "resolved_path": str(FIXTURES / "morphology_treated.png")},
        ],
        parameters={},
    )
    out = MorphologySkill().execute(ctx)
    assert out.status == "SUCCESS"
    assert out.summary["group_a_cell_count"] == 12
    assert out.summary["group_b_cell_count"] == 12
    metrics = {m["metric"]: m for m in out.tables["morphology_comparison"]}
    # Treated ellipses (rx=22, ry=9) have larger area & lower circularity & higher aspect ratio than circles (r=11)
    assert metrics["area_px"]["group_b_mean"] > metrics["area_px"]["group_a_mean"]
    assert metrics["circularity"]["group_b_mean"] < metrics["circularity"]["group_a_mean"]
    assert metrics["aspect_ratio"]["group_b_mean"] > metrics["aspect_ratio"]["group_a_mean"]
    assert metrics["circularity"]["mann_whitney_p"] < 0.01


def test_spatial_proteomics_and_missing_modality_honesty():
    # Spatial clustering
    sp_ctx = SkillExecutionContext(
        comparison_id="bench-sp",
        research_objective="Assess spatial segregation of Tumor vs T cells",
        targets=[{"label": "Tumor_Epithelial"}, {"label": "Infiltrating_T_cell"}],
        datasets=[{"id": "sp1", "name": "spatial_ref", "modality": "spatial_transcriptomics", "resolved_path": str(FIXTURES / "spatial_tissue_reference.csv")}],
        parameters={"k_neighbors": 5},
    )
    sp_out = SpatialAnalysisSkill().execute(sp_ctx)
    assert sp_out.status == "SUCCESS"
    morans = {r["feature"]: r["morans_i"] for r in sp_out.tables["morans_i"]}
    assert morans["EPCAM"] > 0.5
    assert morans["CD3D"] > 0.5

    # Missing proteomics data MUST return UNAVAILABLE, never fabricated values
    empty_prot_ctx = SkillExecutionContext(
        comparison_id="bench-missing",
        research_objective="Check honesty when proteomics data is absent",
        targets=[{"label": "A"}, {"label": "B"}],
        datasets=[],
        parameters={},
    )
    prot_out = ProteinAnalysisSkill().execute(empty_prot_ctx)
    assert prot_out.status == "UNAVAILABLE"
    assert prot_out.tables == {}
