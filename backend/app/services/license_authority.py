from __future__ import annotations

import calendar
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy.orm import Session

from ..core.customer_features import FEATURE_KEYS
from ..models.runtime_models import models_for_session
from . import revocation


CURRENT_SUBSCRIPTION_STATUSES = (
    "pending_payment",
    "active",
    "past_due",
    "suspended",
)


class LicenseAuthorityError(ValueError):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


def _central_models(db: Session):
    if db.info.get("aeroguard_runtime_profile") != "central":
        raise LicenseAuthorityError("License authority not found", 404)
    return models_for_session(db)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event(db: Session, models, subscription_id, actor_id, event_type, details):
    db.add(
        models.SubscriptionEvent(
            event_id=uuid4(),
            subscription_id=subscription_id,
            actor_user_id=actor_id,
            event_type=event_type,
            details=details,
        )
    )


def _activity(db: Session, models, actor_id, event_type, details):
    db.add(
        models.ActivityLog(
            user_id=actor_id,
            event_type=event_type,
            details=details,
        )
    )


def _validate_plan_data(data: dict[str, Any]) -> None:
    if not str(data.get("name", "")).strip():
        raise LicenseAuthorityError("Plan name is required", 422)
    if data.get("billing_interval") not in {"monthly", "quarterly", "yearly"}:
        raise LicenseAuthorityError("Unsupported billing interval", 422)
    if data.get("pricing_basis") not in {"fixed", "per_camera"}:
        raise LicenseAuthorityError("Unsupported pricing basis", 422)
    currency = str(data.get("currency", "")).upper()
    if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        raise LicenseAuthorityError("Currency must be a three-letter code", 422)
    if Decimal(data.get("price", 0)) < 0:
        raise LicenseAuthorityError("Plan price cannot be negative", 422)
    data["currency"] = currency
    data["feature_keys"] = sorted(set(data.get("feature_keys") or []))
    unknown = set(data["feature_keys"]) - FEATURE_KEYS
    if unknown:
        raise LicenseAuthorityError("Plan contains an unsupported feature key", 422)
    if data["pricing_basis"] == "per_camera" and data.get("max_camera_count") is None:
        raise LicenseAuthorityError(
            "Per-camera plans require a maximum camera count", 422
        )


def list_plans(db: Session, *, enabled_only: bool = False):
    models = _central_models(db)
    query = db.query(models.SubscriptionPlan)
    if enabled_only:
        query = query.filter(models.SubscriptionPlan.is_enabled.is_(True))
    return query.order_by(models.SubscriptionPlan.name.asc()).all()


def create_plan(db: Session, data: dict[str, Any], actor_id):
    models = _central_models(db)
    _validate_plan_data(data)
    data["name"] = data["name"].strip()
    plan = models.SubscriptionPlan(
        plan_id=uuid4(),
        **data,
        created_by_user_id=actor_id,
        updated_by_user_id=actor_id,
    )
    db.add(plan)
    _activity(
        db,
        models,
        actor_id,
        "subscription_plan_created",
        {"plan_id": str(plan.plan_id), "name": plan.name},
    )
    db.commit()
    db.refresh(plan)
    return plan


def update_plan(db: Session, plan_id, data: dict[str, Any], actor_id):
    models = _central_models(db)
    plan = (
        db.query(models.SubscriptionPlan)
        .filter(models.SubscriptionPlan.plan_id == plan_id)
        .with_for_update()
        .first()
    )
    if plan is None:
        raise LicenseAuthorityError("Subscription plan not found", 404)
    changes = dict(data)
    if "feature_keys" in changes and changes["feature_keys"] is None:
        raise LicenseAuthorityError("Feature keys cannot be null", 422)
    merged = {
        "name": plan.name,
        "price": plan.price,
        "billing_interval": plan.billing_interval,
        "pricing_basis": plan.pricing_basis,
        "currency": plan.currency,
        "feature_keys": plan.feature_keys,
        "included_camera_count": plan.included_camera_count,
        "max_camera_count": plan.max_camera_count,
        "max_device_count": plan.max_device_count,
        **changes,
    }
    _validate_plan_data(merged)
    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()
    for key, value in changes.items():
        if key == "currency":
            value = str(value).upper()
        if key == "feature_keys":
            value = sorted(set(value))
        setattr(plan, key, value)
    plan.updated_by_user_id = actor_id
    _activity(
        db,
        models,
        actor_id,
        "subscription_plan_updated",
        {"plan_id": str(plan.plan_id), "changed_fields": sorted(changes)},
    )
    db.commit()
    db.refresh(plan)
    return plan


