from datetime import UTC, datetime

from fraud_v2.domain.entities import EntityRef
from fraud_v2.domain.enums import EntityType
from fraud_v2.features.parity import compare_feature_views
from fraud_v2.features.registry import default_feature_registry


def test_feature_parity_reports_rounding_diff_and_mismatch() -> None:
    entity = EntityRef(entity_type=EntityType.USER, entity_id="user_123")
    report = compare_feature_views(
        entity_ref=entity,
        as_of=datetime(2026, 5, 8, tzinfo=UTC),
        online_values={
            "payment_amount_24h": 1000.0,
            "failed_login_count_3m": 5,
            "gateway_review_required": True,
        },
        offline_values={
            "payment_amount_24h": 1000.0005,
            "failed_login_count_3m": 4,
            "gateway_review_required": True,
        },
        registry=default_feature_registry(),
    )

    statuses = {row.feature_name: row.parity_status for row in report.rows}
    assert statuses["payment_amount_24h"] == "ROUNDING_DIFF"
    assert statuses["failed_login_count_3m"] == "MISMATCH"
    assert statuses["gateway_review_required"] == "MATCH"
    assert report.summary["ROUNDING_DIFF"] == 1
    assert report.summary["MISMATCH"] == 1


def test_feature_parity_reports_missing_online_and_offline() -> None:
    entity = EntityRef(entity_type=EntityType.USER, entity_id="user_456")
    report = compare_feature_views(
        entity_ref=entity,
        as_of=datetime(2026, 5, 8, tzinfo=UTC),
        online_values={"failed_login_count_3m": 2},
        offline_values={"payment_amount_24h": 120.0},
        registry=default_feature_registry(),
    )

    statuses = {row.feature_name: row.parity_status for row in report.rows}
    assert statuses["failed_login_count_3m"] == "MISSING_OFFLINE"
    assert statuses["payment_amount_24h"] == "MISSING_ONLINE"
