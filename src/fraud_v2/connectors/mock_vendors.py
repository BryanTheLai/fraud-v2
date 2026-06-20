from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from fraud_v2.domain.enums import GatewaySignalStatus, GatewaySignalType
from fraud_v2.domain.events import GatewaySignalObserved


class ConnectorResult(BaseModel):
    connector_name: str
    status: str
    safe_reason: str
    signals: dict[str, str | int | float | bool] = Field(default_factory=dict)


class MockKycConnector:
    connector_name = "mock_kyc"

    def screen(self, user_id: str, document_hash: str | None = None) -> GatewaySignalObserved:
        synthetic_hit = user_id.endswith("999") or document_hash == "synthetic_doc_reuse"
        status = GatewaySignalStatus.REVIEW if synthetic_hit else GatewaySignalStatus.OK
        return GatewaySignalObserved(
            provider=self.connector_name,
            signal_type=GatewaySignalType.KYC,
            status=status,
            confidence=0.82 if synthetic_hit else 0.96,
            observed_at=datetime.now(UTC),
            safe_summary="Mock KYC completed with synthetic local signals.",
            blocked_reason=None,
            signal_values={
                "synthetic_identity_hint": synthetic_hit,
                "document_hash_seen_before": document_hash == "synthetic_doc_reuse",
            },
        )


class MockDeviceIntelConnector:
    connector_name = "mock_device_intel"

    def inspect(self, device_id: str, user_agent_family: str) -> GatewaySignalObserved:
        emulator_hint = "emulator" in user_agent_family.lower() or device_id.endswith("emulator")
        status = GatewaySignalStatus.REVIEW if emulator_hint else GatewaySignalStatus.OK
        return GatewaySignalObserved(
            provider=self.connector_name,
            signal_type=GatewaySignalType.DEVICE_INTEL,
            status=status,
            confidence=0.75 if emulator_hint else 0.91,
            observed_at=datetime.now(UTC),
            safe_summary="Mock device intelligence completed with synthetic local signals.",
            blocked_reason=None,
            signal_values={
                "emulator_hint": emulator_hint,
                "new_device_hint": device_id.endswith("new"),
            },
        )


class MockConsortiumConnector:
    connector_name = "mock_consortium"

    def lookup(self, identifier_hash: str) -> GatewaySignalObserved:
        high_risk = identifier_hash.startswith("bad_") or identifier_hash.endswith("_fraud")
        status = GatewaySignalStatus.DENY if high_risk else GatewaySignalStatus.OK
        return GatewaySignalObserved(
            provider=self.connector_name,
            signal_type=GatewaySignalType.CONSORTIUM,
            status=status,
            confidence=0.93 if high_risk else 0.88,
            observed_at=datetime.now(UTC),
            safe_summary="Mock consortium lookup completed with synthetic local signals.",
            blocked_reason=None if not high_risk else "known_bad_identifier",
            signal_values={"known_bad_identifier": high_risk},
        )