def _profile_lock(db: Session, models, customer_profile_id):
    profile = (
        db.query(models.CustomerProfile)
        .filter(models.CustomerProfile.customer_profile_id == customer_profile_id)
        .with_for_update()
        .first()
    )
    if profile is None:
        raise LicenseAuthorityError("Customer profile not found", 404)
    return profile


def _snapshot_plan(plan, actor_id, customer_profile_id, supersedes=None):
    quota = (
        plan.max_camera_count
        if plan.max_camera_count is not None
        else plan.included_camera_count
    )
    amount = Decimal(plan.price)
    if plan.pricing_basis == "per_camera":
        amount *= Decimal(quota)
    return {
        "subscription_id": uuid4(),
        "customer_profile_id": customer_profile_id,
        "plan_id": plan.plan_id,
        "status": "pending_payment",
        "price_snapshot": amount,
        "currency_snapshot": plan.currency,
        "billing_interval_snapshot": plan.billing_interval,
        "pricing_basis_snapshot": plan.pricing_basis,
        "max_camera_count": quota,
        "max_device_count": plan.max_device_count,
        "feature_keys": list(plan.feature_keys),
        "supersedes_subscription_id": supersedes,
        "created_by_user_id": actor_id,
        "updated_by_user_id": actor_id,
    }


def _create_subscription(
    db: Session,
    models,
    *,
    profile_id,
    plan_id,
    actor_id,
    supersedes=None,
):
    _profile_lock(db, models, profile_id)
    plan = (
        db.query(models.SubscriptionPlan)
        .filter(
            models.SubscriptionPlan.plan_id == plan_id,
            models.SubscriptionPlan.is_enabled.is_(True),
        )
        .first()
    )
    if plan is None:
        raise LicenseAuthorityError("Enabled subscription plan not found", 404)
    current = (
        db.query(models.CustomerSubscription)
        .filter(
            models.CustomerSubscription.customer_profile_id == profile_id,
            models.CustomerSubscription.status.in_(CURRENT_SUBSCRIPTION_STATUSES),
        )
        .with_for_update()
        .all()
    )
    if supersedes is None and current:
        raise LicenseAuthorityError(
            "Customer already has a current subscription; renew or close it first"
        )
    if supersedes is not None and any(
        row.status == "pending_payment" for row in current
    ):
        raise LicenseAuthorityError("A subscription renewal is already pending")
    if supersedes is not None and not any(
        row.subscription_id == supersedes
        and row.status in {"active", "past_due", "suspended"}
        for row in current
    ):
        raise LicenseAuthorityError(
            "Only an active, past-due, or suspended subscription can be renewed"
        )
    subscription = models.CustomerSubscription(
        **_snapshot_plan(plan, actor_id, profile_id, supersedes)
    )
    db.add(subscription)
    _event(
        db,
        models,
        subscription.subscription_id,
        actor_id,
        "subscription_created" if supersedes is None else "renewal_created",
        {"plan_id": str(plan.plan_id), "supersedes_subscription_id": str(supersedes) if supersedes else None},
    )
    _activity(
        db,
        models,
        actor_id,
        "customer_subscription_created",
        {
            "customer_profile_id": str(profile_id),
            "subscription_id": str(subscription.subscription_id),
            "plan_id": str(plan.plan_id),
        },
    )
    db.commit()
    db.refresh(subscription)
    return subscription


