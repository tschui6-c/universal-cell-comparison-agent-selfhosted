"""Base Scientific Skill interface, strict manifest schema, and result contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SkillManifest:
    name: str
    version: str
    category: str
    description: str
    supported_input_types: List[str]
    data_requirements: Dict[str, Any]
    dependencies: List[str]
    compute_requirements: Dict[str, Any]
    privacy_manifest: Dict[str, Any]
    expected_outputs: List[str]
    validation_rules: List[str]
    failure_conditions: List[str]
    default_parameters: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "category": self.category,
            "description": self.description,
            "supported_input_types": self.supported_input_types,
            "data_requirements": self.data_requirements,
            "dependencies": self.dependencies,
            "compute_requirements": self.compute_requirements,
            "privacy_manifest": self.privacy_manifest,
            "expected_outputs": self.expected_outputs,
            "validation_rules": self.validation_rules,
            "failure_conditions": self.failure_conditions,
            "default_parameters": self.default_parameters,
        }


@dataclass
class SkillExecutionContext:
    comparison_id: str
    research_objective: str
    targets: List[Dict[str, Any]]
    datasets: List[Dict[str, Any]]
    parameters: Dict[str, Any]
    prior_results: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    allow_external_network: bool = False


@dataclass
class SkillExecutionOutput:
    skill_name: str
    skill_version: str
    status: str  # SUCCESS, UNAVAILABLE, FAILED
    evidence_level: str
    summary: Dict[str, Any]
    tables: Dict[str, Any]
    charts: Dict[str, Any]
    statistical_assumptions: List[str]
    limitations: List[str]
    reproducibility: Dict[str, Any]
    validation_passed: bool = True
    validation_notes: List[str] = field(default_factory=list)


class ScientificSkill(ABC):
    manifest: SkillManifest

    @abstractmethod
    def execute(self, ctx: SkillExecutionContext) -> SkillExecutionOutput:
        """Execute genuine scientific calculation and return traceable results."""
