import hashlib
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from fraud_v2.storage.sqlite_store import SQLiteStore
from fraud_v2.synthetic.generator import SyntheticFraudGenerator
from fraud_v2.workers.outbox import DryRunEventPublisher, OutboxWorker


class FailingPublisher:
    def publish(self, topic, event) -> None:  # type: ignore[no-untyped-def]
        raise RuntimeError(f"publish failed for {topic}:{event.idempotency_key}")


def test_sqlite_store_enqueues_one_outbox_message_per_new_event(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    event = SyntheticFraudGenerator().generate(users=10).events[0]

    store.add_event(event)
    store.add_event(event)

    assert store.outbox_counts() == {"PENDING": 1}


def test_sqlite_store_treats_received_at_only_drift_as_idempotent(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    event = SyntheticFraudGenerator().generate(users=10).events[0]
    duplicate = event.model_copy(
        update={
            "event_id": uuid4(),
            "received_at": datetime(2026, 5, 12, tzinfo=UTC),
        }
    )

    stored = store.add_event(event)
    replayed = store.add_event(duplicate)

    assert replayed == stored
    assert len(store.list_events()) == 1
    assert store.outbox_counts() == {"PENDING": 1}


def test_sqlite_store_accepts_legacy_full_payload_hash_for_same_event(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db_path = tmp_path / "fraud.sqlite"
    store = SQLiteStore(db_path)
    event = SyntheticFraudGenerator().generate(users=10).events[0]
    legacy_copy = event.model_copy(
        update={
            "received_at": datetime(2026, 5, 12, tzinfo=UTC),
        }
    )
    legacy_hash = hashlib.sha256(legacy_copy.model_dump_json().encode("utf-8")).hexdigest()

    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            insert into events(
              event_id, event_type, occurred_at, idempotency_key, payload_hash, event_json
            )
            values (?, ?, ?, ?, ?, ?)
            """,
            (
                str(legacy_copy.event_id),
                legacy_copy.event_type.value,
                legacy_copy.occurred_at.isoformat(),
                legacy_copy.idempotency_key,
                legacy_hash,
                legacy_copy.model_dump_json(),
            ),
        )

    replayed = store.add_event(event)

    assert replayed.idempotency_key == event.idempotency_key
    assert len(store.list_events()) == 1
    with sqlite3.connect(db_path) as conn:
        payload_hash = conn.execute(
            "select payload_hash from events where idempotency_key = ?",
            (event.idempotency_key,),
        ).fetchone()[0]
    expected_hash = hashlib.sha256(event.idempotency_payload_json().encode("utf-8")).hexdigest()
    assert payload_hash == expected_hash


def test_outbox_worker_publishes_pending_messages(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    event = SyntheticFraudGenerator().generate(users=10).events[0]
    store.add_event(event)
    publisher = DryRunEventPublisher()

    report = OutboxWorker(store, publisher).run_once()

    assert report.scanned == 1
    assert report.published == 1
    assert store.outbox_counts() == {"PUBLISHED": 1}
    assert publisher.published == [("fraud.events", event.idempotency_key)]


def test_outbox_worker_dead_letters_after_max_attempts(tmp_path) -> None:  # type: ignore[no-untyped-def]
    store = SQLiteStore(tmp_path / "fraud.sqlite")
    event = SyntheticFraudGenerator().generate(users=10).events[0]
    store.add_event(event)
    worker = OutboxWorker(store, FailingPublisher(), max_attempts=2)

    first = worker.run_once()
    second = worker.run_once()

    assert first.failed == 1
    assert second.dead_lettered == 1
    assert store.outbox_counts() == {"DEAD_LETTER": 1}


def test_outbox_worker_does_not_hide_non_runtime_errors(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class BrokenPublisher:
        def publish(self, topic, event) -> None:  # type: ignore[no-untyped-def]
            raise ValueError("programming error")

    store = SQLiteStore(tmp_path / "fraud.sqlite")
    event = SyntheticFraudGenerator().generate(users=10).events[0]
    store.add_event(event)

    with pytest.raises(ValueError, match="programming error"):
        OutboxWorker(store, BrokenPublisher()).run_once()
