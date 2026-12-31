# UCCA Privacy & Security Architecture

## 1. Hybrid Processing Tiers

UCCA supports four execution environments with explicit trust boundaries:

1. **User-Side Local Processing (`user_local`)**: Data stays on the local host/container; zero external egress.
2. **Institution-Side Server Processing (`institution_server`)**: Executes inside an institution-controlled compute cluster via configured worker adapter.
3. **Private Cloud Processing (`private_cloud`)**: Isolated tenant-controlled cloud compute / GPU worker (pending external credentials).
4. **Authorized External Services (`external_services`)**: Strictly gated behind the 3-level External API Whitelist and Privacy-Aware Execution Router.

## 2. Fail-Closed Privacy-Aware Execution Router

Before any Skill or external helper runs, `execution_router/router.py` evaluates:

1. **Dataset Sensitivity Classification**: `PUBLIC`, `INTERNAL`, `CONFIDENTIAL`, `RESTRICTED_CLINICAL`
2. **Skill Privacy Manifest**: Declares required fields, whether external network calls occur, and maximum supported sensitivity
3. **Execution Environment Boundary**: Ensures `RESTRICTED_CLINICAL` and `CONFIDENTIAL` datasets cannot leave local/institution/private tiers
4. **Three-Level External API Whitelist** (mandatory for any external service call):
   - **Level 1 — Service-Level Authorization**: Approved provider, exact service/model ID, expiration timestamp, explicit distinction between `no_training` policy and `zero_retention` policy
   - **Level 2 — Data-Level Authorization**: Explicitly approved data categories and allowed field names (e.g., `column_headers_only`, `public_gene_symbols` — raw expression matrices blocked by default)
   - **Level 3 — Task-Level Authorization**: Scoped to the specific `comparison_id`, purpose, and active expiration window

If **any** check cannot be verified, the router **fails closed** (`PrivacyAuthorizationError`) and logs a structured entry to `audit_logs`.

## 3. URL Ingestion SSRF & Malicious Input Protections

`security/url_guard.py` protects `POST /api/v1/comparisons/{id}/datasets/url` against SSRF and abuse:
- Protocol allowlist: `https://` (and optional configurable `http://` for public bioinformatics mirrors only; `file://`, `ftp://`, `gopher://`, `data://` strictly blocked)
- DNS resolution & IP validation prior to connection and on every redirect hop (DNS rebinding protection): blocks loopback (`127.0.0.0/8`, `::1`), RFC1918 private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local / cloud metadata (`169.254.0.0/16`, `fe80::/10`), multicast, and reserved ranges
- Hard redirect cap (max 3 redirects), connection/read timeouts (15s), streaming max byte cap (default 50 MB), and MIME/magic-byte verification

## 4. Developer Metadata Privacy Filter

Track B developer monitoring operates with **Metadata-Only Access by Default**:
- Separate authentication & RBAC (`developer` role cannot access `/api/v1/datasets/{id}/download` or raw biological matrices)
- `backend/privacy_gateway/metadata_filter.py` automatically strips raw matrices, file payloads, file system paths containing user identifiers, private URLs, email addresses, and clinical identifiers before persisting `decision_events`
- Exposes only anonymized task UUIDs, lifecycle states, selected skills, tool versions, execution durations, error categories, resource metrics, checkpoint override counts, structured decision summaries, evidence counts, and configuration versions
- **Never** exposes hidden LLM chain-of-thought; **never** allows Agent-generated optimization suggestions to modify privacy, access control, authentication, or security policies.
