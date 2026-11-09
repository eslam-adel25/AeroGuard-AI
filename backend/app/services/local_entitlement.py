from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..core.customer_features import FEATURE_KEYS
from ..models.runtime_models import models_for_session
from . import local_license


class LocalEntitlementError(HTTPException):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 403,
        feature_key: str | None = None,
    ) -> None:
        details: dict[str, Any] = {"code": code, "message": message}
        if feature_key is not None:
            details["feature_key"] = feature_key
        super().__init__(status_code=status_code, detail=details)


def _local_identity(db: Session, identity: dict) -> dict:
    if getattr(db, "info", {}).get("aeroguard_runtime_profile") != "local":
        return identity
    if identity.get("_local_session") is not None:
        return identity
    models = models_for_session(db)
    session = (
        db.query(models.LocalSession)
        .filter(models.LocalSession.user_id == identity.get("user_id"))
        .first()
    )
    if session is None:
        raise LocalEntitlementError(
            "ENTITLEMENT_UNAVAILABLE",
            "Trusted Local license identity is unavailable.",
            status_code=503,
        )
    return {**identity, "_local_session": session}


def require_operation_allowed(db: Session, identity: dict) -> dict:
    if getattr(db, "info", {}).get("aeroguard_runtime_profile") != "local":
        return identity
    trusted_identity = _local_identity(db, identity)
    try:
        policy = local_license.evaluate_policy(db, trusted_identity)
    except (SQLAlchemyError, local_license.LocalLicenseError) as exc:
        raise LocalEntitlementError(
            "POLICY_STORAGE_UNAVAILABLE",
            "Trusted Local license policy is unavailable.",
            status_code=503,
        ) from exc
    if not policy.get("operation_allowed"):
        status = policy.get("policy_status")
        code = {
            local_license.POLICY_LICENSE_EXPIRED: "LICENSE_EXPIRED",
            local_license.POLICY_LICENSE_REVOKED: "LICENSE_REVOKED",
            local_license.POLICY_DEVICE_REVOKED: "DEVICE_REVOKED",
            local_license.POLICY_ACCOUNT_DISABLED: "ACCOUNT_DISABLED",
            local_license.POLICY_SUBSCRIPTION_INACTIVE: "SUBSCRIPTION_INACTIVE",
            local_license.POLICY_OFFLINE_EXPIRED: "OFFLINE_GRACE_EXPIRED",
            local_license.POLICY_CLOCK_ROLLBACK: "CLOCK_ROLLBACK",
        }.get(status, "LICENSE_NOT_OPERATIONAL")
        raise LocalEntitlementError(
            code,
            "The Local license does not permit this operation.",
        )
    return trusted_identity


def require_feature(
    db: Session,
    identity: dict,
    feature_key: str,
) -> dict:
    if feature_key not in FEATURE_KEYS:
        raise LocalEntitlementError(
            "ENTITLEMENT_UNAVAILABLE",
            "The requested entitlement is not recognized.",
            feature_key=feature_key,
        )
    trusted_identity = require_operation_allowed(db, identity)
    if getattr(db, "info", {}).get("aeroguard_runtime_profile") != "local":
        return trusted_identity
    models = models_for_session(db)
    row = (
        db.query(models.LocalLicenseState)
        .filter(models.LocalLicenseState.singleton_id == 1)
        .first()
    )
    if row is None or feature_key not in set(row.features or []):
        raise LocalEntitlementError(
            "FEATURE_NOT_ENTITLED",
            "This feature is not included in the active license.",
            feature_key=feature_key,
        )
    return trusted_identity


def require_camera_quota(db: Session, identity: dict, customer_profile_id: str) -> dict:
    trusted_identity = require_feature(db, identity, "cameras")
    if getattr(db, "info", {}).get("aeroguard_runtime_profile") != "local":
        return trusted_identity
    models = models_for_session(db)
    row = (
        db.query(models.LocalLicenseState)
        .filter(models.LocalLicenseState.singleton_id == 1)
        .with_for_update()
        .first()
    )
    if row is None or row.camera_quota is None:
        return trusted_identity
    from ..core.tenant import tenant_camera_ids

    count = (
        db.query(models.Camera)
        .filter(
            models.Camera.camera_id.in_(
                tenant_camera_ids(db, customer_profile_id)
            )
        )
        .count()
    )
    if count >= row.camera_quota:
        raise LocalEntitlementError(
            "CAMERA_QUOTA_EXCEEDED",
            "The customer camera quota has been reached.",
        )
    return trusted_identity


def camera_is_quota_eligible(
    db: Session,
    customer_profile_id: str,
    camera_id: str,
) -> bool:
    if getattr(db, "info", {}).get("aeroguard_runtime_profile") != "local":
        return True
    models = models_for_session(db)
    row = (
        db.query(models.LocalLicenseState)
        .filter(models.LocalLicenseState.singleton_id == 1)
        .first()
    )
    if row is None or row.camera_quota is None:
        return False
    from ..core.tenant import tenant_camera_ids

    eligible_ids = [
        str(value)
        for value, in (
            db.query(models.Camera.camera_id)
            .filter(
                models.Camera.camera_id.in_(
                    tenant_camera_ids(db, customer_profile_id)
                )
            )
            .order_by(models.Camera.camera_id.asc())
            .limit(row.camera_quota)
            .all()
        )
    ]
    return str(camera_id) in eligible_ids
