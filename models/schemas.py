"""Shared Pydantic schemas, enums, and evidence provenance definitions for UCCA."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class UserRole(str, Enum):
    RESEARCHER = "researcher"
    DEVELOPER = "developer"
    SYSADMIN = "sysadmin"


class EvidenceLevel(str, Enum):
    DIRECT_OBSERVATION = "DIRECT_OBSERVATION"
    STATISTICAL_RESULT = "STATISTICAL_RESULT"
    DATABASE_ANNOTATION = "DATABASE_ANNOTATION"
    LITERATURE_INTERPRETATION = "LITERATURE_INTERPRETATION"
    AI_HYPOTHESIS = "AI_HYPOTHESIS"


class WorkflowState(str, Enum):
    CREATED = "CREATED"
    INGESTING = "INGESTING"
    CLASSIFYING = "CLASSIFYING"
    OPTIMIZING_DATA = "OPTIMIZING_DATA"
    QUALITY_CHECKING = "QUALITY_CHECKING"
    IDENTIFYING_TARGETS = "IDENTIFYING_TARGETS"
    PLANNING = "PLANNING"
    VALIDATING_PLAN = "VALIDATING_PLAN"
    EXECUTING = "EXECUTING"
    VALIDATING_RESULTS = "VALIDATING_RESULTS"
    INTERPRETING = "INTERPRETING"
    GENERATING_REPORT = "GENERATING_REPORT"
    COMPLETED = "COMPLETED"
    NEEDS_USER_INPUT = "NEEDS_USER_INPUT"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class CheckpointType(str, Enum):
    CP1_DATA_OPTIMIZATION = "CP1_DATA_OPTIMIZATION"
    CP2_CELL_IDENTITY = "CP2_CELL_IDENTITY"
    CP3_COMPARISON_PLAN = "CP3_COMPARISON_PLAN"
    CP4_RESULT_FEEDBACK = "CP4_RESULT_FEEDBACK"


class DataSensitivity(str, Enum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    CONFIDENTIAL = "CONFIDENTIAL"
    RESTRICTED_CLINICAL = "RESTRICTED_CLINICAL"


class ExecutionEnvironmentType(str, Enum):
    USER_LOCAL = "user_local"
    INSTITUTION_SERVER = "institution_server"
    PRIVATE_CLOUD = "private_cloud"
    EXTERNAL_SERVICES = "external_services"


class BiologicalEntityLevel(str, Enum):
    INDIVIDUAL_CELL = "individual_cell"
    CELL_TYPE = "cell_type"
    CELL_POPULATION = "cell_population"
    CELL_CLUSTER = "cell_cluster"
    CELL_LINE = "cell_line"
    CELL_STATE = "cell_state"
    EXPERIMENTAL_GROUP = "experimental_group"


class SelectionMode(str, Enum):
    MANUAL = "manual"
    AUTOMATIC = "automatic"
    HYBRID = "hybrid"


class DataAvailabilityStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    MISSING = "MISSING"
    INCOMPATIBLE = "INCOMPATIBLE"
    INVALID = "INVALID"
    PENDING = "PENDING"


class ComparabilityLevel(str, Enum):
    DIRECTLY_COMPARABLE = "DIRECTLY_COMPARABLE"
    COMPARABLE_WITH_ADJUSTMENT = "COMPARABLE_WITH_ADJUSTMENT"
    LIMITED_COMPARABILITY = "LIMITED_COMPARABILITY"
    NOT_COMPARABLE = "NOT_COMPARABLE"


class ModalityType(str, Enum):
    BULK_RNASEQ = "bulk_rnaseq"
    SCRNASEQ = "scrnaseq"
    PROTEOMICS = "proteomics"
    METABOLOMICS = "metabolomics"
    MICROSCOPY_IMAGE = "microscopy_image"
    SPATIAL_TRANSCRIPTOMICS = "spatial_transcriptomics"
    FASTA_SEQUENCE = "fasta_sequence"
    FUNCTIONAL_ASSAY = "functional_assay"
    UNKNOWN = "unknown"


class ProvenanceClaim(BaseModel):
    statement: str
    evidence_level: EvidenceLevel
    source: str
    method: Optional[str] = None
    parameters: Dict[str, Any] = Field(default_factory=dict)
    confidence: Optional[float] = None


class TokenPayload(BaseModel):
    sub: str
    email: str
    role: UserRole
    organization_id: Optional[str] = None
    exp: int


class HealthResponse(BaseModel):
    status: str
    database: str
    redis: str
    active_config_version: str
    timestamp: datetime
