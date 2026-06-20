from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from fraud_v2.domain.entities import EntityRef
from fraud_v2.domain.enums import EntityType, EventType, FeatureFreshnessStatus


class FeatureDefinition(BaseModel):
    feature_name: str
    feature_family: str
    entity_type: EntityType
    data_type: Literal["bool", "int", "float", "str"]
    definition_version: str
    source_event_types: list[EventType]
    source_window_seconds: int | None = None
    freshness_slo_seconds: int = Field(ge=0)
    missing_value_policy: Literal["ERROR", "NULL", "ZERO", "FALSE", "POLICY_DEFAULT"] = (
        "POLICY_DEFAULT"
    )
    parity_tolerance: float | None = None
    owner: str = "fraud-v2"
    description: str = ""


class FeatureValue(BaseModel):
    feature_name: str
    entity_ref: EntityRef
    as_of: datetime
    value: float | int | str | bool | None
    freshness_status: FeatureFreshnessStatus
    source_event_ids: list[str] = Field(default_factory=list)
    source_window_start: datetime | None = None
    source_window_end: datetime | None = None
    definition_version: str
    computed_at: datetime


@dataclass(frozen=True)
class FeatureRegistry:
    definitions: dict[str, FeatureDefinition]
    feature_set_version: str

    def definition(self, feature_name: str) -> FeatureDefinition:
        return self.definitions[feature_name]


