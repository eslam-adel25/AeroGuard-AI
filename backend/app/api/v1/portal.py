import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session
from uuid import UUID

from ...core.auth_middleware import get_authenticated_user
from ...core.customer_features import FEATURE_KEYS, FEATURE_OPTIONS
from ...core.tenant import customer_profile_for_user
from ...database.session import get_db
from ...models.runtime_models import models_for_session
from ...schemas.schemas import (
    CustomerPortalAccount,
    CustomerPortalFeaturePermission,
    CustomerPortalOnboarding,
    CustomerPortalPayment,
    CustomerPortalSubscription,
    SubscriptionPaymentResponse,
    SubscriptionPaymentSubmit,
)
from ...services import license_authority
from ...services.license_authority import LicenseAuthorityError

router = APIRouter(prefix="/portal", tags=["Customer portal"])
logger = logging.getLogger(__name__)

EARLY_ACCESS_BUCKET = "aeroguard-desktop-releases"
EARLY_ACCESS_OBJECT_KEY = (
    "early-access/v1.0.0/AeroGuard-AI-1.0.0-Windows-x64-Setup.exe"
)
EARLY_ACCESS_ENDPOINT = (
    "https://c30ebd2c4fff365c23cb35db9bb07cbe.r2.cloudflarestorage.com"
)
EARLY_ACCESS_SHA256 = (
    "E9F10D041D3C8300379D13D6792E9A3E107AD38280CF72EDA0209DD7A17590D2"
)
EARLY_ACCESS_URL_TTL_SECONDS = 300


def _portal_feature_permissions(
    db: Session, profile
) -> list[CustomerPortalFeaturePermission]:
    models = models_for_session(db)
    permission_model = models.CustomerFeaturePermission
    available_keys = FEATURE_KEYS
    if db.info.get("aeroguard_runtime_profile") == "central":
        try:
            licensed_keys = license_authority.central_licensed_feature_keys(
                db, profile.customer_profile_id
            )
        except LicenseAuthorityError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail=str(exc)
            ) from exc
        if licensed_keys is not None:
            available_keys = licensed_keys

    assigned_permissions = {
        row.feature_key: row.is_allowed
        for row in db.query(permission_model)
        .filter(
            permission_model.customer_profile_id == profile.customer_profile_id,
            permission_model.feature_key.in_(FEATURE_KEYS),
        )
        .all()
    }
    all_features = bool(getattr(profile, "all_features", False))
    return [
        CustomerPortalFeaturePermission(
            feature_key=option.feature_key,
            label=option.label,
            assignment_status=(
                "assigned"
                if all_features or assigned_permissions.get(option.feature_key) is True
                else "disabled"
                if option.feature_key in assigned_permissions
                else "unassigned"
            ),
            availability_status=(
                "available"
                if option.feature_key in available_keys
                else "unavailable"
            ),
        )
        for option in FEATURE_OPTIONS
    ]


def _onboarding_next_action(user, profile) -> str:
    if profile.workflow_status == "REJECTED":
        return "CONTACT_SUPPORT"
    if profile.account_status == "INACTIVE":
        return "CONTACT_SUPPORT"
    if not user.is_verified:
        return "VERIFY_EMAIL"
    if (
        profile.account_status == "ACTIVE"
        and profile.workflow_status == "PLATFORM_CUSTOMER"
    ):
        return "OPEN_PORTAL"
    return "WAIT_FOR_OWNER"


class EarlyAccessInstallerDownload(BaseModel):
    download_url: str
    expires_in_seconds: int
    version: str
    channel: str
    platform: str
    size_bytes: int
    sha256: str


def _generate_early_access_download_url() -> str:
    import boto3
    from botocore.exceptions import BotoCoreError

    access_key = os.getenv("AEROGUARD_EARLY_ACCESS_R2_ACCESS_KEY_ID")
    secret_key = os.getenv("AEROGUARD_EARLY_ACCESS_R2_SECRET_ACCESS_KEY")
    if bool(access_key) != bool(secret_key):
        raise HTTPException(
            status_code=503,
            detail="Early Access download is temporarily unavailable",
        )

    try:
        if access_key and secret_key:
            session = boto3.Session(
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
            )
        else:
            session = boto3.Session(profile_name="aeroguard-r2")
        client = session.client(
            "s3",
            region_name="auto",
            endpoint_url=EARLY_ACCESS_ENDPOINT,
        )
        return client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": EARLY_ACCESS_BUCKET,
                "Key": EARLY_ACCESS_OBJECT_KEY,
            },
            ExpiresIn=EARLY_ACCESS_URL_TTL_SECONDS,
        )
    except BotoCoreError as exc:
        logger.warning(
            "Could not create Early Access download URL (%s)",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Early Access download is temporarily unavailable",
        ) from exc


