from datetime import UTC, datetime

import pytest

from fraud_v2.connectors.mock_vendors import (
    MockConsortiumConnector,
    MockDeviceIntelConnector,
    MockKycConnector,
)
from fraud_v2.connectors.signal_lab import LocalCameraMetadataAnalyzer, LocalPublicKybConnector
from fraud_v2.converters.gateway_signals import GatewaySignalConverter, default_gateway_entity_refs
from fraud_v2.converters.raw_events import RawConversionError, RawEventConverter
from fraud_v2.domain.enums import EventType, GatewaySignalStatus, GatewaySignalType, PaymentRail


def test_application_converter_builds_canonical_event() -> None:
    event = RawEventConverter().application_submitted(
        {
            "application_id": "app_123",
            "user_id": "user_123",
            "device_id": "dev_123",
            "requested_amount": "500.00",
            "declared_income": "90000",
            "occurred_at": "2026-05-01T12:00:00+00:00",
        }
    )

    assert event.event_type == EventType.APPLICATION_SUBMITTED
    assert event.idempotency_key == "application:app_123"
    assert len(event.entity_refs) == 3
    assert event.occurred_at.tzinfo == UTC


def test_application_converter_normalizes_naive_datetimes_to_utc() -> None:
    event = RawEventConverter().application_submitted(
        {
            "application_id": "app_123",
            "user_id": "user_123",
            "device_id": "dev_123",
            "requested_amount": "500.00",
            "declared_income": "90000",
            "occurred_at": datetime(2026, 5, 1, 12, 0),
        }
    )

    assert event.occurred_at == datetime(2026, 5, 1, 12, 0, tzinfo=UTC)


def test_application_converter_normalizes_offset_strings_to_utc() -> None:
    event = RawEventConverter().application_submitted(
        {
            "application_id": "app_123",
            "user_id": "user_123",
            "device_id": "dev_123",
            "requested_amount": "500.00",
            "declared_income": "90000",
            "occurred_at": "2026-05-01T20:00:00+08:00",
        }
    )

    assert event.occurred_at == datetime(2026, 5, 1, 12, 0, tzinfo=UTC)


def test_payment_converter_rejects_bad_rail() -> None:
    with pytest.raises(RawConversionError, match="invalid payment payload"):
        RawEventConverter().payment_attempted(
            {
                "transaction_id": "txn_123",
                "user_id": "user_123",
                "device_id": "dev_123",
                "rail": "WIRE",
                "amount": "100.00",
                "payee_hash": "payee_123",
                "idempotency_key": "pay:txn_123",
            }
        )


def test_payment_converter_builds_canonical_event() -> None:
    event = RawEventConverter().payment_attempted(
        {
            "transaction_id": "txn_123",
            "user_id": "user_123",
            "device_id": "dev_123",
            "rail": PaymentRail.RTP.value,
            "amount": "100.00",
            "payee_hash": "payee_123",
            "idempotency_key": "pay:txn_123",
        }
    )

    assert event.event_type == EventType.PAYMENT_ATTEMPTED
    assert event.idempotency_key == "pay:txn_123"


def test_mock_connectors_emit_safe_synthetic_signals() -> None:
    kyc = MockKycConnector().screen("user_999", "synthetic_doc_reuse")
    device = MockDeviceIntelConnector().inspect("dev_emulator", "Android Emulator")
    consortium = MockConsortiumConnector().lookup("bad_payee")

    assert kyc.signal_values["synthetic_identity_hint"] is True
    assert device.signal_values["emulator_hint"] is True
    assert consortium.signal_values["known_bad_identifier"] is True
    assert kyc.signal_type == GatewaySignalType.KYC
    assert consortium.status == GatewaySignalStatus.DENY
    assert "Mock" in kyc.safe_summary


def test_gateway_signal_converter_builds_canonical_event() -> None:
    event = GatewaySignalConverter().to_event(
        provider="mock_kyc",
        signal_type=GatewaySignalType.KYC,
        status=GatewaySignalStatus.REVIEW,
        safe_summary="Document reuse pattern detected.",
        entity_refs=default_gateway_entity_refs(user_id="user_123", device_id="dev_123"),
        signal_values={"document_reuse": True},
        confidence=0.74,
    )

    assert event.event_type == EventType.GATEWAY_SIGNAL_OBSERVED
    assert event.payload.signal_type == GatewaySignalType.KYC
    assert event.payload.status == GatewaySignalStatus.REVIEW
    assert event.entity_refs[0].entity_id == "user_123"


def test_signal_lab_connectors_are_local_and_review_oriented() -> None:
    camera = LocalCameraMetadataAnalyzer().inspect(
        camera_make="Canon",
        camera_model=None,
        software_tag="OBS Virtual Camera",
    )
    kyb = LocalPublicKybConnector().lookup(
        business_name="Bryan Lab Holdings",
        jurisdiction="US",
        registry_status="active",
        lei_status="missing",
        sanctions_hit=False,
        company_age_days=14,
    )

    assert camera.status == "REVIEW"
    assert camera.signals["virtual_camera_software"] is True
    assert kyb.status == "REVIEW"
    assert kyb.signals["public_data_only"] is True
    assert "not a real KYC/KYB vendor" in kyb.safe_reason
