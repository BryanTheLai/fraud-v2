from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from fraud_v2.domain.entities import EntityRef
from fraud_v2.domain.enums import (
    ActionExecutionMode,
    DecisionAction,
    FeatureFreshnessStatus,
    RiskTier,
)
from fraud_v2.features.registry import FeatureValue


class RiskSignal(BaseModel):
    code: str
    severity: int = Field(ge=0, le=100)
    safe_reason: str
    source: str


class FeatureVector(BaseModel):
    target_entity: EntityRef
    as_of: datetime
    values: dict[str, float | int | str | bool]
    freshness: dict[str, FeatureFreshnessStatus]
    source_event_ids: list[str] = Field(default_factory=list)
    feature_set_version: str = "feature-set-v1"
    definition_versions: dict[str, str] = Field(default_factory=dict)
    feature_values: list[FeatureValue] = Field(default_factory=list)


class DependencyStatus(StrEnum):
    HEALTHY = "HEALTHY"
    STALE = "STALE"
    MISSING = "MISSING"
    UNAVAILABLE = "UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    BYPASSED = "BYPASSED"


class DependencyImpact(StrEnum):
    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class DecisionScoreBreakdown(BaseModel):
    rules_score: int = Field(default=0, ge=0, le=100)
    model_score: int = Field(default=0, ge=0, le=100)
    graph_score: int = Field(default=0, ge=0, le=100)
    gateway_score: int = Field(default=0, ge=0, le=100)
    final_score: int = Field(default=0, ge=0, le=100)
    scoring_formula_version: str = "weighted-signals-v1"


class DependencyDegradation(BaseModel):
    dependency_name: str
    status: DependencyStatus
    impact: DependencyImpact
    fallback_mode: str
    detail: str


class DecisionRequest(BaseModel):
    target_entity: EntityRef
    as_of: datetime = Field(default_factory=lambda: datetime.now(UTC))
    amount: float = Field(default=0.0, ge=0)
    context: dict[str, str | float | int | bool] = Field(default_factory=dict)


class DecisionResponse(BaseModel):
    decision_id: UUID = Field(default_factory=uuid4)
    target_entity: EntityRef
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    risk_score: int = Field(ge=0, le=100)
    risk_tier: RiskTier
    action: DecisionAction
    signals: list[RiskSignal]
    feature_vector: FeatureVector
    policy_version: str
    model_version: str | None = None
    graph_version: str | None = "networkx-local-v1"
    gateway_signal_set_version: str | None = "gateway-signal-set-v1"
    feature_set_version: str | None = None
    degraded: bool = False
    safe_reasons: list[str]
    unsafe_internal_reasons: list[str] = Field(default_factory=list)
    score_breakdown: DecisionScoreBreakdown = Field(default_factory=DecisionScoreBreakdown)
    degraded_dependencies: list[DependencyDegradation] = Field(default_factory=list)
    simulated_action_only: bool = True
    action_execution_mode: ActionExecutionMode = ActionExecutionMode.SIMULATED
    policy_outcome_code: str = "UNSET"
    reasoning_trace_id: UUID = Field(default_factory=uuid4)
