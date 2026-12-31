"""Dynamic Scientific Skill Registry and Skill Router."""

from __future__ import annotations

from typing import Dict, List

from skills.base import ScientificSkill
from skills.cell_function.skill import CellFunctionSkill
from skills.gene_expression.skill import GeneExpressionSkill
from skills.literature_retrieval.skill import LiteratureRetrievalSkill
from skills.metabolism.skill import MetabolismSkill
from skills.morphology.skill import MorphologySkill
from skills.pathway_analysis.skill import PathwayAnalysisSkill
from skills.protein_analysis.skill import ProteinAnalysisSkill
from skills.spatial_analysis.skill import SpatialAnalysisSkill


class SkillRegistry:
    def __init__(self) -> None:
        skills: List[ScientificSkill] = [
            GeneExpressionSkill(),
            PathwayAnalysisSkill(),
            MorphologySkill(),
            ProteinAnalysisSkill(),
            MetabolismSkill(),
            CellFunctionSkill(),
            SpatialAnalysisSkill(),
            LiteratureRetrievalSkill(),
        ]
        self._skills: Dict[str, ScientificSkill] = {s.manifest.name: s for s in skills}

    def get(self, name: str) -> ScientificSkill:
        if name not in self._skills:
            raise KeyError(f"Skill '{name}' is not registered.")
        return self._skills[name]

    def list_manifests(self) -> Dict[str, Dict]:
        return {name: skill.manifest.to_dict() for name, skill in self._skills.items()}

    def all_skills(self) -> List[ScientificSkill]:
        return list(self._skills.values())


_REGISTRY = SkillRegistry()


def get_skill_registry() -> SkillRegistry:
    return _REGISTRY
