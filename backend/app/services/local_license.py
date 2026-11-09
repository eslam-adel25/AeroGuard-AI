from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..models.runtime_models import models_for_session
from .license_verifier import (
    LicenseArtifactClaims,
    LicenseVerificationError,
    validate_jwks,
    verify_license_artifact,
)
from .revocation import RevocationError, verify_event
from .local_runtime_notifications import (
    LocalRuntimeNotification,
    publish as publish_runtime_notification,
)


class LocalLicenseError(ValueError):
    def __init__(self, code: str, state: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.state = state


SYNC_INTERVAL_SECONDS = 12 * 60 * 60
OFFLINE_GRACE_SECONDS = 24 * 60 * 60
CLOCK_SKEW_TOLERANCE_SECONDS = 5 * 60
POLICY_ONLINE_VALID = "ONLINE_VALID"
POLICY_CHECK_DUE = "CHECK_DUE"
POLICY_OFFLINE_GRACE = "OFFLINE_GRACE"
POLICY_OFFLINE_EXPIRED = "OFFLINE_EXPIRED"
POLICY_LICENSE_EXPIRED = "LICENSE_EXPIRED"
POLICY_LICENSE_REVOKED = "LICENSE_REVOKED"
POLICY_DEVICE_REVOKED = "DEVICE_REVOKED"
POLICY_ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
POLICY_SUBSCRIPTION_INACTIVE = "SUBSCRIPTION_INACTIVE"
POLICY_INVALID_SIGNATURE = "INVALID_SIGNATURE"
POLICY_CUSTOMER_MISMATCH = "CUSTOMER_MISMATCH"
POLICY_DEVICE_MISMATCH = "DEVICE_MISMATCH"
POLICY_VERSION_ROLLBACK = "VERSION_ROLLBACK"
POLICY_CLOCK_ROLLBACK = "CLOCK_ROLLBACK"
POLICY_SECURITY_ERROR = "SECURITY_ERROR"
POLICY_NOT_ACTIVATED = "NOT_ACTIVATED"


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _record_time(row, current_time: datetime) -> None:
    observed = _aware(row.highest_observed_at)
    if observed is not None and current_time < observed - timedelta(seconds=CLOCK_SKEW_TOLERANCE_SECONDS):
        raise LocalLicenseError(
            "clock_rollback",
            "CLOCK_ROLLBACK",
            "Local clock moved backwards beyond the permitted tolerance",
        )
    if observed is None or current_time > observed:
        row.highest_observed_at = current_time


def evaluate_policy(
    db: Session,
    identity: dict,
    *,
    now: datetime | None = None,
    central_available: bool | None = None,
) -> dict[str, Any]:
    if db.info.get("aeroguard_runtime_profile") != "local":
        raise RuntimeError("Local license policy requires a Local session.")
    profile_id, device_id, _thumbprint = _local_binding(identity)
    models = models_for_session(db)
    row = db.query(models.LocalLicenseState).filter(
        models.LocalLicenseState.singleton_id == 1
    ).first()
    current_time = now or datetime.now(timezone.utc)
    if row is not None:
        previous_status = row.policy_status
        try:
            _record_time(row, current_time)
        except LocalLicenseError:
            row.policy_status = POLICY_CLOCK_ROLLBACK
            db.commit()
            if previous_status != POLICY_CLOCK_ROLLBACK:
                publish_runtime_notification(
                    LocalRuntimeNotification(
                        event_type="POLICY_CHANGED",
                        policy_version=row.entitlement_version,
                        policy_status=POLICY_CLOCK_ROLLBACK,
                        reason_code="CLOCK_ROLLBACK",
                    )
                )
            return {"policy_status": POLICY_CLOCK_ROLLBACK, "operation_allowed": False}
    else:
        previous_status = None
    if row is None:
        return {
            "policy_status": POLICY_NOT_ACTIVATED,
            "operation_allowed": False,
        }
    if str(row.customer_profile_id) != profile_id:
        return {"policy_status": POLICY_CUSTOMER_MISMATCH, "operation_allowed": False}
    if row.device_id != device_id:
        return {"policy_status": POLICY_DEVICE_MISMATCH, "operation_allowed": False}
    expires_at = _aware(row.expires_at)
    due_at = _aware(row.next_check_due_at)
    grace_deadline = _aware(row.grace_deadline_at)
    validation = row.validation_status
    if row.policy_status in {
        POLICY_LICENSE_REVOKED,
        POLICY_DEVICE_REVOKED,
        POLICY_ACCOUNT_DISABLED,
    }:
        status = row.policy_status
    elif validation in {"INVALID_SIGNATURE", "UNKNOWN_SIGNING_KEY"}:
        status = POLICY_INVALID_SIGNATURE
    elif validation in {"LICENSE_SUSPENDED"} or row.subscription_status != "active":
        status = POLICY_LICENSE_REVOKED if validation == "LICENSE_SUSPENDED" else POLICY_SUBSCRIPTION_INACTIVE
    elif expires_at is not None and current_time >= expires_at:
        status = POLICY_LICENSE_EXPIRED
    elif due_at is not None and current_time >= due_at:
        if grace_deadline is None:
            grace_deadline = due_at + timedelta(seconds=OFFLINE_GRACE_SECONDS)
            row.grace_deadline_at = grace_deadline
        if current_time >= grace_deadline:
            status = POLICY_OFFLINE_EXPIRED
        elif central_available is False or row.policy_status == POLICY_OFFLINE_GRACE:
            status = POLICY_OFFLINE_GRACE
        else:
            status = POLICY_CHECK_DUE
    else:
        status = POLICY_ONLINE_VALID
    row.policy_status = status
    db.commit()
    if previous_status != status:
        publish_runtime_notification(
            LocalRuntimeNotification(
                event_type="POLICY_CHANGED",
                policy_version=row.entitlement_version,
                policy_status=status,
                reason_code=status,
            )
        )
    effective_deadline = None
    if grace_deadline is not None and expires_at is not None:
        effective_deadline = min(grace_deadline, expires_at)
    return {
        "policy_status": status,
        "operation_allowed": status in {POLICY_ONLINE_VALID, POLICY_CHECK_DUE, POLICY_OFFLINE_GRACE},
        "next_check_due_at": _iso(due_at),
        "grace_deadline_at": _iso(grace_deadline),
        "effective_deadline_at": _iso(effective_deadline),
        "expires_at": _iso(expires_at),
        "last_successful_sync_at": _iso(row.last_synced_at),
        "last_central_failure_at": _iso(row.last_central_failure_at),
    }


def mark_central_unavailable(
    db: Session,
    identity: dict,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    if db.info.get("aeroguard_runtime_profile") != "local":
        raise RuntimeError("Local license policy requires a Local session.")
    profile_id, device_id, _thumbprint = _local_binding(identity)
    models = models_for_session(db)
    row = db.query(models.LocalLicenseState).filter(
        models.LocalLicenseState.singleton_id == 1
    ).with_for_update().first()
    current_time = now or datetime.now(timezone.utc)
    if row is None:
        return {"policy_status": POLICY_NOT_ACTIVATED, "operation_allowed": False}
    if str(row.customer_profile_id) != profile_id or row.device_id != device_id:
        raise LocalLicenseError("device_mismatch", "DEVICE_MISMATCH", "License binding does not match")
    _record_time(row, current_time)
    due_at = _aware(row.next_check_due_at)
    if due_at is not None and current_time >= due_at:
        row.grace_deadline_at = row.grace_deadline_at or due_at + timedelta(seconds=OFFLINE_GRACE_SECONDS)
        row.policy_status = POLICY_OFFLINE_GRACE
    row.last_central_failure_at = current_time
    db.commit()
    return evaluate_policy(db, identity, now=current_time, central_available=False)


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class CentralJwksClient:
    def __init__(self, origin: str | None = None) -> None:
        configured = (origin or os.getenv("AEROGUARD_CENTRAL_ORIGIN") or "").strip()
        parsed = urlsplit(configured)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise LocalLicenseError(
                "central_unavailable",
                "CENTRAL_UNAVAILABLE",
                "Trusted Central HTTPS origin is unavailable",
            )
        self._url = f"https://{parsed.netloc}/api/v1/.well-known/jwks.json"
        self._jwks: dict[str, list[dict[str, Any]]] | None = None
        self._expires_at = 0.0
        self._lock = Lock()

    def get(self, *, force_refresh: bool = False) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            if not force_refresh and self._jwks is not None and time.monotonic() < self._expires_at:
                return self._jwks
            request = urllib.request.Request(
                self._url,
                headers={"Accept": "application/jwk-set+json"},
                method="GET",
            )
            opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=ssl.create_default_context()),
                _RejectRedirects(),
            )
            try:
                with opener.open(request, timeout=8) as response:
                    if response.status != 200:
                        raise LocalLicenseError(
                            "central_unavailable",
                            "CENTRAL_UNAVAILABLE",
                            "Central public keys are unavailable",
                        )
                    body = response.read(65_537)
                    if len(body) > 65_536:
                        raise LocalLicenseError(
                            "invalid_jwks", "UNKNOWN_SIGNING_KEY", "Central JWKS is invalid"
                        )
                    raw = json.loads(body.decode("utf-8"))
                    jwks = validate_jwks(raw)
                    max_age = _max_age(response.headers.get("Cache-Control", ""))
            except LocalLicenseError:
                raise
            except (
                urllib.error.URLError,
                TimeoutError,
                OSError,
                UnicodeDecodeError,
                json.JSONDecodeError,
                LicenseVerificationError,
            ) as exc:
                code = (
                    "invalid_jwks"
                    if isinstance(exc, LicenseVerificationError)
                    else "central_unavailable"
                )
                state = "UNKNOWN_SIGNING_KEY" if code == "invalid_jwks" else "CENTRAL_UNAVAILABLE"
                raise LocalLicenseError(
                    code, state, "Central public keys could not be validated"
                ) from exc
            self._jwks = jwks
            self._expires_at = time.monotonic() + max_age
            return jwks


