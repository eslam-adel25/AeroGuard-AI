from __future__ import annotations

import hashlib
import random
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from ..models.runtime_models import models_for_session
from . import license_signing
from .license_verifier import (
    LICENSE_ISSUER,
    LicenseVerificationError,
    verify_signed_claims,
)

REVOCATION_AUDIENCE = "urn:aeroguard:license-revocation"
EVENT_SCHEMA_VERSION = 1
EVENT_TYPES = {"LICENSE_REVOKED", "LICENSE_SUSPENDED", "DEVICE_REVOKED"}
REASON_CODES = {"license_revoked", "license_suspended", "device_revoked"}
PENDING = "PENDING"
IN_FLIGHT = "IN_FLIGHT"
ACKNOWLEDGED = "ACKNOWLEDGED"
POISONED = "POISONED"
CONNECTION_LEASE_SECONDS = 30
DELIVERY_LEASE_SECONDS = 20
MAX_ATTEMPTS = 8
MAX_RETRY_DELAY_SECONDS = 15 * 60


class RevocationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _central_models(db: Session):
    if db.info.get("aeroguard_runtime_profile") != "central":
        raise RevocationError("CENTRAL_RUNTIME_REQUIRED", "Central runtime required", 404)
    return models_for_session(db)


def _is_after(value: datetime, reference: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value > reference


def issue_ticket(db: Session, *, customer_profile_id, device_id) -> str:
    models = _central_models(db)
    device = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.device_id == device_id,
            models.CentralDevice.customer_profile_id == customer_profile_id,
            models.CentralDevice.status == "active",
        )
        .with_for_update()
        .first()
    )
    if device is None:
        raise RevocationError("DEVICE_REVOKED", "Device is not active", 403)
    raw = secrets.token_urlsafe(32)
    db.add(
        models.CentralRevocationTicket(
            ticket_id=uuid.uuid4(),
            ticket_hash=hashlib.sha256(raw.encode("ascii")).hexdigest(),
            customer_profile_id=customer_profile_id,
            device_id=device_id,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=60),
        )
    )
    db.commit()
    return raw


def consume_ticket(db: Session, raw_ticket: str):
    models = _central_models(db)
    if not isinstance(raw_ticket, str) or not raw_ticket:
        raise RevocationError("INVALID_TICKET", "Revocation ticket is invalid", 401)
    row = (
        db.query(models.CentralRevocationTicket)
        .filter(
            models.CentralRevocationTicket.ticket_hash
            == hashlib.sha256(raw_ticket.encode("ascii", "ignore")).hexdigest()
        )
        .with_for_update()
        .first()
    )
    now = datetime.now(timezone.utc)
    if row is None or row.consumed_at is not None or row.expires_at <= now:
        raise RevocationError("INVALID_TICKET", "Revocation ticket is invalid", 401)
    device = (
        db.query(models.CentralDevice)
        .filter(models.CentralDevice.device_id == row.device_id)
        .first()
    )
    if device is None or device.status != "active":
        raise RevocationError("DEVICE_REVOKED", "Device is not active", 403)
    row.consumed_at = now
    db.commit()
    return row.customer_profile_id, row.device_id


