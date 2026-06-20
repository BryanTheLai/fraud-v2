from datetime import UTC, datetime

from fraud_v2.converters.gateway_signals import GatewaySignalConverter, default_gateway_entity_refs
from fraud_v2.decision.engine import DecisionEngine
from fraud_v2.domain.decisions import DecisionRequest
from fraud_v2.domain.entities import EntityRef
from fraud_v2.domain.enums import (
    ActionExecutionMode,
    DecisionAction,
    EntityType,
    GatewaySignalStatus,
    GatewaySignalType,
    RiskTier,
)
from fraud_v2.storage.sqlite_store import SQLiteStore
from fraud_v2.synthetic.generator import SyntheticFraudGenerator


def test_decision_engine_scores_high_risk_user(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    dataset = SyntheticFraudGenerator(seed=1).generate(users=50)
    store.add_events(dataset.events)
    as_of = max(event.occurred_at for event in dataset.events)

    decision = DecisionEngine(store).score(
        DecisionRequest(
            target_entity=EntityRef(entity_type=EntityType.USER, entity_id="user_00000"),
            as_of=as_of,
            amount=1000,
        )
    )

    assert decision.risk_tier == RiskTier.RED
    assert decision.action == DecisionAction.BLOCK
    assert decision.safe_reasons
    assert decision.score_breakdown.final_score == decision.risk_score
    assert decision.action_execution_mode == ActionExecutionMode.SIMULATED
    assert decision.simulated_action_only is True


def test_decision_engine_scores_low_risk_user(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    dataset = SyntheticFraudGenerator(seed=1).generate(users=50)
    store.add_events(dataset.events)
    early_as_of = dataset.events[20].occurred_at

    decision = DecisionEngine(store).score(
        DecisionRequest(
            target_entity=EntityRef(entity_type=EntityType.USER, entity_id="user_00049"),
            as_of=early_as_of,
            amount=50,
        )
    )

    assert decision.risk_score <= 20
    assert decision.action == DecisionAction.APPROVE
    assert decision.degraded_dependencies == []


def test_decision_engine_preview_does_not_persist_decision(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    dataset = SyntheticFraudGenerator(seed=1).generate(users=50)
    store.add_events(dataset.events)
    as_of = max(event.occurred_at for event in dataset.events)

    decision = DecisionEngine(store).preview(
        DecisionRequest(
            target_entity=EntityRef(entity_type=EntityType.USER, entity_id="user_00000"),
            as_of=as_of,
            amount=1000,
        )
    )

    assert decision.risk_tier == RiskTier.RED
    assert store.list_decisions() == []


def test_decision_engine_uses_gateway_contract_and_marks_degraded_dependencies(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    dataset = SyntheticFraudGenerator(seed=1).generate(users=20)
    store.add_events(dataset.events)
    as_of = max(event.occurred_at for event in dataset.events)
    store.add_event(
        GatewaySignalConverter().to_event(
            provider="mock_consortium",
            signal_type=GatewaySignalType.CONSORTIUM,
            status=GatewaySignalStatus.STALE,
            safe_summary="Stale consortium feed.",
            entity_refs=default_gateway_entity_refs(user_id="user_00000", device_id="dev_00000"),
            signal_values={"known_bad_identifier": True},
            observed_at=as_of,
        )
    )

    decision = DecisionEngine(store).preview(
        DecisionRequest(
            target_entity=EntityRef(entity_type=EntityType.USER, entity_id="user_00000"),
            as_of=as_of,
            amount=1000,
        )
    )

    assert decision.degraded is True
    assert any(
        item.dependency_name == "consortium_known_bad_identifier"
        for item in decision.degraded_dependencies
    )
    assert decision.score_breakdown.gateway_score >= 55
    assert decision.policy_outcome_code.endswith("DEGRADED")


def test_decision_engine_keeps_same_type_gateway_denies_across_providers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    as_of = datetime(2026, 5, 8, 12, tzinfo=UTC)
    entity_refs = default_gateway_entity_refs(user_id="user_gateway")
    converter = GatewaySignalConverter()
    store.add_event(
        converter.to_event(
            provider="provider_a",
            signal_type=GatewaySignalType.KYC,
            status=GatewaySignalStatus.DENY,
            safe_summary="Provider A denied synthetic local KYC.",
            entity_refs=entity_refs,
            signal_values={"synthetic_identity_hint": True},
            observed_at=datetime(2026, 5, 8, 11, 50, tzinfo=UTC),
        )
    )
    store.add_event(
        converter.to_event(
            provider="provider_b",
            signal_type=GatewaySignalType.KYC,
            status=GatewaySignalStatus.OK,
            safe_summary="Provider B passed synthetic local KYC.",
            entity_refs=entity_refs,
            signal_values={"synthetic_identity_hint": False},
            observed_at=datetime(2026, 5, 8, 11, 55, tzinfo=UTC),
        )
    )

    decision = DecisionEngine(store).preview(
        DecisionRequest(
            target_entity=EntityRef(entity_type=EntityType.USER, entity_id="user_gateway"),
            as_of=as_of,
            amount=100,
        )
    )

    assert decision.feature_vector.values["gateway_deny_flag"] is True
    assert decision.score_breakdown.gateway_score >= 55
    assert "GATEWAY_DENY_SIGNAL" in decision.unsafe_internal_reasons


def test_decision_engine_excludes_expired_gateway_signals_from_active_risk(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    as_of = datetime(2026, 5, 8, 12, tzinfo=UTC)
    store.add_event(
        GatewaySignalConverter().to_event(
            provider="provider_a",
            signal_type=GatewaySignalType.KYC,
            status=GatewaySignalStatus.DENY,
            safe_summary="Expired synthetic KYC deny.",
            entity_refs=default_gateway_entity_refs(user_id="user_expired"),
            signal_values={"synthetic_identity_hint": True},
            observed_at=datetime(2026, 5, 8, 10, tzinfo=UTC),
            expires_in_seconds=1,
        )
    )

    decision = DecisionEngine(store).preview(
        DecisionRequest(
            target_entity=EntityRef(entity_type=EntityType.USER, entity_id="user_expired"),
            as_of=as_of,
            amount=100,
        )
    )

    assert decision.feature_vector.values["gateway_deny_flag"] is False
    assert decision.score_breakdown.gateway_score == 0
    assert "GATEWAY_DENY_SIGNAL" not in decision.unsafe_internal_reasons
    assert decision.degraded is True
    assert any(item.status.value == "STALE" for item in decision.degraded_dependencies)
