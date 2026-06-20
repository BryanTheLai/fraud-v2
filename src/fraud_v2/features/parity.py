from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from fraud_v2.domain.entities import EntityRef
from fraud_v2.features.registry import FeatureRegistry


class FeatureParityRow(BaseModel):
    feature_name: str
    entity_ref: str
    as_of: datetime
    online_value: Any
    offline_value: Any
    parity_status: Literal[
        "MATCH", "ROUNDING_DIFF", "MISMATCH", "MISSING_ONLINE", "MISSING_OFFLINE"
    ]
    tolerance: float | None = None
    definition_version: str


class FeatureParityReport(BaseModel):
    report_version: str = "feature-parity-v1"
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    rows: list[FeatureParityRow]
    summary: dict[str, int]


def compare_feature_views(
    *,
    entity_ref: EntityRef,
    as_of: datetime,
    online_values: dict[str, Any],
    offline_values: dict[str, Any],
    registry: FeatureRegistry,
) -> FeatureParityReport:
    rows: list[FeatureParityRow] = []
    names = sorted(set(online_values) | set(offline_values))
    for name in names:
        definition = registry.definition(name)
        online_value = online_values.get(name)
        offline_value = offline_values.get(name)
        status = _parity_status(
            online_value=online_value,
            offline_value=offline_value,
            tolerance=definition.parity_tolerance,
        )
        rows.append(
            FeatureParityRow(
                feature_name=name,
                entity_ref=entity_ref.graph_key,
                as_of=as_of,
                online_value=online_value,
                offline_value=offline_value,
                parity_status=status,
                tolerance=definition.parity_tolerance,
                definition_version=definition.definition_version,
            )
        )
    summary = {
        key: sum(1 for row in rows if row.parity_status == key)
        for key in ("MATCH", "ROUNDING_DIFF", "MISMATCH", "MISSING_ONLINE", "MISSING_OFFLINE")
    }
    return FeatureParityReport(rows=rows, summary=summary)


def _parity_status(*, online_value: Any, offline_value: Any, tolerance: float | None) -> str:
    if online_value is None and offline_value is None:
        return "MATCH"
    if online_value is None:
        return "MISSING_ONLINE"
    if offline_value is None:
        return "MISSING_OFFLINE"
    if type(online_value) is bool or type(offline_value) is bool:
        return "MATCH" if online_value is offline_value else "MISMATCH"
    if isinstance(online_value, int | float) and isinstance(offline_value, int | float):
        if tolerance is None:
            return "MATCH" if float(online_value) == float(offline_value) else "MISMATCH"
        difference = abs(float(online_value) - float(offline_value))
        if difference == 0:
            return "MATCH"
        if difference <= tolerance:
            return "ROUNDING_DIFF"
        return "MISMATCH"
    return "MATCH" if online_value == offline_value else "MISMATCH"
