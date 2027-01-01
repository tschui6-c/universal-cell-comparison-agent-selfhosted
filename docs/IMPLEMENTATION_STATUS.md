# UCCA Implementation Status Tracker

Last Updated: 2026-12-31
Active Mode: Self-Hosted Modular Monolith (Next.js 15 + FastAPI + PostgreSQL 16 + Redis 7 + Docker Compose)

Status Legend:
- `NOT STARTED`
- `IN PROGRESS`
- `IMPLEMENTED`
- `TESTED`
- `BLOCKED`
- `PENDING EXTERNAL CONFIGURATION`

---

## Phase Overview

| Phase | Scope | Status | Test Evidence & Notes |
| :--- | :--- | :--- | :--- |
| **Phase 1: Foundation** | Modular repository layout, FastAPI REST API (50 routes), bcrypt/JWT RBAC (`researcher`/`developer`/`sysadmin`), PostgreSQL 16 27-table normalized schema & Alembic migration `0001_initial_schema`, immutable object storage, Next.js 15 scientific SaaS UI | `TESTED` | Alembic migration verified (27 app tables + `alembic_version`); FastAPI & Next.js production build verified; E2E auth/upload/download tested |
| **Phase 2: Data Processing** | Multi-format inspector (CSV/TSV/TXT/XLSX/JSON/H5AD/HDF5/FASTA/PNG/TIFF/JPG), ontology semantic mapper (`HGNC`, `CL`, `NCBI Taxonomy`, `UniProt`, `HMDB`), sparse H5AD & Parquet standardization, Scanpy/tabular/image QC, SSRF URL guard, public DB connectors | `TESTED` | Unit + security tests pass: sparse `.h5ad` preserved, raw files immutable, uncertain mappings trigger Checkpoint 1, 10 SSRF vectors blocked |
| **Phase 3: Cell Selection & Planning** | Flexible Hybrid selection (`manual`/`automatic`/`hybrid`), 7 distinct entity levels, Cell Ontology marker & Scanpy clustering classifier, 5-component Comparison Planning Engine (Target Resolver, Availability, 13-factor Comparability, Analysis Planner, Plan Validator), Checkpoints CP-1..CP-3 | `TESTED` | Tested on Bulk RNA-seq & PBMC scRNA-seq; cross-species marked `NOT_COMPARABLE`; bulk vs scRNA-seq marked `LIMITED_COMPARABILITY`; Plan Validator blocks guardrail bypass |
| **Phase 4: Scientific MVP** | Dynamic Skill Registry (`skills/registry.py`), real Bulk RNA-seq DE (CPM/log2 + Welch + Mann-Whitney + BH FDR + Leave-One-Out outlier fragility + PCA), real scRNA-seq DE (Scanpy `rank_genes_groups` Wilcoxon + PCA), real Pathway Enrichment (Fisher Exact ORA + Pre-ranked Weighted KS GSEA) | `TESTED` | Ground-truth benchmark suite passes: detects true ECM/glycolysis DE genes, flags `OUTLIER_SPIKE` LOO fragility, recovers PBMC T/B/Monocyte markers & DE |
| **Phase 5: Compute Infrastructure** | Provider-independent `ComputeProvider` interface, active `LocalCPUProvider` with `psutil` telemetry, Celery + Redis worker config, `InstitutionServerProvider` & `CloudGPUProvider` adapters | `TESTED` (CPU/Router) / `PENDING EXTERNAL CONFIGURATION` (GPU & Institution) | CPU execution & resource logging tested; external Cloud GPU (~USD 100) and Institution SSH/Slurm adapters ready and documented without inventing provider specs |
| **Phase 6: Privacy & Developer Monitoring** | Fail-closed `PrivacyAwareExecutionRouter`, 3-level External API Whitelist (Service/Data/Task + no-training vs zero-retention), Track B parallel non-blocking logger, `MetadataPrivacyFilter`, Prometheus `/metrics`, Developer Console, Checkpoint Friction & Feedback Analytics, Optimization Suggestion Engine, Git-backed Config Versioning & Rollback | `TESTED` | Security & E2E tests verify 3-level fail-closed enforcement, developer 403 block on raw data, email/path/matrix redaction, suggestion staging validation, approval release & rollback |
| **Phase 7: Expansion & Production Readiness** | Morphology segmentation (Pillow + SciPy `ndimage`), Protein Analysis, Metabolism (direct + labeled indirect RNA proxy), Cell Function (labeled `INDIRECT_PREDICTION`), Spatial Analysis (k-NN co-occurrence + Moran's I), Literature Retrieval (Europe PMC PMID/DOI), 16-section Web/HTML/PDF Report Generator, Dockerfiles & Docker Compose, GitHub CI | `TESTED` | Morphology & Spatial ground-truth benchmarks pass; 16-section JSON/HTML/PDF export verified; `docker compose config` (dev + prod) valid |

---

## Automated Verification Summary

- **Pytest Suite (`pytest -v`)**: **22 / 22 PASSED**
  - `tests/unit/test_optimization_and_planning.py`: 4 passed
  - `tests/scientific/test_scientific_benchmarks.py`: 4 passed (Bulk DE + LOO + ORA/GSEA + Indirect Function; Scanpy scRNA-seq; Morphology segmentation; Spatial Moran's I + Missing-modality honesty)
  - `tests/security/test_security_and_privacy.py`: 13 passed (10 SSRF vectors, MetadataPrivacyFilter, 3-level fail-closed whitelist, Policy immutability)
  - `tests/integration/test_full_e2e_lifecycle.py`: 1 comprehensive full-stack PostgreSQL + FastAPI lifecycle test passed
- **Docker Compose Config Validation**: Dev (`docker-compose.yml`) and Prod (`docker/docker-compose.prod.yml`) passed `docker compose config --quiet`.
- **Frontend Production Build (`next build`)**: Verified with Next.js 15.5.9 (patched CVE-2025-66478).
- **Live Browser Verification**: Verified Researcher Workspace, 7-step Comparison Wizard, Plotly charts, and Developer Console against live FastAPI + PostgreSQL services.

---

## External Dependencies & Pending Configurations

| Dependency | Adapter Path | Status | Requirement to Activate |
| :--- | :--- | :--- | :--- |
| Cloud GPU Provider (~USD 100 budget) | `execution/private_cloud/gpu_cloud_adapter.py` | `PENDING EXTERNAL CONFIGURATION` | Set `GPU_CLOUD_ENABLED=true`, `GPU_CLOUD_PROVIDER`, `GPU_CLOUD_ENDPOINT`, `GPU_CLOUD_API_KEY`, `GPU_CLOUD_GPU_MODEL` in `.env` |
| Institution Server (SSH/Slurm) | `execution/private_cloud/gpu_cloud_adapter.py` | `PENDING EXTERNAL CONFIGURATION` | Set `INSTITUTION_SERVER_ENABLED=true`, `INSTITUTION_SSH_HOST`, `INSTITUTION_SSH_USER` |
| Optional External LLM Semantic Assist | `execution/external_services/llm_assist.py` | `PENDING EXTERNAL CONFIGURATION` | Set `EXTERNAL_LLM_ENABLED=true` + provider/model/API key AND create 3-level whitelist records |
| R Runtime (`DESeq2`, `edgeR`, `clusterProfiler`) | `skills/gene_expression/r_deseq2_adapter.py` | `PENDING EXTERNAL CONFIGURATION` | Optional R container extension; Python native Bulk/scRNA-seq & ORA/GSEA engines run natively |
| CellProfiler / Cellpose Deep Segmentation | `skills/morphology/skill.py` | `PENDING EXTERNAL CONFIGURATION` | Optional GPU imaging worker; Pillow + SciPy Otsu morphology segmentation runs natively |
| S3-Compatible Object Storage | `backend/database/storage.py` | `PENDING EXTERNAL CONFIGURATION` | Install `boto3` and set `STORAGE_BACKEND=s3` + bucket credentials; immutable local storage active by default |

---

## Planned Enhancements & User Feedback Roadmap

| Priority | Feature / Feedback Item | Target Modules | Status | Specification |
| :--- | :--- | :--- | :--- | :--- |
| **P1** | **Cross-Species 1:1 Ortholog Comparison (Ensembl BioMart / HCOP)** — Conditional Checkpoint 1 switch (shown **only** when cross-species datasets have verified 1:1 ortholog hits), transparent mapping-loss statistics, `COMPARABLE_WITH_ADJUSTMENT` upgrade, and within-species effect-size / pathway concordance mode | `agent/data_optimization/`, `agent/comparison_planning/engine.py`, Checkpoint 1 UI | `PROPOSED` | [CROSS_SPECIES_ORTHOLOGY_FEEDBACK.md](./CROSS_SPECIES_ORTHOLOGY_FEEDBACK.md) |

