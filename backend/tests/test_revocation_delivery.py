from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.central import CentralBase
from app.models.runtime_models import models_for_profile
from app.services import revocation


@pytest.fixture
def delivery_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CentralBase.metadata.create_all(engine)
    db = Session(engine)
    db.info["aeroguard_runtime_profile"] = "central"
    db.info["aeroguard_models"] = models_for_profile("central")
    yield db
    db.close()
    engine.dispose()


def _event(db, device_id, customer_id):
    models = db.info["aeroguard_models"]
    row = models.CentralRevocationEvent(
        event_id=uuid4(),
        customer_profile_id=customer_id,
        device_id=device_id,
        license_id=uuid4(),
        entitlement_version=1,
        event_type="LICENSE_SUSPENDED",
        reason_code="license_suspended",
        signed_event="header.payload.signature",
    )
    db.add(row)
    db.commit()
    return row


def test_delivery_is_device_scoped_and_recovers_after_expired_claim(delivery_db):
    customer_a, customer_b = uuid4(), uuid4()
    device_a, device_b = uuid4(), uuid4()
    connection_a, connection_b = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    revocation.acquire_connection(
        delivery_db,
        customer_profile_id=customer_a,
        device_id=device_a,
        connection_id=connection_a,
        now=now,
    )
    revocation.acquire_connection(
        delivery_db,
        customer_profile_id=customer_b,
        device_id=device_b,
        connection_id=connection_b,
        now=now,
    )
    event = _event(delivery_db, device_a, customer_a)

    assert [item.event_id for item in revocation.pending_events(delivery_db, device_b, now=now)] == []
    assert revocation.begin_delivery(
        delivery_db,
        event_id=event.event_id,
        device_id=device_a,
        connection_id=connection_a,
        now=now,
    )
    assert not revocation.begin_delivery(
        delivery_db,
        event_id=event.event_id,
        device_id=device_a,
        connection_id=connection_b,
        now=now,
    )
    recovered = revocation.pending_events(
        delivery_db,
        device_a,
        now=now + timedelta(seconds=revocation.DELIVERY_LEASE_SECONDS + 1),
    )
    assert [item.event_id for item in recovered] == [event.event_id]


def test_retry_backoff_and_poison_state_are_durable(delivery_db):
    customer_id, device_id, connection_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    revocation.acquire_connection(
        delivery_db,
        customer_profile_id=customer_id,
        device_id=device_id,
        connection_id=connection_id,
        now=now,
    )
    event = _event(delivery_db, device_id, customer_id)
    assert revocation.begin_delivery(
        delivery_db,
        event_id=event.event_id,
        device_id=device_id,
        connection_id=connection_id,
        now=now,
    )
    assert revocation.record_failure(
        delivery_db,
        event_id=event.event_id,
        device_id=device_id,
        connection_id=connection_id,
        error_code="ACK_TIMEOUT",
        retryable=True,
        now=now,
    )
    delivery_db.refresh(event)
    assert event.delivery_status == revocation.PENDING
    assert event.next_attempt_at.replace(tzinfo=timezone.utc) > now

    event.attempts = revocation.MAX_ATTEMPTS
    event.delivery_status = revocation.IN_FLIGHT
    event.connection_id = connection_id
    event.delivery_expires_at = now
    delivery_db.commit()
    assert revocation.record_failure(
        delivery_db,
        event_id=event.event_id,
        device_id=device_id,
        connection_id=connection_id,
        error_code="INVALID_SIGNATURE",
        retryable=False,
        now=now,
    )
    delivery_db.refresh(event)
    assert event.delivery_status == revocation.POISONED
    assert event.poisoned_at.replace(tzinfo=timezone.utc) == now
    assert revocation.pending_events(delivery_db, device_id, now=now + timedelta(days=1)) == []


def test_replaced_connection_cannot_ack_old_delivery(delivery_db):
    customer_id, device_id = uuid4(), uuid4()
    old_connection, new_connection = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    revocation.acquire_connection(
        delivery_db,
        customer_profile_id=customer_id,
        device_id=device_id,
        connection_id=old_connection,
        now=now,
    )
    event = _event(delivery_db, device_id, customer_id)
    assert revocation.begin_delivery(
        delivery_db,
        event_id=event.event_id,
        device_id=device_id,
        connection_id=old_connection,
        now=now,
    )
    revocation.acquire_connection(
        delivery_db,
        customer_profile_id=customer_id,
        device_id=device_id,
        connection_id=new_connection,
        now=now + timedelta(seconds=revocation.CONNECTION_LEASE_SECONDS + 1),
    )
    assert not revocation.acknowledge(
        delivery_db,
        event_id=event.event_id,
        device_id=device_id,
        connection_id=new_connection,
    )
