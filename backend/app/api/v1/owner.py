from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from ...core.auth_middleware import (
    ensure_platform_owner_active,
    get_authenticated_user,
)
from ...core.customer_features import FEATURE_KEYS, FEATURE_OPTIONS
from ...database.session import get_db
from ...models.runtime_models import models_for_session
from ...schemas.schemas import (
    CustomerEntitlementResponse,
    CustomerSubscriptionResponse,
    OwnerCustomerAllFeaturesUpdate,
    OwnerCustomerActivation,
    OwnerCustomerConfigurationUpdate,
    OwnerCustomerDetails,
    OwnerCustomerFeatureUpdate,
    OwnerCustomerList,
    OwnerCustomerPermissions,
    OwnerCustomerRejection,
    OwnerCustomerSummary,
    OwnerFeatureOption,
    SubscriptionAssign,
    SubscriptionPaymentDecision,
    SubscriptionPaymentResponse,
    SubscriptionPlanCreate,
    SubscriptionPlanResponse,
    SubscriptionPlanUpdate,
    SubscriptionStatusUpdate,
)
from ...services import license_authority
from ...services.license_authority import LicenseAuthorityError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/owner", tags=["Owner"])

MASKED_PASSWORD = "••••••••"


def require_owner(identity: dict = Depends(get_authenticated_user)) -> dict:
    if identity.get("role") != "Owner":
        raise HTTPException(status_code=403, detail="Owner access required")
    ensure_platform_owner_active(identity["_user"])
    return identity


def _summary(profile: CustomerProfile, user: User) -> OwnerCustomerSummary:
    return OwnerCustomerSummary(
        customer_profile_id=profile.customer_profile_id,
        user_id=user.user_id,
        full_name=user.full_name,
        phone=user.phone,
        organization=user.organization,
        registration_date=user.created_at,
        last_updated=profile.updated_at,
        is_verified=bool(user.is_verified),
        workflow_status=profile.workflow_status,
        account_status=profile.account_status,
    )


def _customer_query(db: Session):
    models = models_for_session(db)
    CustomerProfile, User, Role = (
        models.CustomerProfile,
        models.User,
        models.Role,
    )
    return (
        db.query(CustomerProfile, User)
        .join(User, User.user_id == CustomerProfile.user_id)
        .options(joinedload(CustomerProfile.user).joinedload(User.role))
        .filter(~User.role.has(Role.role_name == "Owner"))
    )


def _search_filter(search: str | None, user_model):
    term = (search or "").strip()
    if not term:
        return None
    pattern = f"%{term}%"
    return or_(user_model.full_name.ilike(pattern), user_model.phone.ilike(pattern))