def _max_age(cache_control: str) -> int:
    match = re.search(r"(?:^|,)\s*max-age=(\d+)\s*(?:,|$)", cache_control, re.I)
    if not match:
        return 60
    return min(int(match.group(1)), 300)


_DEFAULT_JWKS_CLIENT = None


def _default_jwks_client() -> CentralJwksClient:
    global _DEFAULT_JWKS_CLIENT
    if _DEFAULT_JWKS_CLIENT is None:
        _DEFAULT_JWKS_CLIENT = CentralJwksClient()
    return _DEFAULT_JWKS_CLIENT


def _verified_claims(
    artifact: str,
    client: CentralJwksClient,
    *,
    now: datetime | None = None,
    force_refresh: bool = False,
) -> tuple[LicenseArtifactClaims, str]:
    try:
        jwks = client.get(force_refresh=force_refresh)
        try:
            claims = verify_license_artifact(artifact, jwks, now=now)
        except LicenseVerificationError as exc:
            if exc.reason != "unknown_kid" or force_refresh:
                raise
            claims = verify_license_artifact(
                artifact,
                client.get(force_refresh=True),
                now=now,
            )
    except LicenseVerificationError as exc:
        states = {
            "unknown_kid": "UNKNOWN_SIGNING_KEY",
            "expired_token": "EXPIRED",
            "invalid_signature": "INVALID_SIGNATURE",
            "invalid_jwks": "UNKNOWN_SIGNING_KEY",
        }
        raise LocalLicenseError(
            exc.reason,
            states.get(exc.reason, "INVALID_SIGNATURE"),
            "License artifact could not be verified",
        ) from exc
    return claims, _claims_hash(artifact)