def create_event(
    db: Session,
    *,
    customer_profile_id,
    device_id,
    event_type: str,
    reason_code: str,
    actor_id=None,
) -> str:
    models = _central_models(db)
    if event_type not in EVENT_TYPES or reason_code not in REASON_CODES:
        raise RevocationError("INVALID_EVENT", "Unsupported revocation event", 422)
    license_record = (
        db.query(models.CentralLicense)
        .filter(models.CentralLicense.customer_profile_id == customer_profile_id)
        .order_by(models.CentralLicense.updated_at.desc(), models.CentralLicense.created_at.desc())
        .first()
    )
    if license_record is None:
        raise RevocationError("LICENSE_NOT_FOUND", "License is unavailable", 404)
    now = datetime.now(timezone.utc)
    payload = {
        "schema_version": EVENT_SCHEMA_VERSION,
        "iss": LICENSE_ISSUER,
        "aud": REVOCATION_AUDIENCE,
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "reason_code": reason_code,
        "license_id": str(license_record.license_id),
        "customer_profile_id": str(customer_profile_id),
        "device_id": str(device_id),
        "entitlement_version": int(license_record.entitlement_version),
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(days=30)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    if db.query(models.CentralSigningKey).filter(
        models.CentralSigningKey.issuer == LICENSE_ISSUER,
        models.CentralSigningKey.status == "active",
    ).count() != 1:
        return ""
    key_record, private_key = license_signing._load_active_key(db, None)
    signed = license_signing._encode_signed_jws(payload, key_record.kid, private_key)
    db.add(
        models.CentralRevocationEvent(
            event_id=uuid.UUID(payload["event_id"]),
            customer_profile_id=customer_profile_id,
            device_id=device_id,
            license_id=license_record.license_id,
            entitlement_version=license_record.entitlement_version,
            event_type=event_type,
            reason_code=reason_code,
            signed_event=signed,
        )
    )
    return signed


def acquire_connection(
    db: Session,
    *,
    customer_profile_id,
    device_id,
    connection_id,
    now: datetime | None = None,
):
    models = _central_models(db)
    now = now or datetime.now(timezone.utc)
    row = (
        db.query(models.CentralRevocationConnection)
        .filter(models.CentralRevocationConnection.device_id == device_id)
        .with_for_update()
        .first()
    )
    if row is not None and _is_after(row.lease_expires_at, now):
        raise RevocationError("DEVICE_ALREADY_CONNECTED", "Device already has an active revocation connection", 409)
    if row is None:
        row = models.CentralRevocationConnection(
            device_id=device_id,
            customer_profile_id=customer_profile_id,
            connection_id=connection_id,
            acquired_at=now,
            last_heartbeat_at=now,
            lease_expires_at=now + timedelta(seconds=CONNECTION_LEASE_SECONDS),
        )
        db.add(row)
    else:
        row.customer_profile_id = customer_profile_id
        row.connection_id = connection_id
        row.acquired_at = now
        row.last_heartbeat_at = now
        row.lease_expires_at = now + timedelta(seconds=CONNECTION_LEASE_SECONDS)
    db.commit()
    return row


def renew_connection(db: Session, *, device_id, connection_id, now: datetime | None = None) -> bool:
    models = _central_models(db)
    now = now or datetime.now(timezone.utc)
    row = (
        db.query(models.CentralRevocationConnection)
        .filter(
            models.CentralRevocationConnection.device_id == device_id,
            models.CentralRevocationConnection.connection_id == connection_id,
        )
        .with_for_update()
        .first()
    )
    if row is None or not _is_after(row.lease_expires_at, now):
        db.rollback()
        return False
    row.last_heartbeat_at = now
    row.lease_expires_at = now + timedelta(seconds=CONNECTION_LEASE_SECONDS)
    db.commit()
    return True


def release_connection(db: Session, *, device_id, connection_id) -> None:
    models = _central_models(db)
    db.query(models.CentralRevocationConnection).filter(
        models.CentralRevocationConnection.device_id == device_id,
        models.CentralRevocationConnection.connection_id == connection_id,
    ).delete(synchronize_session=False)
    db.commit()


def _connection_is_current(db: Session, *, device_id, connection_id, now: datetime) -> bool:
    models = _central_models(db)
    row = db.query(models.CentralRevocationConnection).filter(
        models.CentralRevocationConnection.device_id == device_id,
        models.CentralRevocationConnection.connection_id == connection_id,
    ).first()
    return row is not None and _is_after(row.lease_expires_at, now)


def _retry_delay(attempt: int) -> int:
    base = min(2 ** max(attempt - 1, 0), MAX_RETRY_DELAY_SECONDS)
    return min(MAX_RETRY_DELAY_SECONDS, max(1, int(base * (0.75 + random.random() * 0.5))))


def pending_events(db: Session, device_id, *, limit: int = 50, now: datetime | None = None):
    models = _central_models(db)
    now = now or datetime.now(timezone.utc)
    expired = db.query(models.CentralRevocationEvent).filter(
        models.CentralRevocationEvent.device_id == device_id,
        models.CentralRevocationEvent.delivery_status == IN_FLIGHT,
        models.CentralRevocationEvent.delivery_expires_at <= now,
    ).all()
    for event in expired:
        event.delivery_status = PENDING
        event.connection_id = None
        event.delivery_expires_at = None
    if expired:
        db.commit()
    return (
        db.query(models.CentralRevocationEvent)
        .filter(
            models.CentralRevocationEvent.device_id == device_id,
            models.CentralRevocationEvent.acknowledged_at.is_(None),
            models.CentralRevocationEvent.delivery_status == PENDING,
            models.CentralRevocationEvent.poisoned_at.is_(None),
            (models.CentralRevocationEvent.next_attempt_at.is_(None) | (models.CentralRevocationEvent.next_attempt_at <= now)),
        )
        .order_by(models.CentralRevocationEvent.created_at.asc())
        .limit(limit)
        .all()
    )


def begin_delivery(
    db: Session,
    *,
    event_id,
    device_id,
    connection_id,
    now: datetime | None = None,
) -> bool:
    models = _central_models(db)
    now = now or datetime.now(timezone.utc)
    if not _connection_is_current(db, device_id=device_id, connection_id=connection_id, now=now):
        db.rollback()
        return False
    row = (
        db.query(models.CentralRevocationEvent)
        .filter(
            models.CentralRevocationEvent.event_id == event_id,
            models.CentralRevocationEvent.device_id == device_id,
            models.CentralRevocationEvent.acknowledged_at.is_(None),
            models.CentralRevocationEvent.delivery_status == PENDING,
            models.CentralRevocationEvent.poisoned_at.is_(None),
        )
        .with_for_update()
        .first()
    )
    if row is None or (row.next_attempt_at is not None and row.next_attempt_at > now):
        db.rollback()
        return False
    row.attempts += 1
    row.last_attempt_at = now
    row.delivery_status = IN_FLIGHT
    row.connection_id = connection_id
    row.delivery_expires_at = now + timedelta(seconds=DELIVERY_LEASE_SECONDS)
    db.commit()
    return True


def record_failure(
    db: Session,
    *,
    event_id,
    device_id,
    connection_id,
    error_code: str,
    retryable: bool,
    now: datetime | None = None,
) -> bool:
    models = _central_models(db)
    now = now or datetime.now(timezone.utc)
    row = db.query(models.CentralRevocationEvent).filter(
        models.CentralRevocationEvent.event_id == event_id,
        models.CentralRevocationEvent.device_id == device_id,
        models.CentralRevocationEvent.connection_id == connection_id,
        models.CentralRevocationEvent.acknowledged_at.is_(None),
    ).with_for_update().first()
    if row is None:
        db.rollback()
        return False
    row.last_error_code = error_code[:64]
    row.last_error_at = now
    row.connection_id = None
    row.delivery_expires_at = None
    if retryable and row.attempts < MAX_ATTEMPTS:
        row.delivery_status = PENDING
        row.next_attempt_at = now + timedelta(seconds=_retry_delay(row.attempts))
    else:
        row.delivery_status = POISONED
        row.poisoned_at = now
        row.next_attempt_at = None
    db.commit()
    return True


def acknowledge(db: Session, *, event_id, device_id, connection_id) -> bool:
    models = _central_models(db)
    now = datetime.now(timezone.utc)
    if not _connection_is_current(db, device_id=device_id, connection_id=connection_id, now=now):
        db.rollback()
        return False
    row = (
        db.query(models.CentralRevocationEvent)
        .filter(
            models.CentralRevocationEvent.event_id == event_id,
            models.CentralRevocationEvent.device_id == device_id,
            models.CentralRevocationEvent.connection_id == connection_id,
        )
        .with_for_update()
        .first()
    )
    if row is not None and row.acknowledged_at is None:
        row.acknowledged_at = now
        row.delivery_status = ACKNOWLEDGED
        row.connection_id = None
        row.delivery_expires_at = None
        row.next_attempt_at = None
        db.commit()
        return True
    db.rollback()
    return False


def negative_acknowledge(
    db: Session,
    *,
    event_id,
    device_id,
    connection_id,
    error_code: str,
    retryable: bool,
) -> bool:
    return record_failure(
        db,
        event_id=event_id,
        device_id=device_id,
        connection_id=connection_id,
        error_code=error_code,
        retryable=retryable,
    )


def verify_event(token: str, jwks: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    try:
        payload = verify_signed_claims(
            token,
            jwks,
            issuer=LICENSE_ISSUER,
            audience=REVOCATION_AUDIENCE,
            now=now,
        )
    except LicenseVerificationError as exc:
        raise RevocationError(exc.reason, "Revocation event could not be verified", 401) from exc
    required = {
        "schema_version", "iss", "aud", "event_id", "event_type",
        "reason_code", "license_id", "customer_profile_id", "device_id",
        "entitlement_version", "iat", "nbf", "exp", "jti",
    }
    if set(payload) != required or payload["schema_version"] != EVENT_SCHEMA_VERSION:
        raise RevocationError("INVALID_EVENT", "Revocation event claims are invalid", 401)
    if payload["event_type"] not in EVENT_TYPES or payload["reason_code"] not in REASON_CODES:
        raise RevocationError("INVALID_EVENT", "Revocation event type is invalid", 401)
    for name in ("event_id", "jti", "license_id", "customer_profile_id", "device_id"):
        try:
            uuid.UUID(str(payload[name]))
        except (ValueError, TypeError, AttributeError) as exc:
            raise RevocationError("INVALID_EVENT", "Revocation event identity is invalid", 401) from exc
    if isinstance(payload["entitlement_version"], bool) or not isinstance(payload["entitlement_version"], int) or payload["entitlement_version"] < 1:
        raise RevocationError("INVALID_EVENT", "Revocation entitlement version is invalid", 401)
    return payload
