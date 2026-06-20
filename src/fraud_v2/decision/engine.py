from __future__ import annotations

from fraud_v2.domain.decisions import (
    DecisionRequest,
    DecisionResponse,
    DecisionScoreBreakdown,
    DependencyDegradation,
    DependencyImpact,
    DependencyStatus,
    FeatureVector,
    RiskSignal,
)
from fraud_v2.domain.enums import ActionExecutionMode, FeatureFreshnessStatus
from fraud_v2.features.builder import FeatureBuilder
from fraud_v2.graph.service import GraphService
from fraud_v2.policy.thresholds import ThresholdPolicy, default_threshold_policy
from fraud_v2.rules.engine import RuleEngine
from fraud_v2.storage.ports import FraudStore


class DecisionEngine:
    def __init__(self, store: FraudStore, policy: ThresholdPolicy | None = None) -> None:
        self.store = store
        self.policy = policy or default_threshold_policy()
        self.rules = RuleEngine()

    def score(self, request: DecisionRequest) -> DecisionResponse:
        response = self.preview(request)
        self.store.save_decision(response)
        return response

    def preview(self, request: DecisionRequest) -> DecisionResponse:
        events = self.store.list_events()
        features = FeatureBuilder(events).build(request.target_entity, request.as_of)
        graph = GraphService(events)
        graph_distance = graph.distance_to_confirmed_fraud(request.target_entity)
        signals = self.rules.evaluate(features, graph_distance)
        if request.amount >= self.policy.high_request_amount_threshold:
            signals.append(
                RiskSignal(
                    code="HIGH_REQUEST_AMOUNT",
                    severity=self.policy.high_request_amount_severity,
                    safe_reason=self.policy.high_request_amount_reason,
                    source="policy",
                )
            )
        breakdown = self._score_breakdown(signals, features)
        score = breakdown.final_score
        degraded_dependencies = self._degraded_dependencies(features)
        degraded = bool(degraded_dependencies)
        tier, action = self.policy.tier_action(score, degraded)
        feature_set_version = features.feature_set_version
        response = DecisionResponse(
            target_entity=request.target_entity,
            risk_score=score,
            risk_tier=tier,
            action=action,
            signals=signals,
            feature_vector=features,
            policy_version=self.policy.version,
            model_version="rules-graph-local-v1",
            feature_set_version=feature_set_version,
            degraded=degraded,
            safe_reasons=[signal.safe_reason for signal in signals]
            or ["No major risk signals found."],
            unsafe_internal_reasons=[signal.code for signal in signals],
            score_breakdown=breakdown,
            degraded_dependencies=degraded_dependencies,
            simulated_action_only=True,
            action_execution_mode=ActionExecutionMode.SIMULATED,
            policy_outcome_code=self._policy_outcome_code(
                tier=tier.value,
                action=action.value,
                degraded=degraded,
            ),
        )
        return response

    def _score_breakdown(
        self, signals: list[RiskSignal], features: FeatureVector
    ) -> DecisionScoreBreakdown:
        rules_score = min(
            100, sum(signal.severity for signal in signals if signal.source in {"rules", "policy"})
        )
        graph_score = min(
            100, sum(signal.severity for signal in signals if signal.source == "graph")
        )
        gateway_score = min(
            100, sum(signal.severity for signal in signals if signal.source == "gateway")
        )
        model_score = 0
        weighted_sum = min(100, rules_score + graph_score + gateway_score + model_score)
        degraded = self._is_degraded(features)
        final_score = (
            max(self.policy.degraded_min_score, weighted_sum) if degraded else weighted_sum
        )
        return DecisionScoreBreakdown(
            rules_score=rules_score,
            model_score=model_score,
            graph_score=graph_score,
            gateway_score=gateway_score,
            final_score=final_score,
            scoring_formula_version="weighted-signals-v1",
        )

    def _is_degraded(self, features: FeatureVector) -> bool:
        return any(
            status == FeatureFreshnessStatus.DEGRADED for status in features.freshness.values()
        ) or any(status == FeatureFreshnessStatus.STALE for status in features.freshness.values())

    def _degraded_dependencies(self, features: FeatureVector) -> list[DependencyDegradation]:
        degradations: list[DependencyDegradation] = []
        for name, status in features.freshness.items():
            if status == FeatureFreshnessStatus.FRESH:
                continue
            dependency_status = {
                FeatureFreshnessStatus.STALE: DependencyStatus.STALE,
                FeatureFreshnessStatus.MISSING: DependencyStatus.MISSING,
                FeatureFreshnessStatus.DEGRADED: DependencyStatus.UNAVAILABLE,
            }[status]
            impact = (
                DependencyImpact.HIGH
                if name.startswith("gateway_") or name == "consortium_known_bad_identifier"
                else DependencyImpact.MEDIUM
            )
            degradations.append(
                DependencyDegradation(
                    dependency_name=name,
                    status=dependency_status,
                    impact=impact,
                    fallback_mode=(
                        "manual_review" if impact != DependencyImpact.LOW else "rules_only"
                    ),
                    detail=f"{name} is {status.value.lower()} at decision time.",
                )
            )
        return degradations

    def _policy_outcome_code(self, *, tier: str, action: str, degraded: bool) -> str:
        health = "DEGRADED" if degraded else "HEALTHY"
        return f"{tier}_{action}_{health}"
