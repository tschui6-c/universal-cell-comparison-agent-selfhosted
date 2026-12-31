# Universal Cell Comparison Agent (UCCA) — System Architecture

## 1. Architectural Philosophy

Universal Cell Comparison Agent (**UCCA**) is a modular, privacy-aware scientific analysis platform built as a **modular monolith with independent worker adapters**. Rather than functioning as an unconstrained LLM wrapper, UCCA separates:

1. **Deterministic Data Ingestion & Standardization** (`agent/data_parser`, `agent/data_optimization`)
2. **Evidence-Grounded Cell Identification** (`agent/cell_classifier`, `agent/cell_selection`)
3. **Scientific Comparability & Planning** (`agent/comparison_planning`)
4. **Executable Bioinformatics Skills** (`skills/*`, `agent/skill_router`)
5. **Checkpointed State-Machine Orchestration with Human-in-the-Loop Feedback** (`agent/orchestrator`)
6. **Privacy- & Resource-Aware Compute Routing** (`execution_router`, `execution/*`, `security/*`)
7. **Parallel Non-Blocking Developer Monitoring & Configuration Optimization** (`monitoring/*`)

Every scientific claim is tagged with an explicit provenance tier:
- `DIRECT_OBSERVATION` — Raw or directly measured feature values
- `STATISTICAL_RESULT` — Reproducible statistical computation outputs (p-values, FDR, effect sizes, robustness metrics)
- `DATABASE_ANNOTATION` — Ontology or curated reference database mappings (HGNC, Cell Ontology, UniProt, Reactome, GO)
- `LITERATURE_INTERPRETATION` — Traceable peer-reviewed literature citations (PMID/DOI)
- `AI_HYPOTHESIS` — Explicitly labeled exploratory hypotheses or indirect functional inferences

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend (Next.js + TypeScript + Plotly)"]
        UI["Researcher Workspace<br/>Dashboard · 7-Step Wizard · Datasets · Reports · Privacy"]
        DEV["Developer Dashboard<br/>Metadata-Only Telemetry · Checkpoints · Suggestions · Rollback"]
    end

    subgraph API["FastAPI Backend & Security Perimeter"]
        AUTH["Auth & RBAC<br/>researcher / developer / sysadmin"]
        GW["Privacy Gateway & URL SSRF Guard"]
        REST["REST API Layer (/api/v1/*)"]
    end

    subgraph TrackA["Track A: Agent Execution Pipeline"]
        ORCH["Checkpointed Orchestrator<br/>13 Lifecycle States + 4 Human Checkpoints"]
        OPT["Data Optimization Engine<br/>Inspect · Semantic Map · Convert · QC"]
        CELL["Hybrid Cell Selection Engine<br/>Manual · Auto Marker/Cluster · Hybrid"]
        PLAN["Comparison Planning Engine<br/>Resolve · Availability · Comparability · Plan · Validate"]
        ROUTER["Dynamic Skill Router & Registry<br/>8 Scientific Skills"]
        RPT["16-Section Report Generator<br/>Web JSON · Interactive Plotly · HTML · PDF"]
    end

    subgraph Compute["Execution & Privacy Router"]
        ER["Privacy-Aware Execution Router<br/>Fail-Closed 3-Level Whitelist"]
        CPU["Local CPU Provider (Active)"]
        INST["Institution Server Adapter (Pending Config)"]
        GPU["Cloud GPU Adapter (Pending Config)"]
        EXT["Authorized External APIs (Whitelist-Gated)"]
    end

    subgraph TrackB["Track B: Parallel Non-Blocking Developer Monitoring"]
        FILT["Metadata Privacy Filter<br/>Strips Raw Data, Matrices & PII"]
        LOG["Decision Event Logger & Prometheus Metrics"]
        DET["Issue & Checkpoint Friction Detector"]
        SUG["Optimization Suggestion Engine<br/>Diff · Rationale · Staging Validation"]
        VER["Git-Backed Config Version Manager & Rollback"]
    end

    subgraph Storage["Persistence Layer"]
        PG[("PostgreSQL<br/>27 Normalized Tables")]
        OBJ[("Immutable Raw & Processed Object Storage<br/>Local / S3 Adapter")]
        RED[("Redis / Celery Broker")]
    end

    UI --> AUTH
    DEV --> AUTH
    AUTH --> GW --> REST
    REST --> ORCH
    ORCH --> OPT --> CELL --> PLAN --> ROUTER --> RPT
    ROUTER --> ER
    ER --> CPU
    ER -.-> INST
    ER -.-> GPU
    ER -.-> EXT

    ORCH -- "Async Metadata Events" --> FILT
    ER -- "Resource Telemetry" --> FILT
    UI -- "Checkpoint & Quality Feedback" --> FILT
    FILT --> LOG --> DET --> SUG --> VER
    DEV <--> LOG
    DEV <--> SUG
    DEV <--> VER

    REST --> PG
    OPT --> OBJ
    ORCH --> PG
    CPU --> RED
