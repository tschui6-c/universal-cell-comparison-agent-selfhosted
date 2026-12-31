# UCCA Tool Registry & Bioinformatics Stack

This registry documents every software tool, library, statistical method, and external connector used by UCCA, clearly distinguishing **active built-in execution** from **optional/pending external adapters**.

## 1. Active Platform & Core Stack

| Layer | Tool / Library | Role in UCCA | Status |
| :--- | :--- | :--- | :--- |
| Frontend | Next.js 15, React 19, TypeScript | Researcher Workspace, 7-Step Wizard, Report Viewer, Developer Dashboard | Active |
| Visualization | Plotly.js (`react-plotly.js` / dynamic Plotly) | Interactive Volcano plots, PCA/UMAP scatter, Pathway bar/dot plots, Morphology distributions | Active |
| Backend API | FastAPI, Pydantic v2, Uvicorn | Typed REST API, OpenAPI docs, authentication, privacy gateway | Active |
| Database | PostgreSQL 16, SQLAlchemy 2.0, Alembic | Normalized 27-table metadata, checkpoints, feedback, audit logs, config versions | Active |
| Task Queue | Redis 7 + Celery (with local async fallback) | Background scientific job execution & cancellation | Active |
| Security | bcrypt, PyJWT, cryptography (Fernet) | Password hashing, role-scoped JWTs, encryption at rest for config secrets | Active |
| PDF Export | ReportLab + Matplotlib | Publication-ready downloadable PDF & PNG visual summaries | Active |

## 2. Data Parsing & Optimization Tools

| Tool / Library | Role | Supported Formats | Status |
| :--- | :--- | :--- | :--- |
| Pandas & Polars | High-speed tabular inspection, duplicate/missing-value QC, normalization checks | CSV, TSV, TXT, JSON | Active |
| OpenPyXL | Excel spreadsheet parsing | XLSX | Active |
| PyArrow | Canonical columnar storage (Parquet) for standardized bulk/omics tables | Parquet | Active |
| AnnData & h5py | Single-cell expression matrix inspection & sparse `.h5ad`/HDF5 preservation | H5AD, HDF5 | Active |
| Pillow & SciPy (`ndimage`) | Microscopy image parsing, bit-depth/SNR checks, cell segmentation | PNG, TIFF, JPG | Active |
| Built-in FASTA parser | Sequence count, GC content, length distribution, alphabet validation | FASTA / FA | Active |

## 3. Scientific Analysis Skills & Statistical Methods

| Skill | Active Engine & Methods | Optional External Adapters | Status |
| :--- | :--- | :--- | :--- |
| `gene_expression` (Bulk RNA-seq) | Library-size CPM/log2 normalization, Welch's t-test & Mann-Whitney U, Benjamini-Hochberg FDR, **Leave-One-Out (LOO) replicate robustness**, group variance & PCA diagnostics | R `DESeq2` / `edgeR` adapter (`r_deseq2_adapter.py`) | Active (Python native); R adapter Pending External Install |
| `gene_expression` (scRNA-seq) | **Scanpy + AnnData**: `filter_cells`, `filter_genes`, mito QC, `normalize_total`, `log1p`, HVGs, PCA, neighbors, Leiden/marker scoring, `rank_genes_groups` (Wilcoxon + BH FDR), optional **pseudobulk** aggregation when sample replicates exist | — | Active |
| `pathway_analysis` | Exact Fisher's Over-Representation Analysis (ORA) + BH FDR, and Pre-ranked GSEA-style weighted KS enrichment with permutation p-values over curated Hallmark/GO-BP/Reactome gene sets | Live Reactome Analysis API (whitelist-gated), R `clusterProfiler` adapter | Active (Python native); External APIs Optional |
| `morphology` | Pillow + SciPy `ndimage` Otsu threshold & connected-component segmentation measuring cell count, area, perimeter, circularity, aspect ratio, intensity; Mann-Whitney group tests | CellProfiler / Cellpose GPU adapter | Active (CPU native); Deep segmentation Pending GPU |
| `protein_analysis` | Proteomics abundance differential statistics (log2FC, Welch/Wilcoxon, BH FDR) + curated protein family annotations | UniProt public REST API (whitelist-gated) | Active |
| `metabolism` | Metabolite differential abundance + curated metabolic pathway coverage (Glycolysis, TCA, OXPHOS, Lipid, Amino Acid) + mitochondrial activity scoring | — | Active |
| `cell_function` | Hallmark functional program scoring (Proliferation, Apoptosis, EMT/Migration, Immune Activation, Differentiation) — explicitly labeled `INDIRECT_PREDICTION` from expression | Direct functional assay tabular ingestion (`DIRECT_OBSERVATION`) | Active |
| `spatial_analysis` | Spatial coordinate neighborhood graph, cell-type co-occurrence enrichment, Moran's I spatial autocorrelation | Squidpy extended spatial suite adapter | Active |
| `literature_retrieval` | Traceable public Europe PMC / PubMed query connector (sends only public gene symbols / cell types after privacy check; returns PMID/DOI/year/abstract snippets) | — | Active (Whitelist-Gated) |

## 4. Public Biological Database Connectors

| Connector | Endpoint / Scope | Auth Requirement | Status |
| :--- | :--- | :--- | :--- |
| NCBI GEO / E-utilities | Accession metadata lookup (`GSE*`) & PubMed search | Public (optional NCBI API key for higher rate limits) | Active Connector (Whitelist-Gated) |
| Ensembl REST | Gene symbol ↔ Ensembl ID & species resolution | Public REST | Active Connector (Whitelist-Gated) |
| UniProt REST | Protein accession & functional annotations | Public REST | Active Connector (Whitelist-Gated) |
| Reactome Content/Analysis | Pathway metadata & enrichment | Public REST | Active Connector (Whitelist-Gated) |
| ENA / SRA / Expression Atlas | Study metadata lookup & download URL templates | Public REST / optional credentials | Adapter Implemented (Documented) |

## 5. Compute Providers & External Services

| Provider | Role | Status |
| :--- | :--- | :--- |
| `LocalCPUProvider` | Default CPU execution with live RAM/CPU checks, timeouts, cancellation, telemetry | Active |
| `InstitutionServerProvider` | SSH/Slurm cluster job execution adapter | `PENDING EXTERNAL CONFIGURATION` |
| `CloudGPUProvider` | Provider-independent cloud GPU adapter (~USD 100 budget tracking template) | `PENDING EXTERNAL CONFIGURATION` |
| `ExternalLLMAssist` | Optional column/metadata disambiguation (headers/metadata ONLY, never raw matrices) | `PENDING EXTERNAL CONFIGURATION` |
