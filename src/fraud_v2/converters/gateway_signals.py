from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fraud_v2.domain.entities import EntityRef
from fraud_v2.domain.enums import EntityType, EventType, GatewaySignalStatus, GatewaySignalType
from fraud_v2.domain.events import EventEnvelope, GatewaySignalObserved


class GatewaySignalConverter:
    def to_event(
        self,
        *,
        provider: str,
        signal_type: GatewaySignalType,
        status: GatewaySignalStatus,
        safe_summary: str,
        entity_refs: list[EntityRef],
        signal_values: dict[str, str | int | float | bool | None],
        blocked_reason: str | None = None,
        confidence: float | None = None,
        observed_at: datetime | None = None,
        expires_in_seconds: int | None = 3600,
        raw_reference: str | None = None,
        permitted_use: str = "LOCAL_SYNTHETIC_ONLY",
    ) -> EventEnvelope:
        observed = observed_at or datetime.now(UTC)
        payload = GatewaySignalObserved(
            provider=provider,
            signal_type=signal_type,
            status=status,
            confidence=confidence,
            observed_at=observed,
            expires_at=(
                None
                if expires_in_seconds is None
                else observed + timedelta(seconds=expires_in_seconds)
            ),
            raw_reference=raw_reference,
            safe_summary=safe_summary,
            blocked_reason=blocked_reason,
            permitted_use=permitted_use,
            signal_values=signal_values,
        )
        suffix = entity_refs[0].entity_id if entity_refs else str(uuid4())
        return EventEnvelope(
            event_type=EventType.GATEWAY_SIGNAL_OBSERVED,
            occurred_at=observed,
            idempotency_key=f"gateway:{provider}:{signal_type.value}:{suffix}:{observed.isoformat()}",
            entity_refs=entity_refs,
            payload=payload,
        )


def default_gateway_entity_refs(
    *,
    user_id: str | None = None,
    device_id: str | None = None,
    business_id: str | None = None,
) -> list[EntityRef]:
    refs: list[EntityRef] = []
    if user_id:
        refs.append(EntityRef(entity_type=EntityType.USER, entity_id=user_id))
    if device_id:
        refs.append(EntityRef(entity_type=EntityType.DEVICE, entity_id=device_id))
    if business_id:
        refs.append(EntityRef(entity_type=EntityType.BUSINESS, entity_id=business_id))
    return refs
