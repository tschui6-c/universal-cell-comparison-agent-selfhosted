# Universal Cell Comparison Agent (UCCA)

**Universal Cell Comparison Agent (UCCA)** is a modular, privacy-aware, scientifically rigorous AI bioinformatics platform for comparing two or more cells, cell populations, cell types, cell states, cell lines, or experimental groups across multi-modal biological datasets.

> **Product Philosophy:** The researcher defines the scientific objective; the Agent evaluates data formats, ontology mappings, biological/technical comparability, compute tiers, and privacy restrictions before dynamically selecting and executing genuine bioinformatics tools — with human-in-the-loop **Checkpoints (CP-1 .. CP-4)**, **Feedback-driven Developer Monitoring**, and zero fabricated results.

---

## Key Capabilities

### 1. Multi-Source Biological Ingestion & Security
- **File Uploads**: CSV, TSV, TXT, XLSX, H5AD, HDF5, JSON, FASTA, Microscopy PNG/TIFF/JPG stored immutably in decoupled object storage (`LocalObjectStorage` default; `S3ObjectStorageAdapter` ready).
- **Secure URL Ingestion**: Protocol allowlist, SSRF blocking (`127.0.0.1`, `localhost`, RFC1918 private IPs, `169.254.169.254` metadata), DNS-rebinding checks across redirects, size/timeout caps, and MIME/signature checks.
- **Public Biological Database Connectors**: Independent adapters for NCBI GEO/E-utilities, Ensembl REST, UniProtKB, Reactome, SRA/ENA, and Expression Atlas.
- **Built-In Scientific Benchmarks**: Reproducible Bulk RNA-seq (with injected single-sample outlier), scRNA-seq PBMC `.h5ad`, Microscopy Morphology pair, Spatial Transcriptomics, and Proteomics ground-truth datasets.

### 2. Data Optimization & Standardization Engine (`agent/data_optimization/`)
- Inspects file formats, dimensions, sparsity, expression scales (raw counts vs. log-normalized vs. TPM/FPKM), missing values, and duplicates using **Pandas, Polars, PyArrow, AnnData, h5py, and Pillow**.
- Preserves raw sources immutably and retains sparse `.h5ad` AnnData structures (never flattens single-cell data to CSV).
- Maps equivalent biological column headers (`gene_symbol`, `gene_name`, `symbol`, etc.) via ontology dictionaries (`HGNC`, `Cell Ontology`, `NCBI Taxonomy`, `UniProt`, `HMDB`) and **pauses at Checkpoint 1** for uncertain mappings.

### 3. Flexible Hybrid Cell Selection & 5-Component Comparison Planning
- Supports **Manual**, **Automatic** (Scanpy clustering + Cell Ontology canonical marker enrichment), and **Hybrid** selection across **7 non-interchangeable biological entity levels** (`individual_cell`, `cell_type`, `cell_population`, `cell_cluster`, `cell_line`, `cell_state`, `experimental_group`) with **Checkpoint 2** conflict confirmation and reusable `CellProfile` provenance.
- **Comparison Planning Engine (`agent/comparison_planning/`)**: Target Resolver (2..N targets), Data Availability Analyzer (`AVAILABLE/MISSING/INCOMPATIBLE/INVALID/PENDING`), 13-factor **Comparability Assessor** (6 biological + 7 technical factors per dimension → `DIRECTLY_COMPARABLE` / `COMPARABLE_WITH_ADJUSTMENT` / `LIMITED_COMPARABILITY` / `NOT_COMPARABLE`), Dynamic Analysis Planner, and Plan Validator (**Checkpoint 3**, cannot bypass scientific/privacy blocks).

### 4. Modular Scientific Skill Registry (`skills/`)
- **`gene_expression`**: Strictly separates **Bulk RNA-seq** (CPM/log2, Welch t-test, Mann-Whitney U, BH FDR, **Leave-One-Out replicate robustness**, Sample PCA) from **scRNA-seq** (**Scanpy** sparse normalization, `rank_genes_groups` Wilcoxon + BH FDR, PCA embedding, pseudoreplication warnings). Optional R `DESeq2`/`edgeR` adapter documented.
- **`pathway_analysis`**: Exact Fisher Over-Representation Analysis (ORA) + Pre-ranked Weighted Kolmogorov-Smirnov GSEA over curated Reactome & Gene Ontology Biological Process pathways.
- **`morphology`**: Pillow + SciPy `ndimage` Otsu segmentation measuring cell count, area, perimeter, circularity, aspect ratio, and Mann-Whitney comparisons.
- **`protein_analysis`**, **`metabolism`**, **`cell_function`**, **`spatial_analysis`** (k-NN co-occurrence + Moran's I), and privacy-gated **`literature_retrieval`** (Europe PMC PMID/DOI).
- Strictly separates all 5 evidence levels: `DIRECT_OBSERVATION`, `STATISTICAL_RESULT`, `DATABASE_ANNOTATION`, `LITERATURE_INTERPRETATION`, and `AI_HYPOTHESIS`.

### 5. Hybrid Privacy, Compute Router & Track B Developer Optimization
- **Fail-Closed 3-Level External Whitelist**: Service-level + Data-level + Task-level authorization verifying no-training vs. zero-retention policies.
- **Provider-Independent Compute Router**: Active `LocalCPUProvider` (with `psutil` telemetry & Celery/Redis support) plus `InstitutionServerProvider` and `CloudGPUProvider` adapters (`PENDING EXTERNAL CONFIGURATION`).
- **Track B Non-Blocking Developer Monitoring (`/developer`)**: Separate RBAC login, **Metadata Privacy Filter** (strips matrices, raw files, emails, private URLs, and hidden chain-of-thought), Checkpoint Override Friction Analytics, Sanitized Feedback Stream (**Checkpoint 4**), **Optimization Suggestion Engine** (unified YAML diffs + staging validation checks + Developer Approve/Reject — never auto-published, never touches security/privacy policies), and **One-Click Configuration Rollback**.

---

## Quick Start with Docker (Beginner-Friendly, 4 Steps)

Full step-by-step Chinese & English Docker explanation: [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md)

```bash
# 1. Clone the repository
git clone https://github.com/tschui6-c/universal-cell-comparison-agent-selfhosted.git
cd universal-cell-comparison-agent-selfhosted

# 2. Copy environment configuration template
cp .env.example .env

# 3. Start PostgreSQL, Redis, FastAPI Backend, Celery Worker & Next.js Frontend
docker compose up --build
```

Open in browser:
- **Researcher Workspace**: `http://localhost:3000` (`researcher@ucca.local` / `ResearcherPass123!`)
- **Developer Monitoring Console**: `http://localhost:3000/developer` (`developer@ucca.local` / `DeveloperPass123!`)
- **OpenAPI Docs**: `http://localhost:8000/docs`

---

## Documentation

- [System Architecture & Diagrams](docs/ARCHITECTURE.md)
- [Implementation Status Tracker](docs/IMPLEMENTATION_STATUS.md)
- [Tool Registry & Scientific Methods](docs/TOOL_REGISTRY.md)
- [Privacy & Security Architecture](docs/PRIVACY_ARCHITECTURE.md)
- [Scientific Validation Benchmarks](docs/SCIENTIFIC_VALIDATION.md)
- [Development Guide](docs/DEVELOPMENT_GUIDE.md)
- [Beginner Docker & Production Deployment Guide](docs/DEPLOYMENT_GUIDE.md)
