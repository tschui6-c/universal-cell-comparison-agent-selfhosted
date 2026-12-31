# UCCA Scientific Validation Protocol

## 1. Core Validation Principles

UCCA enforces strict scientific integrity:
1. **No LLM-Only Evaluation**: Bioinformatics modules are validated numerically against deterministic synthetic reference datasets with known ground truth and independent statistical expectations (never solely by asking an LLM whether results look plausible).
2. **Bulk RNA-seq ≠ scRNA-seq**:
   - Bulk RNA-seq requires sample-level replicate checks, library-size normalization, replicate-aware testing, and Leave-One-Out (LOO) robustness assessment to detect single-sample-driven artifacts.
   - scRNA-seq preserves sparse AnnData structures, cell-level QC (`pct_counts_mt`, gene counts), log1p normalization, Wilcoxon rank-sum / Scanpy `rank_genes_groups`, and warns about pseudoreplication when comparing cells without biological replicate pseudobulk aggregation.
3. **Missing / Incompatible Data Honesty**:
   - When required data modalities are absent, skills are marked `MISSING` / `UNAVAILABLE` and never emit placeholder numbers.
   - When species, assay types, or normalization scales are fundamentally incompatible, `ComparabilityAssessor` marks the dimension `NOT_COMPARABLE` and blocks misleading statistical tests.
4. **Evidence Provenance Tagging**:
   - Every table, figure, and text conclusion carries an explicit evidence class (`DIRECT_OBSERVATION`, `STATISTICAL_RESULT`, `DATABASE_ANNOTATION`, `LITERATURE_INTERPRETATION`, `AI_HYPOTHESIS`).

## 2. Reference Benchmark Datasets (Built-In)

All reference fixtures live in `tests/fixtures/` and are also available via the UI as reproducible demo benchmarks:

1. **Benchmark 1 — Bulk RNA-seq Ground-Truth Differential Expression (`bulk_rnaseq_reference.csv`)**:
   - 8 biological samples (4 `Control_Fibroblast` vs. 4 `Activated_Myofibroblast`) × 60 genes.
   - Ground truth: 10 known upregulated myofibroblast/ECM & glycolysis genes (`ACTA2`, `COL1A1`, `COL1A2`, `FN1`, `TAGLN`, `POSTN`, `LOX`, `TIMP1`, `HK2`, `LDHA`, ~4–8× true fold change), 8 known downregulated quiescent/oxidative genes (`DCN`, `LUM`, `CFD`, `APOD`, `PPARGC1A`, `CPT1A`, `SOD2`, `NDUFA1`), 42 stable housekeeping/background genes, plus 1 intentionally inserted single-sample outlier gene (`OUTLIER_SPIKE`) to verify Leave-One-Out fragility detection!
   - Validation assertions: True DE genes achieve `FDR < 0.05` and correct log2FC sign; background genes are not spuriously enriched; `OUTLIER_SPIKE` is flagged as LOO-fragile; ECM/Glycolysis pathways rank top in ORA/GSEA.

2. **Benchmark 2 — Single-Cell RNA-seq Multi-Population AnnData (`scrnaseq_pbmc_reference.h5ad`)**:
   - 120 simulated cells across 3 canonical PBMC populations (40 T cells expressing `CD3D/CD3E/IL7R/CD8A`, 40 B cells expressing `MS4A1/CD79A/CD79B/HLA-DRA`, 40 Monocytes expressing `CD14/LYZ/S100A8/S100A9`) × 50 genes + mitochondrial genes (`MT-CO1`, `MT-ND1`).
   - Validation assertions: Automatic cell classifier identifies T cell, B cell, and Monocyte clusters with marker evidence; Scanpy differential expression separates T vs. B canonical markers at `FDR < 0.01`; sparse matrix integrity preserved.

3. **Benchmark 3 — Microscopy Cell Morphology Synthetic Benchmark (`morphology_control.png` vs `morphology_treated.png`)**:
   - Deterministic bright-field/fluorescence-style cell masks with known ground-truth cell counts, radii, and circularity differences (round quiescent cells vs. elongated migrated cells).
   - Validation assertions: Segmentation recovers expected cell counts, mean area increase, and circularity decrease (`p < 0.05`).

4. **Benchmark 4 — Cross-Species & Modality Incompatibility Negative Controls**:
   - Human scRNA-seq vs. Mouse bulk RNA-seq without ortholog mapping → must classify as `NOT_COMPARABLE` / `LIMITED_COMPARABILITY` with explicit biological & technical factor breakdown.
   - Missing protein/spatial data → must mark `protein_analysis` and `spatial_analysis` as `MISSING` and never fabricate outputs.

## 3. Reproducibility Metadata Recorded per Run

Every `ReportRecord` stores:
- Immutable SHA-256 checksums of all raw input datasets
- Exact Python, NumPy, SciPy, Pandas, Scanpy, AnnData package versions
- Exact statistical method, multiple-testing correction, thresholds, and random seeds
- Active Agent configuration version ID (Git SHA / DB version)
- Checkpoint approval log and user modifications