@router.get(
    "/early-access/installer",
    response_model=EarlyAccessInstallerDownload,
)
def get_early_access_installer_download(
    response: Response,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
) -> EarlyAccessInstallerDownload:
    user = identity["_user"]
    if identity.get("role") not in {"Admin", "Administrator", "Officer"}:
        raise HTTPException(status_code=403, detail="Customer access required")

    profile = customer_profile_for_user(user)
    if (
        profile is None
        or profile.account_status != "ACTIVE"
        or profile.workflow_status != "PLATFORM_CUSTOMER"
    ):
        raise HTTPException(status_code=403, detail="Active customer access required")

    if db.info.get("aeroguard_runtime_profile") == "central":
        if not license_authority.effective_license(
            db, profile.customer_profile_id
        ):
            raise HTTPException(status_code=403, detail="Active customer license required")

    response.headers["Cache-Control"] = "no-store"
    return EarlyAccessInstallerDownload(
        download_url=_generate_early_access_download_url(),
        expires_in_seconds=EARLY_ACCESS_URL_TTL_SECONDS,
        version="1.0.0",
        channel="Early Access",
        platform="Windows x64",
        size_bytes=417895681,
        sha256=EARLY_ACCESS_SHA256,
    )


@router.get(
    "/onboarding",
    response_model=CustomerPortalOnboarding,
    response_model_exclude_none=True,
)
def get_customer_portal_onboarding(
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
) -> CustomerPortalOnboarding:
    user = identity["_user"]
    role = identity.get("role")
    if role not in {"Admin", "Administrator", "Officer"}:
        raise HTTPException(status_code=403, detail="Customer access required")
    if db.info.get("aeroguard_runtime_profile") == "local":
        raise HTTPException(
            status_code=403,
            detail="Customer onboarding information is unavailable in this runtime",
        )

    models = models_for_session(db)
    if role == "Officer":
        profile = user.customer_membership
        if (
            profile is None
            or user.customer_profile_id is None
            or profile.customer_profile_id != user.customer_profile_id
            or db.query(models.User.user_id)
            .filter(
                models.User.user_id == user.user_id,
                models.User.customer_profile_id == profile.customer_profile_id,
            )
            .first()
            is None
        ):
            raise HTTPException(
                status_code=404, detail="Customer profile is not configured"
            )
    else:
        profile = (
            db.query(models.CustomerProfile)
            .filter(models.CustomerProfile.user_id == user.user_id)
            .first()
        )
        if (
            profile is None
            or profile.user_id != user.user_id
            or user.customer_profile is None
            or user.customer_profile.customer_profile_id
            != profile.customer_profile_id
        ):
            raise HTTPException(
                status_code=404, detail="Customer profile is not configured"
            )

    return CustomerPortalOnboarding(
        customer_profile_id=profile.customer_profile_id,
        full_name=user.full_name,
        username=user.username,
        email=user.email,
        phone=user.phone,
        organization=user.organization,
        registration_date=user.created_at,
        is_verified=bool(user.is_verified),
        workflow_status=profile.workflow_status,
        account_status=profile.account_status,
        next_action=_onboarding_next_action(user, profile),
        rejection_message=profile.rejection_message,
        feature_permissions=_portal_feature_permissions(db, profile),
    )


