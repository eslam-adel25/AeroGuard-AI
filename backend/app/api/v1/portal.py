from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from uuid import UUID

from ...core.auth_middleware import get_authenticated_user
from ...core.tenant import customer_profile_for_user
from ...database.session import get_db
from ...models.runtime_models import models_for_session
from ...schemas.schemas import (
    CustomerPortalAccount,
    CustomerPortalPayment,
    CustomerPortalSubscription,
    SubscriptionPaymentResponse,
    SubscriptionPaymentSubmit,
)
from ...services import license_authority
from ...services.license_authority import LicenseAuthorityError

router = APIRouter(prefix="/portal", tags=["Customer portal"])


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
                        decision_note=payment.decision_note,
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
        workflow_status=profile.workflow_status,
        account_status=profile.account_status,
        rejection_message=profile.rejection_message,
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
