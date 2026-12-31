"""Ontology-backed semantic column mapper with uncertainty flagging and optional whitelist-gated LLM hook."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional
import yaml

from backend.database.config import REPO_ROOT

SEMANTIC_CONFIG_PATH = REPO_ROOT / "configs" / "semantic_mappings.yaml"


def load_semantic_rules() -> Dict[str, Any]:
    with open(SEMANTIC_CONFIG_PATH, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _normalize_col(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def map_columns_semantically(
    columns: List[str],
    *,
    confidence_threshold: float = 0.85,
    user_overrides: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Map dataset columns to canonical biological ontology fields without silently resolving ambiguous fields."""
    rules = load_semantic_rules().get("canonical_fields", {})
    overrides = user_overrides or {}

    mapped: List[Dict[str, Any]] = []
    uncertain: List[Dict[str, Any]] = []
    unmapped: List[str] = []

    for raw_col in columns:
        if raw_col in overrides:
            target = overrides[raw_col]
            ontology = rules.get(target, {}).get("ontology", "UserConfirmed")
            mapped.append(
                {
                    "source_column": raw_col,
                    "canonical_field": target,
                    "ontology": ontology,
                    "confidence": 1.0,
                    "method": "user_confirmed_override",
                    "requires_confirmation": False,
                }
            )
            continue

        norm = _normalize_col(raw_col)
        exact_match = None
        for canonical, spec in rules.items():
            aliases = {_normalize_col(a) for a in spec.get("exact_aliases", [])}
            if norm in aliases:
                exact_match = (canonical, spec.get("ontology", "UCCA"), 0.98)
                break

        if exact_match:
            mapped.append(
                {
                    "source_column": raw_col,
                    "canonical_field": exact_match[0],
                    "ontology": exact_match[1],
                    "confidence": exact_match[2],
                    "method": "ontology_exact_dictionary",
                    "requires_confirmation": False,
                }
            )
            continue

        # Fuzzy keyword check -> explicitly flagged as uncertain for Checkpoint 1
        fuzzy_candidates = []
        for canonical, spec in rules.items():
            for kw in spec.get("fuzzy_keywords", []):
                if kw in norm:
                    fuzzy_candidates.append((canonical, spec.get("ontology", "UCCA"), 0.68, kw))
                    break

        if fuzzy_candidates:
            best = fuzzy_candidates[0]
            entry = {
                "source_column": raw_col,
                "canonical_field": best[0],
                "ontology": best[1],
                "confidence": best[2],
                "method": f"fuzzy_keyword:{best[3]}",
                "alternative_fields": [c[0] for c in fuzzy_candidates[1:]],
                "requires_confirmation": best[2] < confidence_threshold,
            }
            if entry["requires_confirmation"]:
                uncertain.append(entry)
            else:
                mapped.append(entry)
        else:
            # Check if column looks like a sample/replicate column (e.g. Control_1, Treated_Rep2)
            if re.match(r"^[a-z0-9]+(_|\-)?(rep)?\d+$", norm) or any(
                tok in norm for tok in ("ctrl", "control", "treat", "stim", "tumor", "normal", "wt", "ko", "fib", "myo")
            ):
                mapped.append(
                    {
                        "source_column": raw_col,
                        "canonical_field": "sample_measurement_column",
                        "ontology": "UCCA:SampleColumn",
                        "confidence": 0.90,
                        "method": "sample_header_pattern",
                        "requires_confirmation": False,
                    }
                )
            else:
                unmapped.append(raw_col)

    return {
        "mapped_fields": mapped,
        "uncertain_mappings": uncertain,
        "unmapped_columns": unmapped,
        "requires_user_confirmation": len(uncertain) > 0,
        "external_llm_assist_used": False,
        "external_llm_policy_note": (
            "External LLM semantic assist is disabled by default; requires 3-level whitelist authorization "
            "and transmits column headers/metadata only (never raw matrices)."
        ),
    }