def assign_subscription(db: Session, customer_profile_id, plan_id, actor_id):
    models = _central_models(db)
    return _create_subscription(
        db,
        models,
        profile_id=customer_profile_id,
        plan_id=plan_id,
        actor_id=actor_id,
    )


def renew_subscription(
    db: Session, subscription_id, actor_id, replacement_plan_id=None
):
    models = _central_models(db)
    current = (
        db.query(models.CustomerSubscription)
        .filter(models.CustomerSubscription.subscription_id == subscription_id)
        .first()
    )
    if current is None:
        raise LicenseAuthorityError("Subscription not found", 404)
    return _create_subscription(
        db,
        models,
        profile_id=current.customer_profile_id,
        plan_id=replacement_plan_id or current.plan_id,
        actor_id=actor_id,
        supersedes=current.subscription_id,
    )


def submit_payment(
    db: Session,
    subscription_id,
    customer_profile_id,
    user_id,
    *,
    external_reference: str,
    amount: Decimal,
    customer_note: str | None,
):
    models = _central_models(db)
    subscription = (
        db.query(models.CustomerSubscription)
        .filter(
            models.CustomerSubscription.subscription_id == subscription_id,
            models.CustomerSubscription.customer_profile_id == customer_profile_id,
        )
        .with_for_update()
        .first()
    )
    if subscription is None:
        raise LicenseAuthorityError("Subscription not found", 404)
    if subscription.status != "pending_payment":
        raise LicenseAuthorityError("Subscription is not awaiting payment")
    payment = models.SubscriptionPayment(
        payment_id=uuid4(),
        subscription_id=subscription.subscription_id,
        status="submitted",
        amount=amount,
        currency=subscription.currency_snapshot,
        external_reference=external_reference.strip(),
        customer_note=customer_note,
        submitted_by_user_id=user_id,
    )
    db.add(payment)
    _event(
        db,
        models,
        subscription.subscription_id,
        user_id,
        "payment_submitted",
        {"payment_id": str(payment.payment_id), "amount": str(amount)},
    )
    db.commit()
    db.refresh(payment)
    return payment


