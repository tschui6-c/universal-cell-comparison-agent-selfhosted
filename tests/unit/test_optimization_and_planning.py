"""Unit tests for Data Optimization Engine, Semantic Mapping, Comparability Assessor, and Plan Validator."""

from __future__ import annotations

from pathlib import Path
import pandas as pd

from agent.comparison_planning.engine import (
    AnalysisPlanner,
    ComparabilityAssessor,
    DataAvailabilityAnalyzer,
    PlanValidator,
    TargetResolver,
)
from agent.data_optimization.engine import run_data_optimization_pipeline
from agent.data_optimization.semantic_mapper import map_columns_semantically
from backend.database.storage import LocalObjectStorage
from skills.registry import get_skill_registry


def test_semantic_mapping_exact_and_uncertain_confirmation():
    res = map_columns_semantically(["gene_name", "cell_type", "patient_batch_label", "Control_1"])
    mapped_fields = {m["source_column"]: m["canonical_field"] for m in res["mapped_fields"]}
    assert mapped_fields["gene_name"] == "gene_symbol"
    assert mapped_fields["cell_type"] == "cell_type"
    assert mapped_fields["Control_1"] == "sample_measurement_column"
    # Fuzzy column must NOT be silently confirmed
    assert res["requires_user_confirmation"] is True
    assert any(u["source_column"] == "patient_batch_label" for u in res["uncertain_mappings"])

    # Applying explicit user override resolves uncertainty
    res2 = map_columns_semantically(
        ["gene_name", "patient_batch_label"],
        user_overrides={"patient_batch_label": "batch"},
    )
    assert res2["requires_user_confirmation"] is False


def test_data_optimization_preserves_raw_and_sparse_h5ad(tmp_path: Path):
    storage = LocalObjectStorage(tmp_path / "store")
    fixture_h5ad = Path("tests/fixtures/scrnaseq_pbmc_reference.h5ad")
    raw_bytes = fixture_h5ad.read_bytes()
    uri, digest = storage.put_bytes("raw/ds1/v1_pbmc.h5ad", raw_bytes)

    report = run_data_optimization_pipeline(
        dataset_id="ds1",
        original_filename="pbmc.h5ad",
        file_format="h5ad",
        raw_storage_uri=uri,
        storage=storage,
        species_hint="Homo sapiens",
    )
    assert report["detected_data_type"] == "scrnaseq"
    assert report["identified_schema"]["matrix_structure"] == "sparse_csr_csc"
    assert report["standardized_artifact"]["storage_uri"].endswith(".h5ad")
    assert storage.read_bytes(uri) == raw_bytes  # raw immutable untouched!


def test_comparability_blocks_cross_species_and_plan_validator_rejects_bypass():
    datasets = [
        {"id": "d1", "name": "human_bulk", "modality": "bulk_rnaseq", "qc_status": "PASSED", "species": "Homo sapiens", "normalization_state": "raw_counts", "sensitivity": "INTERNAL", "schema_summary": {}},
        {"id": "d2", "name": "mouse_bulk", "modality": "bulk_rnaseq", "qc_status": "PASSED", "species": "Mus musculus", "normalization_state": "raw_counts", "sensitivity": "INTERNAL", "schema_summary": {}},
    ]
    targets = [
        {"id": "t1", "label": "Human_Group", "entity_level": "experimental_group"},
        {"id": "t2", "label": "Mouse_Group", "entity_level": "experimental_group"},
    ]
    resolved = TargetResolver.resolve(targets)
    assert resolved["comparison_topology"] == "pairwise"

    avail = DataAvailabilityAnalyzer.analyze(datasets, targets)
    comp = ComparabilityAssessor.assess(datasets, targets, avail)
    ge_comp = next(c for c in comp if c["analysis_dimension"] == "gene_expression")
    assert ge_comp["classification"] == "NOT_COMPARABLE"

    plan = AnalysisPlanner.build_plan(
        research_objective="Compare human vs mouse directly",
        datasets=datasets,
        targets=targets,
        availability_records=avail,
        comparability_assessments=comp,
        execution_env="user_local",
        skill_manifests=get_skill_registry().list_manifests(),
    )
    # User attempts to force-enable blocked gene_expression -> PlanValidator MUST reject!
    valid, errors, _, _ = PlanValidator.validate(plan, user_edits=[{"skill_name": "gene_expression", "user_enabled": True}])
    assert valid is False
    assert any("Cannot enable 'gene_expression'" in e for e in errors)


def test_bulk_vs_scrnaseq_flagged_limited_comparability():
    datasets = [
        {"id": "d1", "name": "bulk", "modality": "bulk_rnaseq", "qc_status": "PASSED", "species": "Homo sapiens", "normalization_state": "raw_counts", "sensitivity": "PUBLIC", "schema_summary": {}},
        {"id": "d2", "name": "sc", "modality": "scrnaseq", "qc_status": "PASSED", "species": "Homo sapiens", "normalization_state": "raw_counts", "sensitivity": "PUBLIC", "schema_summary": {}},
    ]
    targets = [
        {"id": "t1", "label": "Bulk_Fib", "entity_level": "experimental_group"},
        {"id": "t2", "label": "SC_Fib", "entity_level": "cell_cluster"},
    ]
    avail = DataAvailabilityAnalyzer.analyze(datasets, targets)
    comp = ComparabilityAssessor.assess(datasets, targets, avail)
    ge_comp = next(c for c in comp if c["analysis_dimension"] == "gene_expression")
    assert ge_comp["classification"] == "LIMITED_COMPARABILITY"
    assert any("pseudobulk" in adj.lower() for adj in ge_comp["required_adjustments"])
