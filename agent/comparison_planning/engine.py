"""Five-component Comparison Planning Engine: Target Resolver, Data Availability Analyzer,
Comparability Assessor (6 biological + 7 technical factors), Analysis Planner, and Plan Validator.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import yaml

from backend.database.config import REPO_ROOT
from models.schemas import ComparabilityLevel, DataAvailabilityStatus

ROUTING_CONFIG_PATH = REPO_ROOT / "configs" / "skill_routing_rules.yaml"

ALL_DIMENSIONS = [
    ("gene_expression", ["bulk_rnaseq", "scrnaseq"]),
    ("pathway_analysis", ["bulk_rnaseq", "scrnaseq", "proteomics"]),
    ("morphology", ["microscopy_image"]),
    ("protein_analysis", ["proteomics"]),
    ("metabolism", ["metabolomics", "bulk_rnaseq", "scrnaseq"]),
    ("cell_function", ["functional_assay", "bulk_rnaseq", "scrnaseq"]),
    ("spatial_analysis", ["spatial_transcriptomics"]),
    ("literature_retrieval", ["bulk_rnaseq", "scrnaseq", "proteomics", "metabolomics", "microscopy_image", "spatial_transcriptomics"]),
]


def load_routing_rules() -> Dict[str, Any]:
    with open(ROUTING_CONFIG_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh).get("routing_rules", {})


class TargetResolver:
    """6.1 Convert confirmed targets and entity metadata into standardized comparison targets (supports 2..N targets)."""

    @staticmethod
    def resolve(targets: List[Dict[str, Any]], max_targets_limit: Optional[int] = None) -> Dict[str, Any]:
        if max_targets_limit is not None and len(targets) > max_targets_limit:
            raise ValueError(f"Number of targets ({len(targets)}) exceeds configured limit ({max_targets_limit}).")
        entity_levels = sorted({t.get("entity_level", "unknown") for t in targets})
        return {
            "target_count": len(targets),
            "comparison_topology": "multi_target" if len(targets) > 2 else ("pairwise" if len(targets) == 2 else "single_or_insufficient"),
            "distinct_entity_levels": entity_levels,
            "mixed_entity_levels": len(entity_levels) > 1,
            "targets": targets,
        }


class DataAvailabilityAnalyzer:
    """6.2 Evaluate per-modality data availability using strict status enums."""

    @staticmethod
    def analyze(datasets: List[Dict[str, Any]], targets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        modalities_present = {d.get("modality", "unknown") for d in datasets}
        failed_qc_modalities = {d.get("modality", "unknown") for d in datasets if d.get("qc_status") == "FAILED"}

        for dim, req_modalities in ALL_DIMENSIONS:
            matching_ds = [d for d in datasets if d.get("modality") in req_modalities]
            if not matching_ds:
                status = DataAvailabilityStatus.MISSING.value
                detail = f"No uploaded or linked dataset provides required modality ({', '.join(req_modalities)})."
            elif all(d.get("qc_status") == "FAILED" for d in matching_ds):
                status = DataAvailabilityStatus.INVALID.value
                detail = "All datasets for this modality failed quality control checks."
            elif len(targets) < 2 and dim != "literature_retrieval":
                status = DataAvailabilityStatus.PENDING.value
                detail = "At least two confirmed comparison targets are required before executing comparative analysis."
            elif dim == "morphology" and len(matching_ds) < 2:
                status = DataAvailabilityStatus.INCOMPATIBLE.value
                detail = "Morphological comparison requires at least 2 microscopy images (one per target/group)."
            else:
                status = DataAvailabilityStatus.AVAILABLE.value
                detail = f"{len(matching_ds)} compatible dataset(s) available ({', '.join(sorted({d['modality'] for d in matching_ds}))})."

            records.append(
                {
                    "modality": dim,
                    "required_input_modalities": req_modalities,
                    "status": status,
                    "matching_dataset_ids": [d["id"] for d in matching_ds],
                    "details": {
                        "message": detail,
                        "qc_failed_present": any(m in failed_qc_modalities for m in req_modalities),
                        "modalities_detected": sorted(modalities_present),
                    },
                }
            )
        return records


class ComparabilityAssessor:
    """6.3 Assess biological (6 factors) and technical (7 factors) compatibility separately per analysis dimension."""

    @staticmethod
    def assess(
        datasets: List[Dict[str, Any]],
        targets: List[Dict[str, Any]],
        availability_records: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        assessments: List[Dict[str, Any]] = []
        avail_map = {r["modality"]: r for r in availability_records}

        for dim, req_modalities in ALL_DIMENSIONS:
            avail = avail_map.get(dim, {})
            if avail.get("status") != DataAvailabilityStatus.AVAILABLE.value:
                assessments.append(
                    {
                        "analysis_dimension": dim,
                        "classification": ComparabilityLevel.NOT_COMPARABLE.value,
                        "biological_factors": {},
                        "technical_factors": {},
                        "required_adjustments": [],
                        "limitations": [avail.get("details", {}).get("message", "Required data unavailable.")],
                        "rationale": f"Dimension '{dim}' is NOT_COMPARABLE because data status is {avail.get('status', 'MISSING')}.",
                    }
                )
                continue

            dim_ds = [d for d in datasets if d.get("modality") in req_modalities]
            species_set = {str(d.get("species")).strip().lower() for d in dim_ds if d.get("species")}
            modality_set = {str(d.get("modality")) for d in dim_ds}
            protocol_set = {str(d.get("assay_protocol")).strip().lower() for d in dim_ds if d.get("assay_protocol")}
            genome_set = {str(d.get("reference_genome")).strip().lower() for d in dim_ds if d.get("reference_genome")}
            norm_set = {str(d.get("normalization_state")).strip().lower() for d in dim_ds if d.get("normalization_state")}
            entity_levels = {str(t.get("entity_level")) for t in targets}

            bio_factors = {
                "species": sorted(species_set) if species_set else ["unspecified"],
                "cell_identity_levels": sorted(entity_levels),
                "tissue_origin": sorted({t.get("biological_metadata", {}).get("tissue_origin", "unspecified") for t in targets}),
                "biological_state": sorted({t.get("biological_metadata", {}).get("biological_state", "context_dependent") for t in targets}),
                "differentiation_stage": sorted({t.get("biological_metadata", {}).get("differentiation_stage", "unspecified") for t in targets}),
                "treatment_conditions": [t.get("label") for t in targets],
            }
            tech_factors = {
                "sequencing_platform_or_modality": sorted(modality_set),
                "experimental_protocol": sorted(protocol_set) if protocol_set else ["unspecified"],
                "reference_genome": sorted(genome_set) if genome_set else ["unspecified"],
                "annotation_version": sorted({d.get("schema_summary", {}).get("annotation_version", "hgnc_standard") for d in dim_ds}),
                "normalization": sorted(norm_set) if norm_set else ["unknown"],
                "batch_effects": "multi_dataset_batch_present" if len(dim_ds) > 1 else "single_dataset_internal",
                "experimental_design": f"{len(targets)} targets across {len(dim_ds)} dataset(s)",
            }

            adjustments: List[str] = []
            limitations: List[str] = []
            classification = ComparabilityLevel.DIRECTLY_COMPARABLE.value

            # Hard scientific incompatibilities
            if len(species_set) > 1:
                classification = ComparabilityLevel.NOT_COMPARABLE.value
                limitations.append(
                    f"Cross-species datasets detected ({sorted(species_set)}) without explicit ortholog mapping."
                )
            elif dim == "gene_expression" and {"bulk_rnaseq", "scrnaseq"}.issubset(modality_set):
                classification = ComparabilityLevel.LIMITED_COMPARABILITY.value
                adjustments.append("Requires pseudobulk aggregation of scRNA-seq before comparing with bulk RNA-seq.")
                limitations.append("Bulk RNA-seq and scRNA-seq have different capture efficiencies, dropout rates, and variance structures.")
            elif len(entity_levels) > 1:
                classification = ComparabilityLevel.LIMITED_COMPARABILITY.value
                limitations.append(f"Comparing distinct biological entity levels ({sorted(entity_levels)}) requires cautious interpretation.")

            # Technical adjustments (if not already NOT_COMPARABLE)
            if classification != ComparabilityLevel.NOT_COMPARABLE.value:
                if len(norm_set) > 1:
                    if classification == ComparabilityLevel.DIRECTLY_COMPARABLE.value:
                        classification = ComparabilityLevel.COMPARABLE_WITH_ADJUSTMENT.value
                    adjustments.append(f"Harmonize mismatched expression scales ({sorted(norm_set)}) prior to differential testing.")
                if len(genome_set) > 1:
                    if classification == ComparabilityLevel.DIRECTLY_COMPARABLE.value:
                        classification = ComparabilityLevel.COMPARABLE_WITH_ADJUSTMENT.value
                    adjustments.append(f"Reconcile reference genome versions ({sorted(genome_set)}) via HGNC gene symbol intersection.")
                if len(dim_ds) > 1 and dim in ("gene_expression", "protein_analysis"):
                    if classification == ComparabilityLevel.DIRECTLY_COMPARABLE.value:
                        classification = ComparabilityLevel.COMPARABLE_WITH_ADJUSTMENT.value
                    adjustments.append("Account for cross-dataset batch effect; report batch limitation in results.")
                if not species_set:
                    limitations.append("Species metadata unspecified; assuming compatible gene symbol namespace.")
                if dim in ("cell_function", "metabolism") and not ({"functional_assay", "metabolomics"} & modality_set):
                    if classification == ComparabilityLevel.DIRECTLY_COMPARABLE.value:
                        classification = ComparabilityLevel.COMPARABLE_WITH_ADJUSTMENT.value
                    limitations.append("Derived indirectly from gene expression signatures (labeled INDIRECT_PREDICTION, not direct wet-lab assay).")

            rationale = (
                f"Assessed '{dim}' as {classification} across {len(dim_ds)} dataset(s) and {len(targets)} target(s)."
                + (f" Adjustments: {'; '.join(adjustments)}" if adjustments else "")
            )
            assessments.append(
                {
                    "analysis_dimension": dim,
                    "classification": classification,
                    "biological_factors": bio_factors,
                    "technical_factors": tech_factors,
                    "required_adjustments": adjustments,
                    "limitations": limitations,
                    "rationale": rationale,
                }
            )
        return assessments


class AnalysisPlanner:
    """6.4 Select appropriate scientific skills dynamically based on availability, comparability, objective, and privacy."""

    @staticmethod
    def build_plan(
        *,
        research_objective: str,
        datasets: List[Dict[str, Any]],
        targets: List[Dict[str, Any]],
        availability_records: List[Dict[str, Any]],
        comparability_assessments: List[Dict[str, Any]],
        execution_env: str,
        skill_manifests: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        rules = load_routing_rules()
        avail_map = {r["modality"]: r for r in availability_records}
        comp_map = {c["analysis_dimension"]: c for c in comparability_assessments}
        max_sensitivity = _highest_sensitivity([d.get("sensitivity", "INTERNAL") for d in datasets])
        assignments: List[Dict[str, Any]] = []

        for skill_name, manifest in skill_manifests.items():
            rule = rules.get(skill_name, {})
            avail = avail_map.get(skill_name, {"status": "MISSING", "required_input_modalities": manifest.get("supported_input_types", [])})
            comp = comp_map.get(skill_name, {"classification": "NOT_COMPARABLE", "limitations": []})
            requires_ext = bool(manifest.get("privacy_manifest", {}).get("requires_external_network", False))

            missing_data = [] if avail.get("status") == "AVAILABLE" else avail.get("required_input_modalities", [])
            limitations = list(comp.get("limitations", []))

            if not rule.get("enabled", True):
                selection_status = "UNAVAILABLE"
                rationale = "Skill disabled by current agent routing configuration."
                user_enabled = False
            elif avail.get("status") != "AVAILABLE":
                selection_status = "UNAVAILABLE"
                rationale = f"Required data missing or invalid ({avail.get('status')}); skill will not be executed."
                user_enabled = False
            elif comp.get("classification") == ComparabilityLevel.NOT_COMPARABLE.value:
                selection_status = "BLOCKED"
                rationale = f"Scientifically blocked: {comp.get('rationale')}"
                user_enabled = False
            elif requires_ext and max_sensitivity == "RESTRICTED_CLINICAL":
                selection_status = "BLOCKED"
                rationale = "Privacy-blocked: RESTRICTED_CLINICAL datasets prohibit external network calls."
                user_enabled = False
            else:
                # Dynamically decide SELECTED vs OPTIONAL
                if skill_name in ("gene_expression", "pathway_analysis", "morphology", "protein_analysis", "spatial_analysis"):
                    selection_status = "SELECTED"
                    user_enabled = True
                    rationale = (
                        f"Selected based on available modality and {comp['classification']} compatibility "
                        f"for objective: '{research_objective[:80]}'."
                    )
                else:
                    selection_status = "OPTIONAL"
                    user_enabled = skill_name in ("cell_function", "metabolism")
                    rationale = (
                        f"Available as supplementary/optional analysis ({comp['classification']}); "
                        + ("requires external authorization before network call." if requires_ext else "executes locally on CPU.")
                    )

            # Determine CPU vs GPU compute requirement honestly
            n_cells = max(
                [int(d.get("schema_summary", {}).get("dimensions", {}).get("n_cells", 0)) for d in datasets] or [0]
            )
            gpu_threshold = int(rule.get("gpu_cell_threshold", 250000))
            needs_gpu = bool(rule.get("requires_gpu", False)) or (n_cells >= gpu_threshold)

            assignments.append(
                {
                    "skill_name": skill_name,
                    "selection_status": selection_status,
                    "selection_rationale": rationale,
                    "required_data": manifest.get("supported_input_types", []),
                    "missing_data": missing_data,
                    "scientific_limitations": limitations,
                    "selected_tools": manifest.get("dependencies", []),
                    "compute_requirements": {
                        "device": "gpu_preferred" if needs_gpu else "cpu",
                        "estimated_ram_mb": manifest.get("compute_requirements", {}).get("estimated_ram_mb", 512),
                        "gpu_required": False,
                        "gpu_reason": "Dataset scale fits comfortably on CPU; GPU not required." if not needs_gpu else "Large scale dataset.",
                    },
                    "execution_environment": "external_services" if requires_ext else execution_env,
                    "privacy_requirements": {
                        "dataset_max_sensitivity": max_sensitivity,
                        "requires_external_network": requires_ext,
                        "requires_3_level_whitelist": requires_ext,
                        "external_fields_only": manifest.get("privacy_manifest", {}).get("external_fields_sent", []),
                    },
                    "parameters": manifest.get("default_parameters", {}),
                    "user_enabled": user_enabled,
                }
            )

        return {
            "research_objective": research_objective,
            "target_count": len(targets),
            "dataset_count": len(datasets),
            "execution_environment": execution_env,
            "assignments": assignments,
        }


class PlanValidator:
    """6.5 Validate proposed or user-edited plan without allowing bypass of scientific or security guardrails."""

    @staticmethod
    def validate(plan: Dict[str, Any], user_edits: Optional[List[Dict[str, Any]]] = None) -> Tuple[bool, List[str], List[str], List[Dict[str, Any]]]:
        errors: List[str] = []
        warnings: List[str] = []
        assignments = [dict(a) for a in plan.get("assignments", [])]
        edit_map = {e["skill_name"]: e for e in (user_edits or [])}

        for a in assignments:
            sname = a["skill_name"]
            if sname in edit_map:
                edit = edit_map[sname]
                requested_enable = bool(edit.get("user_enabled", a["user_enabled"]))
                if requested_enable and a["selection_status"] in ("BLOCKED", "UNAVAILABLE"):
                    errors.append(
                        f"Cannot enable '{sname}': blocked by essential scientific validation or privacy restriction ({a['selection_rationale']})."
                    )
                else:
                    a["user_enabled"] = requested_enable
                    if not requested_enable and a["selection_status"] == "SELECTED":
                        a["selection_status"] = "DESELECTED_BY_USER"
                    if "parameters" in edit and isinstance(edit["parameters"], dict):
                        a["parameters"] = {**a.get("parameters", {}), **edit["parameters"]}

        enabled_skills = [a["skill_name"] for a in assignments if a["user_enabled"]]
        if not enabled_skills:
            warnings.append("No executable analysis skills are currently enabled; report will document incompatibility/missing data only.")

        if "pathway_analysis" in enabled_skills and "gene_expression" not in enabled_skills:
            warnings.append("Pathway enrichment enabled without gene_expression; will attempt gene-list extraction from raw input if available.")

        return (len(errors) == 0), errors, warnings, assignments


def _highest_sensitivity(levels: List[str]) -> str:
    order = {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2, "RESTRICTED_CLINICAL": 3}
    if not levels:
        return "INTERNAL"
    return max(levels, key=lambda s: order.get(s, 1))