def _add_interval(start: datetime, interval: str) -> datetime:
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}[interval]
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def decide_payment(
    db: Session,
    payment_id,
    actor_id,
    *,
    approve: bool,
    decision_note: str | None,
):
    models = _central_models(db)
    payment = (
        db.query(models.SubscriptionPayment)
        .filter(models.SubscriptionPayment.payment_id == payment_id)
        .with_for_update()
        .first()
    )
    if payment is None:
        raise LicenseAuthorityError("Payment record not found", 404)
    if payment.status != "submitted":
        raise LicenseAuthorityError("Payment has already been decided")
    subscription = (
        db.query(models.CustomerSubscription)
        .filter(
            models.CustomerSubscription.subscription_id == payment.subscription_id
        )
        .with_for_update()
        .first()
    )
    if subscription is None or subscription.status != "pending_payment":
        raise LicenseAuthorityError("Subscription is not awaiting payment")
    if approve and (
        Decimal(payment.amount) != Decimal(subscription.price_snapshot)
        or payment.currency.upper() != subscription.currency_snapshot.upper()
    ):
        raise LicenseAuthorityError("Payment amount or currency does not match the subscription")

    now = _now()
    payment.status = "approved" if approve else "rejected"
    payment.decided_by_user_id = actor_id
    payment.decided_at = now
    payment.decision_note = decision_note
    if approve:
        if subscription.supersedes_subscription_id is not None:
            previous = (
                db.query(models.CustomerSubscription)
                .filter(
                    models.CustomerSubscription.subscription_id
                    == subscription.supersedes_subscription_id
                )
                .with_for_update()
                .first()
            )
            if previous is not None and previous.status in {
                "active",
                "past_due",
                "suspended",
            }:
                previous.status = "expired"
                previous.end_at = now
                previous.renewal_at = None
                previous.updated_by_user_id = actor_id
                prior_license = (
                    db.query(models.CentralLicense)
                    .filter(
                        models.CentralLicense.subscription_id
                        == previous.subscription_id
                    )
                    .with_for_update()
                    .first()
                )
                if prior_license:
                    prior_license.status = "expired"
                    prior_license.valid_until = now
                    prior_license.entitlement_version += 1
                    prior_license.updated_by_user_id = actor_id
                _event(
                    db, models, previous.subscription_id, actor_id,
                    "subscription_superseded", {"replacement_subscription_id": str(subscription.subscription_id)},
                )
        subscription.status = "active"
        subscription.start_at = now
        subscription.end_at = _add_interval(
            now, subscription.billing_interval_snapshot
        )
        subscription.renewal_at = subscription.end_at
        license_record = (
            db.query(models.CentralLicense)
            .filter(
                models.CentralLicense.subscription_id == subscription.subscription_id
            )
            .with_for_update()
            .first()
        )
        is_new_license = license_record is None
        if is_new_license:
            license_record = models.CentralLicense(
                license_id=uuid4(),
                customer_profile_id=subscription.customer_profile_id,
                subscription_id=subscription.subscription_id,
                valid_from=now,
                entitlement_version=1,
            )
            db.add(license_record)
        license_record.status = "active"
        license_record.valid_from = now
        license_record.valid_until = subscription.end_at
        license_record.max_camera_count = subscription.max_camera_count
        license_record.max_device_count = subscription.max_device_count
        license_record.feature_keys = list(subscription.feature_keys)
        if not is_new_license:
            license_record.entitlement_version += 1
        license_record.updated_by_user_id = actor_id
        for pending_payment in (
            db.query(models.SubscriptionPayment)
            .filter(
                models.SubscriptionPayment.subscription_id == subscription.subscription_id,
                models.SubscriptionPayment.status == "submitted",
                models.SubscriptionPayment.payment_id != payment.payment_id,
            )
            .all()
        ):
            pending_payment.status = "rejected"
            pending_payment.decided_by_user_id = actor_id
            pending_payment.decided_at = now
            pending_payment.decision_note = "A different payment record was approved"
        event_type = "payment_approved"
    else:
        event_type = "payment_rejected"

    subscription.updated_by_user_id = actor_id
    _event(
        db,
        models,
        subscription.subscription_id,
        actor_id,
        event_type,
        {
            "payment_id": str(payment.payment_id),
            "decision_note": decision_note,
        },
    )
    _activity(
        db,
        models,
        actor_id,
        event_type,
        {
            "customer_profile_id": str(subscription.customer_profile_id),
            "subscription_id": str(subscription.subscription_id),
            "payment_id": str(payment.payment_id),
        },
    )
    db.commit()
    db.refresh(payment)
    db.refresh(subscription)
    return payment, subscription