def _claims_hash(artifact: str) -> str:
    try:
        payload_segment = artifact.split(".")[1]
        payload = payload_segment.encode("ascii")
        payload += b"=" * (-len(payload) % 4)
        decoded = base64.b64decode(payload, altchars=b"-_", validate=True)
        return hashlib.sha256(decoded).hexdigest()
    except (IndexError, ValueError, UnicodeEncodeError, binascii.Error) as exc:
        raise LocalLicenseError(
            "malformed_token", "INVALID_SIGNATURE", "License artifact is malformed"
        ) from exc


def _local_binding(identity: dict) -> tuple[str, str, str]:
    if identity.get("role") == "Owner":
        raise LocalLicenseError(
            "customer_access_required",
            "CUSTOMER_MISMATCH",
            "A customer identity is required",
        )
    session = identity.get("_local_session")
    profile_id = identity.get("customer_profile_id")
    if session is None or not session.central_device_id or not session.device_thumbprint:
        raise LocalLicenseError(
            "trusted_identity_missing",
            "DEVICE_MISMATCH",
            "Trusted Desktop device identity is unavailable",
        )
    if profile_id is None:
        raise LocalLicenseError(
            "trusted_identity_missing",
            "CUSTOMER_MISMATCH",
            "Trusted customer identity is unavailable",
        )
    return str(profile_id), str(session.central_device_id), session.device_thumbprint