def default_feature_registry() -> FeatureRegistry:
    definitions = [
        FeatureDefinition(
            feature_name="failed_login_count_3m",
            feature_family="velocity",
            entity_type=EntityType.USER,
            data_type="int",
            definition_version="failed-login-count-3m-v1",
            source_event_types=[EventType.LOGIN_ATTEMPT],
            source_window_seconds=180,
            freshness_slo_seconds=180,
            description="Count of failed logins in the trailing 3 minute window.",
        ),
        FeatureDefinition(
            feature_name="applications_per_device_1h",
            feature_family="velocity",
            entity_type=EntityType.USER,
            data_type="int",
            definition_version="applications-per-device-1h-v1",
            source_event_types=[EventType.APPLICATION_SUBMITTED],
            source_window_seconds=3600,
            freshness_slo_seconds=3600,
            description=(
                "Application count on the user's latest observed device in the trailing hour."
            ),
        ),
        FeatureDefinition(
            feature_name="distinct_users_on_device_1h",
            feature_family="device",
            entity_type=EntityType.USER,
            data_type="int",
            definition_version="distinct-users-on-device-1h-v1",
            source_event_types=[
                EventType.APPLICATION_SUBMITTED,
                EventType.DEVICE_OBSERVED,
                EventType.PAYMENT_ATTEMPTED,
            ],
            source_window_seconds=3600,
            freshness_slo_seconds=3600,
            description="Distinct users linked to the latest device in the trailing hour.",
        ),
        FeatureDefinition(
            feature_name="payment_attempt_count_10m",
            feature_family="payment",
            entity_type=EntityType.USER,
            data_type="int",
            definition_version="payment-attempt-count-10m-v1",
            source_event_types=[EventType.PAYMENT_ATTEMPTED],
            source_window_seconds=600,
            freshness_slo_seconds=600,
            description="Payment attempt count in the trailing 10 minutes.",
        ),
        FeatureDefinition(
            feature_name="payment_amount_24h",
            feature_family="payment",
            entity_type=EntityType.USER,
            data_type="float",
            definition_version="payment-amount-24h-v1",
            source_event_types=[EventType.PAYMENT_ATTEMPTED],
            source_window_seconds=86400,
            freshness_slo_seconds=86400,
            parity_tolerance=0.001,
            description="Total attempted payment amount in the trailing 24 hours.",
        ),
        FeatureDefinition(
            feature_name="chargebacks_total",
            feature_family="payment",
            entity_type=EntityType.USER,
            data_type="int",
            definition_version="chargebacks-total-v1",
            source_event_types=[EventType.CHARGEBACK_RECEIVED],
            freshness_slo_seconds=86400,
            description="Total chargebacks received for the user.",
        ),
        FeatureDefinition(
            feature_name="confirmed_fraud_label",
            feature_family="review",
            entity_type=EntityType.USER,
            data_type="bool",
            definition_version="confirmed-fraud-label-v1",
            source_event_types=[EventType.LABEL_CREATED],
            freshness_slo_seconds=86400,
            missing_value_policy="FALSE",
            description="Whether the user has a confirmed fraud label available as of score time.",
        ),
        FeatureDefinition(
            feature_name="virtual_camera_flag",
            feature_family="camera",
            entity_type=EntityType.USER,
            data_type="bool",
            definition_version="virtual-camera-flag-v1",
            source_event_types=[EventType.CAMERA_METADATA_OBSERVED],
            freshness_slo_seconds=3600,
            missing_value_policy="FALSE",
            description="Camera metadata indicates a virtual camera or missing camera model.",
        ),
        FeatureDefinition(
            feature_name="low_behavior_entropy",
            feature_family="behavioral",
            entity_type=EntityType.USER,
            data_type="bool",
            definition_version="low-behavior-entropy-v1",
            source_event_types=[EventType.BEHAVIORAL_SIGNAL_OBSERVED],
            freshness_slo_seconds=1800,
            missing_value_policy="FALSE",
            description="Behavioral telemetry suggests very low human-like variation.",
        ),
        FeatureDefinition(
            feature_name="latest_device_known",
            feature_family="device",
            entity_type=EntityType.USER,
            data_type="bool",
            definition_version="latest-device-known-v1",
            source_event_types=[
                EventType.APPLICATION_SUBMITTED,
                EventType.DEVICE_OBSERVED,
                EventType.LOGIN_ATTEMPT,
                EventType.PAYMENT_ATTEMPTED,
            ],
            freshness_slo_seconds=3600,
            missing_value_policy="FALSE",
            description="Whether the user has an observable device at score time.",
        ),
        FeatureDefinition(
            feature_name="declared_income_leading_digit",
            feature_family="payment",
            entity_type=EntityType.USER,
            data_type="int",
            definition_version="declared-income-leading-digit-v1",
            source_event_types=[EventType.APPLICATION_SUBMITTED],
            freshness_slo_seconds=86400,
            description="Leading digit of declared income for Benford-style heuristics.",
        ),
        FeatureDefinition(
            feature_name="benford_declared_income_deviation",
            feature_family="payment",
            entity_type=EntityType.USER,
            data_type="float",
            definition_version="benford-declared-income-deviation-v1",
            source_event_types=[EventType.APPLICATION_SUBMITTED],
            freshness_slo_seconds=86400,
            parity_tolerance=0.001,
            description=(
                "Deviation from simple Benford expectation on declared income leading digit."
            ),
        ),
        FeatureDefinition(
            feature_name="gateway_review_required",
            feature_family="gateway",
            entity_type=EntityType.USER,
            data_type="bool",
            definition_version="gateway-review-required-v1",
            source_event_types=[EventType.GATEWAY_SIGNAL_OBSERVED],
            freshness_slo_seconds=3600,
            missing_value_policy="FALSE",
            description="Any latest gateway signal requires review.",
        ),
        FeatureDefinition(
            feature_name="gateway_deny_flag",
            feature_family="gateway",
            entity_type=EntityType.USER,
            data_type="bool",
            definition_version="gateway-deny-flag-v1",
            source_event_types=[EventType.GATEWAY_SIGNAL_OBSERVED],
            freshness_slo_seconds=3600,
            missing_value_policy="FALSE",
            description="Any latest gateway signal explicitly denies or blocks the entity.",
        ),
        FeatureDefinition(
            feature_name="consortium_known_bad_identifier",
            feature_family="gateway",
            entity_type=EntityType.USER,
            data_type="bool",
            definition_version="consortium-known-bad-identifier-v1",
            source_event_types=[EventType.GATEWAY_SIGNAL_OBSERVED],
            freshness_slo_seconds=3600,
            missing_value_policy="FALSE",
            description="Consortium-style gateway feed reports a known bad identifier.",
        ),
    ]
    return FeatureRegistry(
        definitions={definition.feature_name: definition for definition in definitions},
        feature_set_version="feature-set-v2",
    )