def update_subscription_status(
    db: Session, subscription_id, actor_id, status: str, decision_note: str | None
):
    models = _central_models(db)
    allowed = {
        "active": {"past_due", "suspended", "cancelled"},
        "past_due": {"suspended", "cancelled"},
        "suspended": {"cancelled"},
        "pending_payment": {"cancelled"},
    }
    subscription = (
        db.query(models.CustomerSubscription)
        .filter(models.CustomerSubscription.subscription_id == subscription_id)
        .with_for_update()
        .first()
    )
    if subscription is None:
        raise LicenseAuthorityError("Subscription not found", 404)
    if status not in allowed.get(subscription.status, set()):
        raise LicenseAuthorityError("Invalid subscription status transition")
    subscription.status = status
    subscription.updated_by_user_id = actor_id
    license_record = (
        db.query(models.CentralLicense)
        .filter(models.CentralLicense.subscription_id == subscription.subscription_id)
        .with_for_update()
        .first()
    )
    if license_record is not None:
        license_record.status = "suspended" if status in {"past_due", "suspended"} else "revoked"
        license_record.entitlement_version += 1
        license_record.updated_by_user_id = actor_id
    if status == "cancelled":
        now = _now()
        for payment in (
            db.query(models.SubscriptionPayment)
            .filter(
                models.SubscriptionPayment.subscription_id
                == subscription.subscription_id,
                models.SubscriptionPayment.status == "submitted",
            )
            .with_for_update()
            .all()
        ):
            payment.status = "rejected"
            payment.decided_by_user_id = actor_id
            payment.decided_at = now
            payment.decision_note = "Subscription cancelled before payment approval"
    _event(
        db,
        models,
        subscription.subscription_id,
        actor_id,
        f"subscription_{status}",
        {"decision_note": decision_note},
    )
    _activity(
        db,
        models,
        actor_id,
        f"subscription_{status}",
        {"customer_profile_id": str(subscription.customer_profile_id), "subscription_id": str(subscription.subscription_id)},
    )
    event_type = "LICENSE_SUSPENDED" if status in {"past_due", "suspended"} else "LICENSE_REVOKED"
    reason_code = "license_suspended" if event_type == "LICENSE_SUSPENDED" else "license_revoked"
    for device in db.query(models.CentralDevice).filter(
        models.CentralDevice.customer_profile_id == subscription.customer_profile_id,
        models.CentralDevice.status == "active",
    ).all():
        revocation.create_event(
            db,
            customer_profile_id=subscription.customer_profile_id,
            device_id=device.device_id,
            event_type=event_type,
            reason_code=reason_code,
            actor_id=actor_id,
        )
    db.commit()
    db.refresh(subscription)
    return subscription


def subscription_for_profile(db: Session, customer_profile_id):
    models = _central_models(db)
    _expire_due_for_profile(db, models, customer_profile_id)
    return (
        db.query(models.CustomerSubscription)
        .filter(models.CustomerSubscription.customer_profile_id == customer_profile_id)
        .order_by(models.CustomerSubscription.created_at.desc())
        .all()
    )


def payments_for_profile(db: Session, customer_profile_id):
    models = _central_models(db)
    return (
        db.query(models.SubscriptionPayment)
        .join(
            models.CustomerSubscription,
            models.CustomerSubscription.subscription_id
            == models.SubscriptionPayment.subscription_id,
        )
        .filter(models.CustomerSubscription.customer_profile_id == customer_profile_id)
        .order_by(models.SubscriptionPayment.submitted_at.desc())
        .all()
    )


def payments_for_subscription(db: Session, subscription_id):
    models = _central_models(db)
    return (
        db.query(models.SubscriptionPayment)
        .filter(models.SubscriptionPayment.subscription_id == subscription_id)
        .order_by(models.SubscriptionPayment.submitted_at.desc())
        .all()
    )


def effective_license(db: Session, customer_profile_id):
    models = _central_models(db)
    _expire_due_for_profile(db, models, customer_profile_id)
    now = _now()
    return (
        db.query(models.CentralLicense)
        .join(
            models.CustomerSubscription,
            models.CustomerSubscription.subscription_id
            == models.CentralLicense.subscription_id,
        )
        .filter(
            models.CentralLicense.customer_profile_id == customer_profile_id,
            models.CentralLicense.status == "active",
            models.CentralLicense.valid_from <= now,
            (models.CentralLicense.valid_until.is_(None))
            | (models.CentralLicense.valid_until > now),
            models.CustomerSubscription.status == "active",
        )
        .order_by(models.CentralLicense.created_at.desc())
        .first()
    )