def _list_customers(
    db: Session,
    *,
    workflow_status: str,
    account_status: str | tuple[str, ...],
    verified_only: bool = False,
    search: str | None = None,
    limit: int,
    offset: int,
) -> OwnerCustomerList:
    models = models_for_session(db)
    CustomerProfile, User = models.CustomerProfile, models.User
    query = _customer_query(db).filter(
        CustomerProfile.workflow_status == workflow_status
    )
    if isinstance(account_status, tuple):
        query = query.filter(CustomerProfile.account_status.in_(account_status))
    else:
        query = query.filter(CustomerProfile.account_status == account_status)
    if verified_only:
        query = query.filter(User.is_verified.is_(True))
    search_clause = _search_filter(search, User)
    if search_clause is not None:
        query = query.filter(search_clause)

    total = query.count()
    rows = (
        query.order_by(User.created_at.asc(), User.user_id.asc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    items = [_summary(profile, user) for profile, user in rows]
    return OwnerCustomerList(items=items, total=total, limit=limit, offset=offset)


def _get_customer_profile(
    db: Session, profile_id: UUID, *, lock: bool = False
):
    models = models_for_session(db)
    CustomerProfile, User = models.CustomerProfile, models.User
    profile_query = db.query(CustomerProfile).filter(
        CustomerProfile.customer_profile_id == profile_id
    )
    if lock:
        profile_query = profile_query.with_for_update()
    profile = profile_query.first()
    if profile is None:
        raise HTTPException(status_code=404, detail="Customer profile not found")
    user = db.query(User).filter(User.user_id == profile.user_id).first()
    if user is None or (user.role and user.role.role_name == "Owner"):
        raise HTTPException(status_code=404, detail="Customer profile not found")
    return profile, user


def _commit_or_rollback(db: Session, operation: str) -> None:
    try:
        db.flush()
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Owner customer %s failed", operation)
        raise HTTPException(
            status_code=500, detail="Unable to save customer changes"
        ) from exc


def _customer_details(
    db: Session, profile_id: UUID, *, lock: bool = False
) -> OwnerCustomerDetails:
    models = models_for_session(db)
    CustomerProfile, User = models.CustomerProfile, models.User
    if lock:
        profile, user = _get_customer_profile(db, profile_id, lock=True)
    else:
        profile = (
            db.query(CustomerProfile)
            .filter(CustomerProfile.customer_profile_id == profile_id)
            .first()
        )
        if profile is None:
            raise HTTPException(status_code=404, detail="Customer profile not found")
        user = db.query(User).filter(User.user_id == profile.user_id).first()
        if user is None or (user.role and user.role.role_name == "Owner"):
            raise HTTPException(status_code=404, detail="Customer profile not found")

    return OwnerCustomerDetails(
        **_summary(profile, user).dict(),
        username=user.username,
        email=user.email,
        password=MASKED_PASSWORD,
        max_camera_count=profile.max_camera_count,
        owner_notes=profile.owner_notes,
        rejection_message=profile.rejection_message,
        rejected_at=profile.rejected_at,
        rejected_by_user_id=profile.rejected_by_user_id,
    )


def _apply_transition(
    db: Session,
    profile_id: UUID,
    transition: Callable[[CustomerProfile, User], None],
    operation: str,
) -> OwnerCustomerDetails:
    profile, user = _get_customer_profile(db, profile_id, lock=True)
    transition(profile, user)
    _commit_or_rollback(db, operation)
    db.refresh(profile)
    return _customer_details(db, profile_id)


def _require_platform_customer(profile: CustomerProfile) -> None:
    if profile.workflow_status != "PLATFORM_CUSTOMER":
        raise HTTPException(
            status_code=409,
            detail="Feature permissions require a platform customer",
        )


def _customer_permissions(
    db: Session, profile: CustomerProfile
) -> OwnerCustomerPermissions:
    CustomerFeaturePermission = models_for_session(db).CustomerFeaturePermission
    licensed_keys = None
    if db.info.get("aeroguard_runtime_profile") == "central":
        licensed_keys = license_authority.central_licensed_feature_keys(
            db, profile.customer_profile_id
        )
    available_keys = FEATURE_KEYS if licensed_keys is None else licensed_keys
    allowed_keys = {
        permission.feature_key
        for permission in db.query(CustomerFeaturePermission)
        .filter(
            CustomerFeaturePermission.customer_profile_id
            == profile.customer_profile_id,
            CustomerFeaturePermission.is_allowed.is_(True),
            CustomerFeaturePermission.feature_key.in_(available_keys),
        )
        .all()
    }
    return OwnerCustomerPermissions(
        all_features=profile.all_features,
        feature_keys=[
            option.feature_key
            for option in FEATURE_OPTIONS
            if option.feature_key in allowed_keys
        ],
        available_feature_keys=[
            option.feature_key
            for option in FEATURE_OPTIONS
            if option.feature_key in available_keys
        ],
    )


@router.get("/features", response_model=list[OwnerFeatureOption])
def list_owner_features(_identity: dict = Depends(require_owner)):
    return FEATURE_OPTIONS


@router.get("/requests/unread", response_model=OwnerCustomerList)
def list_unread_requests(
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    return _list_customers(
        db,
        workflow_status="UNREAD",
        account_status="PENDING",
        verified_only=True,
        limit=limit,
        offset=offset,
    )


@router.get("/requests/under-review", response_model=OwnerCustomerList)
def list_under_review_requests(
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    return _list_customers(
        db,
        workflow_status="UNDER_REVIEW",
        account_status="PENDING",
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/requests/rejected", response_model=OwnerCustomerList)
def list_rejected_requests(
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    return _list_customers(
        db,
        workflow_status="REJECTED",
        account_status="PENDING",
        search=search,
        limit=limit,
        offset=offset,
    )


@router.get("/customers", response_model=OwnerCustomerList)
def list_platform_customers(
    search: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    return _list_customers(
        db,
        workflow_status="PLATFORM_CUSTOMER",
        account_status=("ACTIVE", "INACTIVE"),
        limit=limit,
        offset=offset,
        search=search,
    )


@router.get(
    "/customers/{customer_profile_id}/permissions",
    response_model=OwnerCustomerPermissions,
)
def get_customer_permissions(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    profile, _user = _get_customer_profile(db, customer_profile_id)
    _require_platform_customer(profile)
    return _customer_permissions(db, profile)


@router.patch(
    "/customers/{customer_profile_id}/permissions",
    response_model=OwnerCustomerPermissions,
)
def update_customer_all_features(
    customer_profile_id: UUID,
    payload: OwnerCustomerAllFeaturesUpdate,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    profile, _user = _get_customer_profile(
        db, customer_profile_id, lock=True
    )
    _require_platform_customer(profile)
    changed = profile.all_features != payload.all_features
    profile.all_features = payload.all_features
    if changed and db.info.get("aeroguard_runtime_profile") == "central":
        license_authority.bump_active_entitlement_version(
            db, profile.customer_profile_id
        )
    _commit_or_rollback(db, "feature access update")
    db.refresh(profile)
    return _customer_permissions(db, profile)


@router.patch(
    "/customers/{customer_profile_id}/permissions/{feature_key}",
    response_model=OwnerCustomerPermissions,
)
def update_customer_feature(
    customer_profile_id: UUID,
    feature_key: str,
    payload: OwnerCustomerFeatureUpdate,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    CustomerFeaturePermission = models_for_session(db).CustomerFeaturePermission
    if feature_key not in FEATURE_KEYS:
        raise HTTPException(status_code=422, detail="Unknown customer feature")

    profile, _user = _get_customer_profile(
        db, customer_profile_id, lock=True
    )
    _require_platform_customer(profile)
    if payload.is_allowed and db.info.get("aeroguard_runtime_profile") == "central":
        licensed_keys = license_authority.central_licensed_feature_keys(
            db, profile.customer_profile_id
        )
        if licensed_keys is not None and feature_key not in licensed_keys:
            raise HTTPException(
                status_code=409,
                detail="Feature is not included in the active subscription",
            )
    if profile.all_features:
        raise HTTPException(
            status_code=409,
            detail="Disable all-feature access before changing individual features",
        )

    permission = (
        db.query(CustomerFeaturePermission)
        .filter(
            CustomerFeaturePermission.customer_profile_id
            == profile.customer_profile_id,
            CustomerFeaturePermission.feature_key == feature_key,
        )
        .with_for_update()
        .first()
    )
    if permission is None:
        permission = CustomerFeaturePermission(
            customer_profile_id=profile.customer_profile_id,
            feature_key=feature_key,
            is_allowed=payload.is_allowed,
        )
        db.add(permission)
        permission_changed = True
    else:
        permission_changed = permission.is_allowed != payload.is_allowed
        permission.is_allowed = payload.is_allowed

    if permission_changed and db.info.get("aeroguard_runtime_profile") == "central":
        license_authority.bump_active_entitlement_version(
            db, profile.customer_profile_id
        )
    _commit_or_rollback(db, "feature permission update")
    return _customer_permissions(db, profile)


@router.get("/customers/{customer_profile_id}", response_model=OwnerCustomerDetails)
def get_customer_details(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    return _customer_details(db, customer_profile_id)


@router.patch(
    "/customers/{customer_profile_id}/configuration",
    response_model=OwnerCustomerDetails,
)
def save_customer_configuration(
    customer_profile_id: UUID,
    payload: OwnerCustomerConfigurationUpdate,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    profile, _user = _get_customer_profile(
        db, customer_profile_id, lock=True
    )
    profile.max_camera_count = payload.max_camera_count
    profile.owner_notes = payload.owner_notes
    _commit_or_rollback(db, "configuration update")
    db.refresh(profile)
    return _customer_details(db, customer_profile_id)


@router.post(
    "/customers/{customer_profile_id}/under-review",
    response_model=OwnerCustomerDetails,
)
def move_customer_to_under_review(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    def transition(profile: CustomerProfile, user: User) -> None:
        if (
            profile.workflow_status != "UNREAD"
            or profile.account_status != "PENDING"
            or not user.is_verified
        ):
            raise HTTPException(status_code=409, detail="Request cannot move to review")
        profile.workflow_status = "UNDER_REVIEW"

    return _apply_transition(db, customer_profile_id, transition, "review transition")


@router.post(
    "/customers/{customer_profile_id}/reject",
    response_model=OwnerCustomerDetails,
)
def reject_customer(
    customer_profile_id: UUID,
    payload: OwnerCustomerRejection,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    ActivityLog = models_for_session(db).ActivityLog
    profile, user = _get_customer_profile(
        db, customer_profile_id, lock=True
    )
    if (
        profile.workflow_status not in {"UNREAD", "UNDER_REVIEW"}
        or profile.account_status != "PENDING"
    ):
        raise HTTPException(status_code=409, detail="Customer cannot be rejected")

    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Rejection message is required")

    owner_user: User = identity["_user"]
    profile.workflow_status = "REJECTED"
    profile.rejection_message = message
    profile.rejected_at = datetime.now(timezone.utc)
    profile.rejected_by_user_id = owner_user.user_id
    db.add(
        ActivityLog(
            user_id=owner_user.user_id,
            event_type="customer_rejected",
            details={
                "customer_profile_id": str(profile.customer_profile_id),
                "customer_user_id": str(user.user_id),
                "message": message,
            },
        )
    )
    _commit_or_rollback(db, "rejection")
    db.refresh(profile)
    return _customer_details(db, customer_profile_id)


@router.post(
    "/customers/{customer_profile_id}/reconsider",
    response_model=OwnerCustomerDetails,
)
def reconsider_customer(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    ActivityLog = models_for_session(db).ActivityLog
    profile, user = _get_customer_profile(
        db, customer_profile_id, lock=True
    )
    if (
        profile.workflow_status != "REJECTED"
        or profile.account_status != "PENDING"
    ):
        raise HTTPException(status_code=409, detail="Customer cannot be reconsidered")

    owner_user: User = identity["_user"]
    previous_message = profile.rejection_message
    profile.workflow_status = "UNDER_REVIEW"
    profile.rejection_message = None
    profile.rejected_at = None
    profile.rejected_by_user_id = None
    db.add(
        ActivityLog(
            user_id=owner_user.user_id,
            event_type="customer_reconsidered",
            details={
                "customer_profile_id": str(profile.customer_profile_id),
                "customer_user_id": str(user.user_id),
                "previous_rejection_message": previous_message,
            },
        )
    )
    _commit_or_rollback(db, "reconsideration")
    db.refresh(profile)
    return _customer_details(db, customer_profile_id)


@router.post(
    "/customers/{customer_profile_id}/activate",
    response_model=OwnerCustomerDetails,
)
def activate_customer(
    customer_profile_id: UUID,
    payload: OwnerCustomerActivation | None = Body(default=None),
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    def transition(profile: CustomerProfile, user: User) -> None:
        if profile.workflow_status not in {"UNREAD", "UNDER_REVIEW"}:
            raise HTTPException(status_code=409, detail="Customer cannot be activated")
        if profile.account_status != "PENDING":
            raise HTTPException(status_code=409, detail="Customer is not pending")
        if not user.is_verified:
            raise HTTPException(status_code=422, detail="Customer email is not verified")
        max_camera_count = (
            payload.max_camera_count if payload is not None else profile.max_camera_count
        )
        if max_camera_count is None:
            raise HTTPException(
                status_code=422, detail="Maximum camera count must be configured"
            )
        if max_camera_count < 0:
            raise HTTPException(status_code=422, detail="Maximum camera count is invalid")
        profile.max_camera_count = max_camera_count
        profile.account_status = "ACTIVE"
        profile.workflow_status = "PLATFORM_CUSTOMER"
        profile.all_features = True
        user.status = "Active"

    return _apply_transition(db, customer_profile_id, transition, "activation")


@router.post(
    "/customers/{customer_profile_id}/deactivate",
    response_model=OwnerCustomerDetails,
)
def deactivate_customer(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    def transition(profile: CustomerProfile, user: User) -> None:
        if (
            profile.workflow_status != "PLATFORM_CUSTOMER"
            or profile.account_status != "ACTIVE"
        ):
            raise HTTPException(status_code=409, detail="Customer is not active")
        profile.account_status = "INACTIVE"
        user.status = "Inactive"

    return _apply_transition(db, customer_profile_id, transition, "deactivation")


@router.post(
    "/customers/{customer_profile_id}/reactivate",
    response_model=OwnerCustomerDetails,
)
def reactivate_customer(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    def transition(profile: CustomerProfile, user: User) -> None:
        if (
            profile.workflow_status != "PLATFORM_CUSTOMER"
            or profile.account_status != "INACTIVE"
        ):
            raise HTTPException(status_code=409, detail="Customer is not inactive")
        profile.account_status = "ACTIVE"
        user.status = "Active"

    return _apply_transition(db, customer_profile_id, transition, "reactivation")


def _license_error(exc: LicenseAuthorityError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get(
    "/subscriptions/plans",
    response_model=list[SubscriptionPlanResponse],
)
def list_subscription_plans(
    enabled_only: bool = False,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    try:
        return license_authority.list_plans(db, enabled_only=enabled_only)
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc


@router.post(
    "/subscriptions/plans",
    response_model=SubscriptionPlanResponse,
    status_code=201,
)
def create_subscription_plan(
    payload: SubscriptionPlanCreate,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        return license_authority.create_plan(
            db, payload.dict(), identity["_user"].user_id
        )
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Could not create subscription plan")
        raise HTTPException(status_code=409, detail="Unable to create subscription plan") from exc


@router.patch(
    "/subscriptions/plans/{plan_id}",
    response_model=SubscriptionPlanResponse,
)
def update_subscription_plan(
    plan_id: UUID,
    payload: SubscriptionPlanUpdate,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        return license_authority.update_plan(
            db,
            plan_id,
            payload.dict(exclude_unset=True),
            identity["_user"].user_id,
        )
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Could not update subscription plan")
        raise HTTPException(status_code=409, detail="Unable to update subscription plan") from exc


@router.get(
    "/customers/{customer_profile_id}/subscriptions",
    response_model=list[CustomerSubscriptionResponse],
)
def list_customer_subscriptions(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    try:
        return license_authority.subscription_for_profile(db, customer_profile_id)
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc


@router.get(
    "/customers/{customer_profile_id}/entitlements",
    response_model=CustomerEntitlementResponse,
)
def get_customer_entitlements(
    customer_profile_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    _get_customer_profile(db, customer_profile_id)
    try:
        license_record = license_authority.effective_license(
            db, customer_profile_id
        )
        if license_record is None:
            raise HTTPException(
                status_code=404, detail="No active Central license"
            )
        effective_features = license_authority.central_feature_keys(
            db, customer_profile_id
        ) or set()
        return CustomerEntitlementResponse(
            license_id=license_record.license_id,
            customer_profile_id=license_record.customer_profile_id,
            subscription_id=license_record.subscription_id,
            status=license_record.status,
            valid_from=license_record.valid_from,
            valid_until=license_record.valid_until,
            max_camera_count=license_record.max_camera_count,
            max_device_count=license_record.max_device_count,
            feature_keys=license_record.feature_keys or [],
            effective_feature_keys=sorted(effective_features),
            entitlement_version=license_record.entitlement_version,
        )
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc


@router.post(
    "/customers/{customer_profile_id}/subscriptions",
    response_model=CustomerSubscriptionResponse,
    status_code=201,
)
def assign_customer_subscription(
    customer_profile_id: UUID,
    payload: SubscriptionAssign,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        return license_authority.assign_subscription(
            db,
            customer_profile_id,
            payload.plan_id,
            identity["_user"].user_id,
        )
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Could not assign customer subscription")
        raise HTTPException(status_code=409, detail="Unable to assign subscription") from exc


@router.post(
    "/subscriptions/{subscription_id}/renew",
    response_model=CustomerSubscriptionResponse,
    status_code=201,
)
def renew_customer_subscription(
    subscription_id: UUID,
    payload: SubscriptionAssign | None = Body(default=None),
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        return license_authority.renew_subscription(
            db,
            subscription_id,
            identity["_user"].user_id,
            payload.plan_id if payload else None,
        )
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Could not renew customer subscription")
        raise HTTPException(status_code=409, detail="Unable to renew subscription") from exc


@router.get(
    "/subscriptions/{subscription_id}/payments",
    response_model=list[SubscriptionPaymentResponse],
)
def list_subscription_payments(
    subscription_id: UUID,
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    try:
        return license_authority.payments_for_subscription(db, subscription_id)
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc


@router.post(
    "/subscriptions/payments/{payment_id}/approve",
    response_model=SubscriptionPaymentResponse,
)
def approve_subscription_payment(
    payment_id: UUID,
    payload: SubscriptionPaymentDecision,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        payment, _subscription = license_authority.decide_payment(
            db,
            payment_id,
            identity["_user"].user_id,
            approve=True,
            decision_note=payload.decision_note,
        )
        return payment
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Could not approve subscription payment")
        raise HTTPException(status_code=409, detail="Unable to approve payment") from exc


@router.post(
    "/subscriptions/payments/{payment_id}/reject",
    response_model=SubscriptionPaymentResponse,
)
def reject_subscription_payment(
    payment_id: UUID,
    payload: SubscriptionPaymentDecision,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        payment, _subscription = license_authority.decide_payment(
            db,
            payment_id,
            identity["_user"].user_id,
            approve=False,
            decision_note=payload.decision_note,
        )
        return payment
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Could not reject subscription payment")
        raise HTTPException(status_code=409, detail="Unable to reject payment") from exc


@router.patch(
    "/subscriptions/{subscription_id}/status",
    response_model=CustomerSubscriptionResponse,
)
def update_customer_subscription_status(
    subscription_id: UUID,
    payload: SubscriptionStatusUpdate,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        return license_authority.update_subscription_status(
            db,
            subscription_id,
            identity["_user"].user_id,
            payload.status,
            payload.decision_note,
        )
    except LicenseAuthorityError as exc:
        raise _license_error(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Could not update subscription lifecycle")
        raise HTTPException(status_code=409, detail="Unable to update subscription") from exc