```

---

## 3. Orchestrator State Machine & Checkpoint Architecture

UCCA implements explicit pause/resume checkpoints backed by `orchestrator_checkpoints` and `user_feedback_records` in PostgreSQL so workflows never restart from scratch when human review is required.

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> INGESTING
    INGESTING --> CLASSIFYING
    CLASSIFYING --> OPTIMIZING_DATA
    OPTIMIZING_DATA --> QUALITY_CHECKING
    QUALITY_CHECKING --> NEEDS_USER_INPUT: Checkpoint 1 (Ambiguous Mapping / QC Warnings)
    NEEDS_USER_INPUT --> IDENTIFYING_TARGETS: Confirmed & Resumed
    QUALITY_CHECKING --> IDENTIFYING_TARGETS: Auto-Pass (No Blockers)
    IDENTIFYING_TARGETS --> NEEDS_USER_INPUT: Checkpoint 2 (Cell Identity / Conflict Review)
    NEEDS_USER_INPUT --> PLANNING: Targets Confirmed
    PLANNING --> VALIDATING_PLAN
    VALIDATING_PLAN --> NEEDS_USER_INPUT: Checkpoint 3 (Plan Review & Edit)
    NEEDS_USER_INPUT --> EXECUTING: Plan Approved
    EXECUTING --> VALIDATING_RESULTS
    VALIDATING_RESULTS --> INTERPRETING: Checkpoint 4 (Optional Feedback Attached)
    INTERPRETING --> GENERATING_REPORT
    GENERATING_REPORT --> COMPLETED
    EXECUTING --> PARTIALLY_COMPLETED: Non-fatal Skill Failure
    EXECUTING --> FAILED: Fatal Error
    NEEDS_USER_INPUT --> CANCELLED: User Cancelled
```

### The Four Core Checkpoints & Feedback Loop

| Checkpoint | Trigger Condition | User Actions | Signal Emitted to Track B (Metadata-Only) |
| :--- | :--- | :--- | :--- |
| **CP-1: Data Optimization & Mapping** | Uncertain semantic column mappings (`confidence < 0.85`), duplicate IDs, scale ambiguity, or QC warnings | Approve mapping, override target canonical field, acknowledge QC warnings | Mapping override count, column alias candidates, QC warning categories |
| **CP-2: Cell Identity Confirmation** | Automatic marker/cluster identification completed, or conflict with manual user label | Confirm, Reject, Select alternative candidate, Mark as Unknown | Candidate confidence vs. acceptance rate, label conflict frequency |
| **CP-3: Comparison Plan Approval** | Plan & per-dimension comparability matrix generated | Enable/disable optional compatible skills, adjust parameters, inspect privacy/compute routing (cannot bypass safety/comparability hard blocks) | Skill opt-in/opt-out deltas, comparability downgrade counts |
| **CP-4: Result Validation & Feedback** | Execution & scientific validation finished | Rate scientific utility (1–5), flag biological/statistical issues, tag missing analyses, submit textual improvement feedback | Issue category distribution, per-skill satisfaction, optimization triggers |

---

## 4. Module Input / Output Contracts