def _expire_due_for_profile(db: Session, models, customer_profile_id) -> None:
    now = _now()
    due = (
        db.query(models.CustomerSubscription)
        .filter(
            models.CustomerSubscription.customer_profile_id == customer_profile_id,
            models.CustomerSubscription.status == "active",
            models.CustomerSubscription.end_at.is_not(None),
            models.CustomerSubscription.end_at <= now,
        )
        .with_for_update()
        .all()
    )
    if not due:
        return
    for subscription in due:
        subscription.status = "expired"
        subscription.updated_at = now
        license_record = (
            db.query(models.CentralLicense)
            .filter(
                models.CentralLicense.subscription_id
                == subscription.subscription_id
            )
            .with_for_update()
            .first()
        )
        if license_record:
            license_record.status = "expired"
            license_record.valid_until = now
            license_record.entitlement_version += 1
        _event(
            db,
            models,
            subscription.subscription_id,
            None,
            "subscription_expired",
            {"reason": "term_ended"},
        )
    db.commit()


def central_licensed_feature_keys(
    db: Session, customer_profile_id
) -> set[str] | None:
    models = _central_models(db)
    has_subscription_history = (
        db.query(models.CustomerSubscription.subscription_id)
        .filter(
            models.CustomerSubscription.customer_profile_id == customer_profile_id
        )
        .first()
        is not None
    )
    if not has_subscription_history:
        return None
    license_record = effective_license(db, customer_profile_id)
    return set(license_record.feature_keys or []) if license_record else set()


def central_feature_keys(db: Session, customer_profile_id) -> set[str] | None:
    models = _central_models(db)
    licensed_features = central_licensed_feature_keys(db, customer_profile_id)
    if licensed_features is None:
        return None
    if not licensed_features:
        return set()
    profile = (
        db.query(models.CustomerProfile)
        .filter(models.CustomerProfile.customer_profile_id == customer_profile_id)
        .first()
    )
    if profile is None or profile.all_features:
        return licensed_features
    allowed = {
        row.feature_key
        for row in db.query(models.CustomerFeaturePermission)
        .filter(
            models.CustomerFeaturePermission.customer_profile_id
            == customer_profile_id,
            models.CustomerFeaturePermission.is_allowed.is_(True),
            models.CustomerFeaturePermission.feature_key.in_(licensed_features),
        )
        .all()
    }
    return licensed_features & allowed


def central_camera_quota(db: Session, customer_profile_id) -> int | None:
    models = _central_models(db)
    has_subscription_history = (
        db.query(models.CustomerSubscription.subscription_id)
        .filter(
            models.CustomerSubscription.customer_profile_id == customer_profile_id
        )
        .first()
        is not None
    )
    if not has_subscription_history:
        return None
    license_record = effective_license(db, customer_profile_id)
    return license_record.max_camera_count if license_record else 0


def central_device_quota(db: Session, customer_profile_id) -> int | None:
    models = _central_models(db)
    has_subscription_history = (
        db.query(models.CustomerSubscription.subscription_id)
        .filter(
            models.CustomerSubscription.customer_profile_id == customer_profile_id
        )
        .first()
        is not None
    )
    if not has_subscription_history:
        return None
    license_record = effective_license(db, customer_profile_id)
    return license_record.max_device_count if license_record else 0


def bump_active_entitlement_version(db: Session, customer_profile_id) -> None:
    models = _central_models(db)
    now = _now()
    license_record = (
        db.query(models.CentralLicense)
        .join(
            models.CustomerSubscription,
            models.CustomerSubscription.subscription_id
            == models.CentralLicense.subscription_id,
        )
        .filter(
            models.CentralLicense.customer_profile_id == customer_profile_id,
            models.CentralLicense.status == "active",
            models.CentralLicense.valid_from <= now,
            (models.CentralLicense.valid_until.is_(None))
            | (models.CentralLicense.valid_until > now),
            models.CustomerSubscription.status == "active",
        )
        .with_for_update()
        .first()
    )
    if license_record is not None:
        license_record.entitlement_version += 1
