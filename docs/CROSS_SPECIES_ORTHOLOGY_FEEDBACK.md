# UCCA Plan B Feedback & Enhancement Design: Cross-Species Ortholog Comparison

> **Status**: `PROPOSED / ROADMAP`  
> **Target Repository**: `tschui6-c/universal-cell-comparison-agent-selfhosted` (UCCA Plan B)  
> **Affected Modules**: `agent/data_optimization/`, `agent/comparison_planning/engine.py`, Checkpoint 1 UI, `tests/scientific/`  
> **Recorded Date**: 2027-01-01  

---

## 1. Current Behavior & Motivation

Currently, `agent/comparison_planning/engine.py` (`ComparabilityAssessor`) detects mismatched species across datasets (e.g., `Homo sapiens` vs `Mus musculus`) and strictly classifies the dimension as `NOT_COMPARABLE`, blocking downstream differential expression execution.

While this fail-safe behavior correctly prevents scientifically invalid naive comparisons (such as uppercasing mouse symbols to human symbols without orthology verification), real translational biology workflows frequently require rigorous cross-species evaluation.

---

## 2. Scientific Significance of Cross-Species Ortholog Comparison

1. **Preclinical-to-Clinical Translation (Animal Model Validation)**:
   - Evaluates whether drug responses, toxicity signatures, or disease phenotypes observed in mouse/rat/zebrafish models faithfully recapitulate human patient biology.
2. **Distinguishing Conserved Core Mechanisms from Species-Specific Artifacts**:
   - Separates evolutionarily conserved pathways (high clinical translational potential) from mouse-specific immune/metabolic divergence (which frequently causes preclinical-to-clinical drug failure).
3. **Studying Inaccessible Human Tissues & Rare Diseases**:
   - Bridges human organoids/biopsies with genetically engineered animal models when matched human perturbation controls cannot be obtained ethically or practically.

---

## 3. Core Biological Pitfalls & Guardrails (What Must Be Enforced)

1. **Never Do Naive Case-Conversion (`Trp53` → `TP53`)**:
   - Some true 1:1 orthologs have completely different symbols (e.g., Mouse `Fgf15` ↔ Human `FGF19`).
   - Some identical-looking names are **1:many / many:many paralogs** (gene family expansions such as mouse `Cyp` / `Klra` / `Gzmb` subfamilies), where naive merging distorts abundance.
   - Some genes have **no ortholog at all** (e.g., Human `CXCL8`/`IL8` has no direct mouse ortholog).
2. **Never Mix Raw Counts Across Species Directly**:
   - Different gene lengths, GC content, genome annotation completeness, and baseline expression levels cause severe species-driven false positives if raw Human counts and raw Mouse counts are directly tested in a two-sample t-test.
   - **Scientifically valid cross-species comparisons should operate at the within-species effect-size (`log2FC` / Z-score) or pathway/module enrichment (ORA/GSEA NES) level**, or use explicit batch/species integration solely for cell-type label transfer.

---

## 4. Actionable Engineering Plan for UCCA Plan B

### Phase A: High-Confidence 1:1 Ortholog Mapper & Checkpoint 1 Opt-In (Priority 1)
1. **New Module (`agent/data_optimization/ortholog_mapper.py`)**:
   - Bundle a lightweight, versioned **Ensembl BioMart / HCOP high-confidence Human–Mouse 1:1 ortholog lookup table** (keyed by Ensembl stable ID + official HGNC/MGI gene symbols, recording Ensembl release version).
   - Strictly map **only 1:1 high-confidence orthologs** by default; explicitly exclude 1:many, many:many, and unmapped genes rather than silently guessing.
2. **Checkpoint 1 Conditional Opt-In Switch (Contextual Visibility — Never Shown Unnecessarily)**:
   - **Trigger Gate (`ortholog_probe`)**: Run a fast read-only pre-check during Checkpoint 1 preparation:
     - **Same-species comparison** → **Completely hidden** (zero UI clutter).
     - **Cross-species comparison with 0 matched 1:1 orthologs** → **Switch hidden**; retain `NOT_COMPARABLE` with an explicit notice that no high-confidence 1:1 orthologs were found.
     - **Cross-species comparison with verified 1:1 ortholog hits detected (`matched_1to1_count >= 1`)** → **Dynamically surface** the optional switch at **Checkpoint 1 (Data Optimization Review)**:
       - `[ ] Enable verified 1:1 ortholog conversion (Ensembl BioMart / HCOP)` (default: **OFF**).
   - Display a **Transparent Ortholog Mapping Loss Preview** alongside the switch before confirmation:
     - Total input features
     - Detected 1:1 ortholog matches (count & %)
     - Excluded 1:many / many:many paralogs (count & examples)
     - Unmapped / species-specific genes (count & notable marker examples)
3. **Comparability Upgrade (`agent/comparison_planning/engine.py`)**:
   - When cross-species datasets are present **without** opt-in → remain `NOT_COMPARABLE` (hard block preserved).
   - When researcher explicitly enables 1:1 ortholog mapping at Checkpoint 1 → upgrade classification to **`COMPARABLE_WITH_ADJUSTMENT`** (never `DIRECTLY_COMPARABLE`), attaching mandatory adjustment metadata and loss statistics to Section 8 & Section 15 of the 16-section report.

### Phase B: Scientifically Rigorous Cross-Species Comparison Modes (Priority 2)
1. **Mode 1 — Within-Species Effect-Size Concordance (Recommended Default)**:
   - Compute `Treatment vs Control` (`log2FC`, `FDR`) **within Human** and **within Mouse** independently.
   - Align matched 1:1 ortholog pairs and compute:
     - Concordant vs. Discordant gene quadrants (Up-Up, Down-Down, Opposite direction)
     - Spearman rank correlation of `log2FC` across shared 1:1 orthologs
     - Cross-species Pathway/Hallmark NES concordance (e.g., Reactome / MSigDB Hallmark)
2. **Mode 2 — Single-Cell Cross-Species Label Transfer / Integration (Self-Hosted Python Stack)**:
   - Restrict expression matrices to the 1:1 ortholog intersection, apply Harmony / scVI / Seurat-style alignment for shared embedding & cell-type mapping only, while keeping differential expression strictly within-species.

### Phase C: Scientific Validation Tests (`tests/scientific/`)
- Verify unmapped Human vs Mouse remains `NOT_COMPARABLE`.
- Verify opt-in 1:1 mapping correctly translates non-trivial orthologs (e.g., `Fgf15` → `FGF19`, `Trp53` → `TP53`), excludes paralogs/unmapped genes (e.g., `CXCL8`), reports exact mapping loss counts, and upgrades comparability to `COMPARABLE_WITH_ADJUSTMENT`.