| Module | Primary Input | Primary Output | Failure / Guardrail Behavior |
| :--- | :--- | :--- | :--- |
| `agent/data_parser` | Uploaded file bytes, URL, or database accession | Immutable `Dataset` + `DatasetVersion` + SHA-256 digest + raw object URI | Rejects unsafe URLs (SSRF/private IP), oversized files, disallowed MIME types |
| `agent/data_optimization` | Raw object URI + format metadata | Standardized internal representation (`.h5ad` / `.parquet` / `.json`) + `OptimizationReport` | Preserves raw file untouched; flags ambiguous mappings for CP-1 |
| `agent/cell_selection` | Standardized dataset + selection mode (`manual`/`automatic`/`hybrid`) | Ranked `CellIdentityCandidate[]` with marker/clustering evidence + `CellProfile` | Never overwrites conflicting user labels; enforces 7 distinct biological entity levels |
| `agent/comparison_planning` | Confirmed `ComparisonTarget[]` + `Dataset[]` + research objective | `DataAvailabilityRecord[]`, `ComparabilityAssessment[]`, validated `ComparisonPlan` | Hard-blocks incompatible dimensions (`NOT_COMPARABLE`) from misleading execution |
| `skills/*` + `agent/skill_router` | Approved `PlanSkillAssignment` + standardized data paths + params | Typed `SkillExecutionResult` with provenance, stats, assumptions, and plot data | Never fabricates outputs on missing data; returns structured `UNAVAILABLE` / error status |
| `execution_router` | Skill `PrivacyManifest` + data sensitivity + compute requirements | Verified `ComputeJobResult` + resource & cost telemetry | **Fail-closed** if 3-level authorization or execution boundary check fails |
| `monitoring/*` | Async privacy-filtered `DecisionEvent` & `FeedbackRecord` | Prometheus metrics, detected issues, `OptimizationSuggestion` diffs, versioned configs | Strictly blocks auto-publish and blocks any policy/security/privacy modifications |

---

## 5. Database Relationships (PostgreSQL — 27 Tables)

All metadata, workflow state, provenance, checkpoints, feedback, privacy authorizations, and developer monitoring records are stored in PostgreSQL; raw/processed biological matrices remain in decoupled Object Storage (`LocalObjectStore` or `S3ObjectStore`).

```mermaid
erDiagram
    organizations ||--o{ users : contains
    users ||--o{ datasets : owns
    datasets ||--o{ dataset_versions : versions
    data_sources ||--o{ datasets : originates
    users ||--o{ comparisons : creates
    comparisons ||--o{ comparison_targets : defines
    cell_profiles ||--o{ comparison_targets : profiles
    comparisons ||--o{ cell_identity_candidates : discovers
    comparison_targets ||--o{ target_confirmations : confirms
    comparisons ||--o{ data_availability_records : assesses
    comparisons ||--o{ comparability_assessments : evaluates
    comparisons ||--o{ comparison_plans : plans
    comparison_plans ||--o{ plan_skill_assignments : schedules
    skill_registry ||--o{ plan_skill_assignments : registers
    comparisons ||--o{ analysis_jobs : runs
    analysis_jobs ||--o{ analysis_results : produces
    comparisons ||--o{ orchestrator_checkpoints : pauses_at
    comparisons ||--o{ user_feedback_records : collects
    comparisons ||--o{ report_records : generates
    users ||--o{ external_authorizations : grants
    users ||--o{ audit_logs : recorded_in
    comparisons ||--o{ decision_events : emits_anonymized
    configuration_versions ||--o{ optimization_suggestions : targets
```

---

## 6. Security Boundaries & Deployment Topology

1. **Tenant & Role Separation**:
   - `researcher`: Owns and accesses only their organization/user datasets, comparisons, checkpoints, and reports.
   - `developer`: Authenticates separately; accesses `/api/v1/developer/*` exclusively through the **Metadata Privacy Filter** (cannot query raw datasets, file downloads, matrices, or user PII).
   - `sysadmin`: Manages system execution environments, organization administration, and security audit inspection.
2. **Containerized Self-Hosted Deployment**:
   - `frontend` (Next.js production build on port 3000)
   - `backend` (FastAPI + Uvicorn on port 8000)
   - `worker` (Celery scientific compute worker sharing storage volume)
   - `postgres` (PostgreSQL 16 with persistent volume)
   - `redis` (Redis 7 message broker & result backend)
   - Optional `minio` (S3-compatible object storage) & external GPU worker profile.
