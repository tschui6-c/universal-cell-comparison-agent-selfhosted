# UCCA Development Guide

## 1. Repository Structure

```text
universal-cell-comparison-agent/
├── frontend/               # Next.js 15 + React 19 + TypeScript + Plotly UI
│   ├── src/app/            # App Router pages (Dashboard, Wizard, Datasets, Reports, Privacy, Developer)
│   ├── src/components/     # Modular UI components (user-interface, developer-dashboard, report-viewer)
│   └── src/lib/            # Typed API client & auth state
├── backend/                # FastAPI application, RBAC auth, privacy gateway, PostgreSQL ORM & Alembic
├── agent/                  # Orchestrator (checkpoints/feedback), parser, optimization, cell selection, planning, report generator
├── skills/                 # Modular Skill Registry + 8 scientific analysis skills
├── execution_router/       # Privacy- and resource-aware compute router & policies
├── execution/              # Compute providers (user_local, institution_server, private_cloud, external_services)
├── monitoring/             # Track B non-blocking logger, Prometheus metrics, issue detector, suggestion engine, version manager
├── security/               # RBAC access control, 3-level authorization, encryption, audit logging, SSRF URL guard
├── models/                 # Shared Pydantic schemas & domain enums
├── configs/                # Version-controlled YAML configurations (agent, routing rules, semantic ontology maps)
├── tests/                  # Unit, integration, scientific benchmark, security & E2E tests
├── docs/                   # Architecture, status, tool registry, privacy, validation & deployment guides
├── scripts/                # Seed scripts, benchmark dataset generator, secret scanner
└── docker/                 # Dockerfiles & Docker Compose configurations
```

## 2. Quick Local Development Setup (Without Docker)

### Prerequisites
- Python 3.12+ (with `uv` or `pip`)
- Node.js 22+ (`npm`)
- PostgreSQL 16+ & Redis 7+ (or run via `docker compose up postgres redis`)

### Step-by-Step
```bash
# 1. Copy environment template
cp .env.example .env

# 2. Create Python virtual environment & install backend/scientific dependencies
uv venv .venv
source .venv/bin/activate
uv pip install -r requirements.txt

# 3. Run PostgreSQL database migrations
alembic upgrade head

# 4. Seed initial developer & researcher accounts + reference skill registry
python scripts/seed_db.py

# 5. Start FastAPI backend (port 8000)
uvicorn backend.api.main:app --reload --port 8000

# 6. In a second terminal, install and run Next.js frontend (port 3000)
cd frontend && npm install && npm run dev
```

## 3. Running Automated Tests

```bash
source .venv/bin/activate
pytest -v
```

Test suites:
- `tests/unit/` — Data optimization, semantic mapping, comparability engine, checkpoint state machine, config rollback
- `tests/scientific/` — Ground-truth Bulk RNA-seq, scRNA-seq (Scanpy), Pathway ORA/GSEA, Morphology, Spatial benchmarks
- `tests/security/` — SSRF URL guard, 3-level external API fail-closed whitelist, RBAC separation, developer metadata privacy filter
- `tests/integration/` — Full PostgreSQL + FastAPI lifecycle from registration → upload → optimize → CP-1 → identify → CP-2 → plan → CP-3 → execute → feedback → developer suggestion approval & rollback

## 4. Configuration Versioning & Developer Optimization Workflow

1. Agent runtime rules live in `configs/agent_config.yaml`, `configs/skill_routing_rules.yaml`, and `configs/semantic_mappings.yaml`.
2. Track B monitoring detects repeated checkpoint overrides, error spikes, or low user feedback ratings and generates an `OptimizationSuggestion` with a proposed diff.
3. Developers inspect the proposal in `/developer`, trigger automated staging validation, and click **Approve & Release** (never auto-published by the Agent).
4. Approved changes create a new `ConfigurationVersion` record + Git commit snapshot and can be rolled back in one click.
5. **Hard Security Guardrail**: Security, authentication, RBAC, and privacy policy files are immutable to the suggestion engine.