def synchronize_license(
    db: Session,
    artifact: str,
    identity: dict,
    *,
    jwks_client: CentralJwksClient | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if db.info.get("aeroguard_runtime_profile") != "local":
        raise RuntimeError("Local license synchronization requires a Local session.")
    profile_id, device_id, thumbprint = _local_binding(identity)
    client = jwks_client or _default_jwks_client()
    claims, claims_hash = _verified_claims(artifact, client, now=now)
    if str(claims.customer_profile_id) != profile_id:
        raise LocalLicenseError(
            "customer_mismatch", "CUSTOMER_MISMATCH", "License customer does not match"
        )
    if str(claims.device_id) != device_id or claims.device_thumbprint != thumbprint:
        raise LocalLicenseError(
            "device_mismatch", "DEVICE_MISMATCH", "License device does not match"
        )

    models = models_for_session(db)
    current_time = now or datetime.now(timezone.utc)
    row = (
        db.query(models.LocalLicenseState)
        .filter(models.LocalLicenseState.singleton_id == 1)
        .with_for_update()
        .first()
    )
    previous_quota = None
    previous_features: set[str] = set()
    previous_artifact_hash = None
    previous_policy_status = None
    if row is not None:
        previous_quota = row.camera_quota
        previous_features = set(row.features or [])
        previous_artifact_hash = row.artifact_hash
        previous_policy_status = row.policy_status
        _record_time(row, current_time)
        if str(row.customer_profile_id) != profile_id:
            raise LocalLicenseError(
                "customer_mismatch",
                "CUSTOMER_MISMATCH",
                "A different customer is already bound to this installation",
            )
        if row.device_id != device_id:
            raise LocalLicenseError(
                "device_mismatch",
                "DEVICE_MISMATCH",
                "A different Desktop device is already bound to this installation",
            )
        if claims.entitlement_version < row.entitlement_version:
            raise LocalLicenseError(
                "version_rollback",
                "VERSION_ROLLBACK",
                "License entitlement version is older than the accepted version",
            )
        if claims.entitlement_version > row.entitlement_version:
            claims, claims_hash = _verified_claims(
                artifact,
                client,
                now=now,
                force_refresh=True,
            )
            if str(claims.customer_profile_id) != profile_id:
                raise LocalLicenseError(
                    "customer_mismatch",
                    "CUSTOMER_MISMATCH",
                    "License customer does not match",
                )
            if (
                str(claims.device_id) != device_id
                or claims.device_thumbprint != thumbprint
            ):
                raise LocalLicenseError(
                    "device_mismatch",
                    "DEVICE_MISMATCH",
                    "License device does not match",
                )
        if claims.entitlement_version == row.entitlement_version:
            if (
                claims_hash != row.artifact_hash
                or str(claims.license_id) != row.license_id
                or str(claims.jti) != row.jti
                or str(claims.subscription_id) != row.subscription_id
                or claims.device_thumbprint != thumbprint
            ):
                raise LocalLicenseError(
                    "version_conflict",
                    "VERSION_ROLLBACK",
                    "License version conflicts with the accepted artifact",
                )
    try:
        if row is None:
            row = models.LocalLicenseState(singleton_id=1)
            db.add(row)
        row.customer_profile_id = claims.customer_profile_id
        row.device_id = device_id
        row.license_id = str(claims.license_id)
        row.subscription_id = str(claims.subscription_id)
        row.kid = _artifact_kid(artifact)
        row.jti = str(claims.jti)
        row.artifact_hash = claims_hash
        row.entitlement_version = claims.entitlement_version
        row.schema_version = claims.schema_version
        row.issued_at = datetime.fromtimestamp(claims.iat, timezone.utc)
        row.expires_at = datetime.fromtimestamp(claims.exp, timezone.utc)
        row.last_verified_at = current_time
        row.last_synced_at = current_time
        row.next_check_due_at = current_time + timedelta(seconds=SYNC_INTERVAL_SECONDS)
        row.grace_deadline_at = None
        row.last_central_failure_at = None
        row.policy_status = POLICY_ONLINE_VALID
        row.highest_observed_at = current_time
        row.validation_status = "VALID"
        row.signed_artifact = artifact
        row.subscription_status = claims.subscription_state
        row.camera_quota = claims.camera_quota
        row.device_quota = claims.device_quota
        row.features = list(claims.features)
        db.commit()
        entitlement_changed = (
            row is not None
            and (
                previous_artifact_hash != claims_hash
                or previous_quota != claims.camera_quota
                or previous_features != set(claims.features)
                or previous_policy_status != row.policy_status
            )
        )
        affected_camera_ids: tuple[str, ...] = ()
        if (
            previous_quota is not None
            and claims.camera_quota is not None
            and claims.camera_quota < previous_quota
        ):
            camera_model = getattr(models, "Camera", None)
            if camera_model is not None:
                affected_camera_ids = tuple(
                    str(camera.camera_id)
                    for camera in db.query(camera_model)
                    .filter(camera_model.customer_profile_id == claims.customer_profile_id)
                    .order_by(camera_model.camera_id.asc())
                    .offset(claims.camera_quota)
                    .all()
                )
        cameras_removed = "cameras" in previous_features and "cameras" not in set(claims.features)
        if row is not None and (previous_artifact_hash is None or entitlement_changed):
            publish_runtime_notification(
                LocalRuntimeNotification(
                    event_type="ENTITLEMENT_CHANGED",
                    policy_version=row.entitlement_version,
                    policy_status=row.policy_status,
                    feature_key="cameras" if cameras_removed else None,
                    camera_ids=affected_camera_ids,
                    reason_code="LICENSE_SYNCHRONIZED",
                )
            )
    except SQLAlchemyError as exc:
        db.rollback()
        raise LocalLicenseError(
            "storage_error", "STORAGE_ERROR", "Local license state could not be saved"
        ) from exc
    return license_status(db, identity, now=current_time)


def license_status(
    db: Session,
    identity: dict,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    if db.info.get("aeroguard_runtime_profile") != "local":
        raise RuntimeError("Local license status requires a Local session.")
    profile_id, device_id, _thumbprint = _local_binding(identity)
    models = models_for_session(db)
    row = (
        db.query(models.LocalLicenseState)
        .filter(models.LocalLicenseState.singleton_id == 1)
        .first()
    )
    if row is None:
        return {"status": "NOT_ACTIVATED"}
    if str(row.customer_profile_id) != profile_id:
        return {"status": "CUSTOMER_MISMATCH"}
    if row.device_id != device_id:
        return {"status": "DEVICE_MISMATCH"}
    current_time = now or datetime.now(timezone.utc)
    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    status = row.validation_status
    remaining = (expires_at - current_time).total_seconds()
    if remaining <= 0:
        status = "EXPIRED"
    elif remaining <= 60 * 60:
        status = "EXPIRING"
    else:
        status = "VALID"
    result = {
        "status": status,
        "policy_status": row.policy_status,
        "license_id": row.license_id,
        "customer_profile_id": str(row.customer_profile_id),
        "device_id": row.device_id,
        "subscription_id": row.subscription_id,
        "subscription_status": row.subscription_status,
        "expires_at": expires_at.isoformat(),
        "last_synchronized_at": _iso(row.last_synced_at),
        "camera_quota": row.camera_quota,
        "device_quota": row.device_quota,
        "features": list(row.features or []),
        "entitlement_version": row.entitlement_version,
        "next_check_due_at": _iso(row.next_check_due_at),
        "grace_deadline_at": _iso(row.grace_deadline_at),
        "last_central_failure_at": _iso(row.last_central_failure_at),
        "highest_observed_at": _iso(row.highest_observed_at),
    }
    result.update(evaluate_policy(db, identity, now=current_time))
    return result


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _artifact_kid(artifact: str) -> str:
    try:
        header_segment = artifact.split(".", 1)[0].encode("ascii")
        header_segment += b"=" * (-len(header_segment) % 4)
        header = json.loads(
            base64.b64decode(header_segment, altchars=b"-_", validate=True)
        )
        kid = header["kid"]
        if not isinstance(kid, str):
            raise ValueError("Invalid key id")
        return kid
    except (
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        UnicodeEncodeError,
        json.JSONDecodeError,
        binascii.Error,
    ) as exc:
        raise LocalLicenseError(
            "malformed_token", "INVALID_SIGNATURE", "License artifact is malformed"
        ) from exc


def apply_revocation(
    db: Session,
    signed_event: str,
    identity: dict,
    *,
    jwks_client: CentralJwksClient | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    if db.info.get("aeroguard_runtime_profile") != "local":
        raise RuntimeError("Local revocation handling requires a Local session.")
    profile_id, device_id, _thumbprint = _local_binding(identity)
    client = jwks_client or _default_jwks_client()
    try:
        payload = verify_event(signed_event, client.get(), now=now)
    except RevocationError as exc:
        if exc.code != "unknown_kid":
            raise LocalLicenseError(exc.code, "INVALID_SIGNATURE", str(exc)) from exc
        payload = verify_event(signed_event, client.get(force_refresh=True), now=now)
    if payload["customer_profile_id"] != profile_id or payload["device_id"] != device_id:
        raise LocalLicenseError("device_mismatch", "DEVICE_MISMATCH", "Revocation target does not match")
    models = models_for_session(db)
    try:
        row = db.query(models.LocalLicenseState).filter(models.LocalLicenseState.singleton_id == 1).with_for_update().first()
        if row is None or str(row.customer_profile_id) != profile_id or row.device_id != device_id:
            raise LocalLicenseError("license_missing", "CUSTOMER_MISMATCH", "No matching Local license exists")
        if str(payload["license_id"]) != row.license_id:
            raise LocalLicenseError("license_mismatch", "CUSTOMER_MISMATCH", "Revocation license does not match")
        existing = db.query(models.LocalRevocationEvent).filter(models.LocalRevocationEvent.event_id == payload["event_id"]).first()
        if existing is not None:
            result = license_status(db, identity, now=now)
            result["result"] = "ALREADY_APPLIED"
            return result
        if payload["entitlement_version"] < row.entitlement_version:
            raise LocalLicenseError("version_rollback", "VERSION_ROLLBACK", "Revocation event is stale")
        row.validation_status = "LICENSE_SUSPENDED" if payload["event_type"] == "LICENSE_SUSPENDED" else "EXPIRED"
        row.policy_status = (
            POLICY_LICENSE_REVOKED
            if payload["event_type"] == "LICENSE_SUSPENDED"
            else POLICY_DEVICE_REVOKED
            if payload["event_type"] == "DEVICE_REVOKED"
            else POLICY_LICENSE_EXPIRED
        )
        db.add(models.LocalRevocationEvent(
            event_id=payload["event_id"],
            license_id=row.license_id,
            entitlement_version=payload["entitlement_version"],
            event_type=payload["event_type"],
            reason_code=payload["reason_code"],
            accepted_at=now or datetime.now(timezone.utc),
            signed_event=signed_event,
        ))
        db.commit()
        publish_runtime_notification(
            LocalRuntimeNotification(
                event_type="LICENSE_REVOKED",
                policy_version=row.entitlement_version,
                policy_status=row.policy_status,
                reason_code=payload["reason_code"],
            )
        )
    except LocalLicenseError:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise LocalLicenseError("storage_error", "STORAGE_ERROR", "Local revocation state could not be saved") from exc
    result = license_status(db, identity, now=now)
    result["result"] = "APPLIED"
    return result
