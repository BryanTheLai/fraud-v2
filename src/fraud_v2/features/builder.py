from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from fraud_v2.domain.decisions import FeatureVector
from fraud_v2.domain.entities import EntityRef
from fraud_v2.domain.enums import (
    EntityType,
    EventType,
    FeatureFreshnessStatus,
    GatewaySignalStatus,
    GatewaySignalType,
    LabelValue,
)
from fraud_v2.domain.events import (
    ApplicationSubmitted,
    BehavioralSignalObserved,
    CameraMetadataObserved,
    ChargebackReceived,
    DeviceObserved,
    EventEnvelope,
    GatewaySignalObserved,
    LabelCreated,
    LoginAttempt,
    PaymentAttempted,
)
from fraud_v2.features.registry import FeatureValue, default_feature_registry


class FeatureBuilder:
    def __init__(self, events: list[EventEnvelope]) -> None:
        self.events = sorted(events, key=lambda event: event.occurred_at)
        self.registry = default_feature_registry()

    def build(self, target: EntityRef, as_of) -> FeatureVector:  # type: ignore[no-untyped-def]
        user_id = target.entity_id
        events = [event for event in self.events if event.occurred_at <= as_of]
        user_events = [event for event in events if self._has_user(event, user_id)]
        latest_device = self._latest_device(user_events)
        device_events = [
            event for event in events if latest_device and self._has_device(event, latest_device)
        ]
        one_hour = as_of - timedelta(hours=1)
        three_minutes = as_of - timedelta(minutes=3)
        ten_minutes = as_of - timedelta(minutes=10)
        day = as_of - timedelta(days=1)

        failed_login_count_3m = sum(
            1
            for event in user_events
            if event.event_type == EventType.LOGIN_ATTEMPT
            and event.occurred_at >= three_minutes
            and isinstance(event.payload, LoginAttempt)
            and not event.payload.success
        )
        applications_per_device_1h = sum(
            1
            for event in device_events
            if event.event_type == EventType.APPLICATION_SUBMITTED and event.occurred_at >= one_hour
        )
        distinct_users_on_device_1h = len(
            {
                event.payload.user_id
                for event in device_events
                if event.occurred_at >= one_hour
                and isinstance(
                    event.payload, ApplicationSubmitted | DeviceObserved | PaymentAttempted
                )
            }
        )
        payment_attempt_count_10m = sum(
            1
            for event in user_events
            if event.event_type == EventType.PAYMENT_ATTEMPTED and event.occurred_at >= ten_minutes
        )
        payment_amount_24h = sum(
            float(event.payload.amount)
            for event in user_events
            if isinstance(event.payload, PaymentAttempted) and event.occurred_at >= day
        )
        chargebacks_total = sum(
            1 for event in user_events if isinstance(event.payload, ChargebackReceived)
        )
        confirmed_fraud_label = any(
            isinstance(event.payload, LabelCreated)
            and event.payload.label_value == LabelValue.FRAUD
            for event in user_events
        )
        declared_income = self._latest_declared_income(user_events)
        declared_income_leading_digit = self._leading_digit(declared_income)
        benford_declared_income_deviation = self._benford_deviation(declared_income_leading_digit)
        virtual_camera_flag = any(
            isinstance(event.payload, CameraMetadataObserved)
            and (
                event.payload.camera_model is None
                or (event.payload.software_tag or "").lower()
                in {"snap camera", "obs virtual camera"}
            )
            for event in user_events
        )
        low_behavior_entropy = any(
            isinstance(event.payload, BehavioralSignalObserved)
            and (
                event.payload.keystroke_interval_ms_stddev < 5
                or event.payload.mouse_path_entropy < 0.5
            )
            for event in user_events
        )
        latest_gateway_signals = self._latest_gateway_signals(user_events)
        active_gateway_signals = self._active_gateway_signals(
            latest_gateway_signals.values(), as_of=as_of
        )
        gateway_review_required = any(
            signal.status == GatewaySignalStatus.REVIEW for signal in active_gateway_signals
        )
        gateway_deny_flag = any(
            signal.status == GatewaySignalStatus.DENY for signal in active_gateway_signals
        )
        consortium_known_bad_identifier = any(
            signal.signal_type == GatewaySignalType.CONSORTIUM
            and bool(signal.signal_values.get("known_bad_identifier"))
            for signal in active_gateway_signals
        )

        values: dict[str, float | int | str | bool] = {
            "failed_login_count_3m": failed_login_count_3m,
            "applications_per_device_1h": applications_per_device_1h,
            "distinct_users_on_device_1h": distinct_users_on_device_1h,
            "payment_attempt_count_10m": payment_attempt_count_10m,
            "payment_amount_24h": payment_amount_24h,
            "chargebacks_total": chargebacks_total,
            "confirmed_fraud_label": confirmed_fraud_label,
            "virtual_camera_flag": virtual_camera_flag,
            "low_behavior_entropy": low_behavior_entropy,
            "latest_device_known": latest_device is not None,
            "declared_income_leading_digit": declared_income_leading_digit,
            "benford_declared_income_deviation": benford_declared_income_deviation,
            "gateway_review_required": gateway_review_required,
            "gateway_deny_flag": gateway_deny_flag,
            "consortium_known_bad_identifier": consortium_known_bad_identifier,
        }
        freshness = {name: FeatureFreshnessStatus.FRESH for name in values}
        definition_versions = {
            name: self.registry.definition(name).definition_version
            for name in values
            if name in self.registry.definitions
        }
        gateway_feature_names = (
            "gateway_review_required",
            "gateway_deny_flag",
            "consortium_known_bad_identifier",
        )
        for feature_name in gateway_feature_names:
            freshness[feature_name] = self._gateway_feature_freshness(
                latest_gateway_signals=latest_gateway_signals,
                as_of=as_of,
                signal_type=(
                    GatewaySignalType.CONSORTIUM
                    if feature_name == "consortium_known_bad_identifier"
                    else None
                ),
            )
        if target.entity_type != EntityType.USER:
            freshness["target_entity_type"] = FeatureFreshnessStatus.DEGRADED
        feature_values = [
            FeatureValue(
                feature_name=name,
                entity_ref=target,
                as_of=as_of,
                value=value,
                freshness_status=freshness[name],
                source_event_ids=self._source_event_ids_for_feature(user_events, name),
                source_window_start=self._source_window_start(as_of, name),
                source_window_end=as_of,
                definition_version=definition_versions.get(name, "unversioned"),
                computed_at=as_of if as_of.tzinfo is not None else as_of.replace(tzinfo=UTC),
            )
            for name, value in values.items()
        ]
        return FeatureVector(
            target_entity=target,
            as_of=as_of,
            values=values,
            freshness=freshness,
            source_event_ids=[str(event.event_id) for event in user_events[-50:]],
            feature_set_version=self.registry.feature_set_version,
            definition_versions=definition_versions,
            feature_values=feature_values,
        )

    def _latest_device(self, events: list[EventEnvelope]) -> str | None:
        for event in reversed(events):
            payload = event.payload
            if isinstance(
                payload,
                ApplicationSubmitted
                | DeviceObserved
                | LoginAttempt
                | BehavioralSignalObserved
                | PaymentAttempted
                | CameraMetadataObserved,
            ):
                return payload.device_id
        return None

    def _latest_declared_income(self, events: list[EventEnvelope]) -> float | None:
        for event in reversed(events):
            payload = event.payload
            if isinstance(payload, ApplicationSubmitted):
                return float(payload.declared_income)
        return None

    def _leading_digit(self, value: float | None) -> int:
        if value is None or value <= 0:
            return 0
        return int(str(int(value))[0])

    def _benford_deviation(self, leading_digit: int) -> float:
        if leading_digit <= 0:
            return 0.0
        expected = {
            1: 0.301,
            2: 0.176,
            3: 0.125,
            4: 0.097,
            5: 0.079,
            6: 0.067,
            7: 0.058,
            8: 0.051,
            9: 0.046,
        }
        return round(1.0 - expected.get(leading_digit, 0.0), 3)

    def _has_user(self, event: EventEnvelope, user_id: str) -> bool:
        return any(
            ref.entity_type == EntityType.USER and ref.entity_id == user_id
            for ref in event.entity_refs
        )

    def _has_device(self, event: EventEnvelope, device_id: str) -> bool:
        return any(
            ref.entity_type == EntityType.DEVICE and ref.entity_id == device_id
            for ref in event.entity_refs
        )

    def _latest_gateway_signals(
        self, events: list[EventEnvelope]
    ) -> dict[tuple[str, GatewaySignalType], GatewaySignalObserved]:
        latest: dict[tuple[str, GatewaySignalType], GatewaySignalObserved] = {}
        for event in events:
            payload = event.payload
            if isinstance(payload, GatewaySignalObserved):
                latest[(payload.provider, payload.signal_type)] = payload
        return latest

    def _active_gateway_signals(
        self, signals: Iterable[GatewaySignalObserved], *, as_of: datetime
    ) -> list[GatewaySignalObserved]:
        return [
            signal for signal in signals if signal.expires_at is None or signal.expires_at >= as_of
        ]

    def _gateway_feature_freshness(
        self,
        *,
        latest_gateway_signals: dict[tuple[str, GatewaySignalType], GatewaySignalObserved],
        as_of: datetime,
        signal_type: GatewaySignalType | None,
    ) -> FeatureFreshnessStatus:
        signals = [
            signal
            for signal in latest_gateway_signals.values()
            if signal_type is None or signal.signal_type == signal_type
        ]
        if not signals:
            return FeatureFreshnessStatus.FRESH
        if any(signal.expires_at is not None and signal.expires_at < as_of for signal in signals):
            return FeatureFreshnessStatus.STALE
        if any(
            signal.status in {GatewaySignalStatus.TIMEOUT, GatewaySignalStatus.UNAVAILABLE}
            for signal in signals
        ):
            return FeatureFreshnessStatus.DEGRADED
        if any(signal.status == GatewaySignalStatus.STALE for signal in signals):
            return FeatureFreshnessStatus.STALE
        if any(
            signal.status
            in {
                GatewaySignalStatus.MALFORMED,
                GatewaySignalStatus.RATE_LIMITED,
                GatewaySignalStatus.PERMISSION_DENIED,
            }
            for signal in signals
        ):
            return FeatureFreshnessStatus.DEGRADED
        return FeatureFreshnessStatus.FRESH

    def _source_event_ids_for_feature(
        self, events: list[EventEnvelope], feature_name: str
    ) -> list[str]:
        if feature_name not in self.registry.definitions:
            return []
        definition = self.registry.definition(feature_name)
        event_ids = [
            str(event.event_id)
            for event in events
            if event.event_type in definition.source_event_types
        ]
        return event_ids[-20:]

    def _source_window_start(self, as_of, feature_name: str):  # type: ignore[no-untyped-def]
        if feature_name not in self.registry.definitions:
            return None
        window_seconds = self.registry.definition(feature_name).source_window_seconds
        if window_seconds is None:
            return None
        return as_of - timedelta(seconds=window_seconds)