@router.get(
    "/account",
    response_model=CustomerPortalAccount,
    response_model_exclude_none=True,
    response_model_exclude_unset=True,
)
def get_customer_portal_account(
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
) -> CustomerPortalAccount:
    user = identity["_user"]
    if identity.get("role") not in {"Admin", "Administrator", "Officer"}:
        raise HTTPException(status_code=403, detail="Customer access required")

    profile = customer_profile_for_user(user)
    if profile is None:
        raise HTTPException(
            status_code=403,
            detail="Customer membership is not configured",
        )
    if (
        profile.account_status != "ACTIVE"
        or profile.workflow_status != "PLATFORM_CUSTOMER"
    ):
        raise HTTPException(status_code=403, detail="Active customer access required")

    portal_data = {}
    if db.info.get("aeroguard_runtime_profile") == "central":
        try:
            models = models_for_session(db)
            subscriptions = license_authority.subscription_for_profile(
                db, profile.customer_profile_id
            )
            plan_ids = {row.plan_id for row in subscriptions}
            plans = {
                plan.plan_id: plan
                for plan in db.query(models.SubscriptionPlan)
                .filter(models.SubscriptionPlan.plan_id.in_(plan_ids))
                .all()
            } if plan_ids else {}
            subscription_ids = {row.subscription_id for row in subscriptions}
            licenses = {
                row.subscription_id: row
                for row in db.query(models.CentralLicense)
                .filter(models.CentralLicense.subscription_id.in_(subscription_ids))
                .all()
            } if subscription_ids else {}
            effective_features = license_authority.central_feature_keys(
                db, profile.customer_profile_id
            ) or set()
            portal_subscriptions = [
                CustomerPortalSubscription(
                    subscription_id=row.subscription_id,
                    plan_name=plans[row.plan_id].name,
                    status=row.status,
                    price=row.price_snapshot,
                    currency=row.currency_snapshot,
                    billing_interval=row.billing_interval_snapshot,
                    max_camera_count=row.max_camera_count,
                    max_device_count=row.max_device_count,
                    feature_keys=list(row.feature_keys or []),
                    effective_feature_keys=(
                        sorted(effective_features)
                        if (
                            row.subscription_id in licenses
                            and licenses[row.subscription_id].status == "active"
                        )
                        else []
                    ),
                    start_at=row.start_at,
                    end_at=row.end_at,
                    renewal_at=row.renewal_at,
                    license_status=(
                        licenses[row.subscription_id].status
                        if row.subscription_id in licenses
                        else None
                    ),
                    entitlement_version=(
                        licenses[row.subscription_id].entitlement_version
                        if row.subscription_id in licenses
                        else None
                    ),
                )
                for row in subscriptions
                if row.plan_id in plans
            ]
            payments = license_authority.payments_for_profile(
                db, profile.customer_profile_id
            )
            portal_data = {
                "subscriptions": portal_subscriptions,
                "subscription": portal_subscriptions[0] if portal_subscriptions else None,
                "payments": [
                    CustomerPortalPayment(
                        payment_id=payment.payment_id,
                        subscription_id=payment.subscription_id,
                        status=payment.status,
                        amount=payment.amount,
                        currency=payment.currency,
                        external_reference=payment.external_reference,
                        customer_note=payment.customer_note,
                        submitted_at=payment.submitted_at,
                        decided_at=payment.decided_at,
                    )
                    for payment in payments
                ],
            }
        except LicenseAuthorityError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail=str(exc)
            ) from exc

    return CustomerPortalAccount(
        customer_profile_id=profile.customer_profile_id,
        full_name=user.full_name,
        email=user.email,
        is_verified=bool(user.is_verified),
        username=user.username,
        phone=getattr(user, "phone", None),
        organization=getattr(user, "organization", None),
        registration_date=getattr(user, "created_at", None),
        workflow_status=profile.workflow_status,
        account_status=profile.account_status,
        rejection_message=profile.rejection_message,
        feature_permissions=_portal_feature_permissions(db, profile),
        **portal_data,
    )


@router.post(
    "/subscriptions/{subscription_id}/payments",
    response_model=SubscriptionPaymentResponse,
    status_code=201,
)
def submit_subscription_payment(
    subscription_id: UUID,
    payload: SubscriptionPaymentSubmit,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    user = identity["_user"]
    if identity.get("role") not in {"Admin", "Administrator", "Officer"}:
        raise HTTPException(status_code=403, detail="Customer access required")
    profile = customer_profile_for_user(user)
    if profile is None:
        raise HTTPException(
            status_code=403, detail="Customer membership is not configured"
        )
    try:
        return license_authority.submit_payment(
            db,
            subscription_id,
            profile.customer_profile_id,
            user.user_id,
            external_reference=payload.external_reference,
            amount=payload.amount,
            customer_note=payload.customer_note,
        )
    except LicenseAuthorityError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
