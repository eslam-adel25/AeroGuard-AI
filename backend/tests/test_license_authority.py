from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1 import owner as owner_api
from app.api.v1 import portal as portal_api
from app.core.auth_middleware import get_authenticated_user
from app.core.customer_features import has_customer_feature
from app.database.session import get_db
from app.models.central import CentralBase
from app.models.runtime_models import models_for_profile
from app.services import license_authority as authority


@pytest.fixture
def license_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CentralBase.metadata.create_all(engine)
    models = models_for_profile("central")
    db = Session(engine)
    db.info["aeroguard_runtime_profile"] = "central"
    db.info["aeroguard_models"] = models

    owner_role = models.Role(role_id=uuid4(), role_name="Owner")
    customer_role = models.Role(role_id=uuid4(), role_name="Admin")
    owner = models.User(
        user_id=uuid4(),
        role=owner_role,
        full_name="Owner",
        username="owner",
        email="owner@example.com",
        password_hash="unused",
        status="Active",
        is_verified=True,
    )
    customer = models.User(
        user_id=uuid4(),
        role=customer_role,
        full_name="Customer",
        username="customer",
        email="customer@example.com",
        password_hash="unused",
        status="Active",
        is_verified=True,
        customer_profile=models.CustomerProfile(
            customer_profile_id=uuid4(),
            workflow_status="PLATFORM_CUSTOMER",
            account_status="ACTIVE",
            all_features=True,
        ),
    )
    other_customer = models.User(
        user_id=uuid4(),
        role=customer_role,
        full_name="Other Customer",
        username="other",
        email="other@example.com",
        password_hash="unused",
        status="Active",
        is_verified=True,
        customer_profile=models.CustomerProfile(
            customer_profile_id=uuid4(),
            workflow_status="PLATFORM_CUSTOMER",
            account_status="ACTIVE",
            all_features=True,
        ),
    )
    db.add_all([owner, customer, other_customer])
    db.commit()
    data = {
        "owner_id": owner.user_id,
        "customer_id": customer.user_id,
        "profile_id": customer.customer_profile.customer_profile_id,
        "other_profile_id": other_customer.customer_profile.customer_profile_id,
        "models": models,
    }
    try:
        yield db, data
    finally:
        db.close()
        engine.dispose()


def _create_plan(db, data, **overrides):
    values = {
        "name": "Standard",
        "description": "Configurable plan",
        "currency": "USD",
        "billing_interval": "monthly",
        "price": Decimal("12.50"),
        "pricing_basis": "fixed",
        "included_camera_count": 3,
        "max_camera_count": 3,
        "max_device_count": 2,
        "feature_keys": ["dashboard", "cameras"],
        "is_enabled": True,
    }
    values.update(overrides)
    return authority.create_plan(db, values, data["owner_id"])


def _submit_and_approve(db, data, subscription):
    payment = authority.submit_payment(
        db,
        subscription.subscription_id,
        data["profile_id"],
        data["customer_id"],
        external_reference="BANK-TRANSFER-001",
        amount=Decimal(subscription.price_snapshot),
        customer_note="Transfer reference only",
    )
    return authority.decide_payment(
        db,
        payment.payment_id,
        data["owner_id"],
        approve=True,
        decision_note="Transfer confirmed",
    )


def test_plan_price_quota_and_feature_snapshot_are_configurable(license_db):
    db, data = license_db
    plan = _create_plan(
        db,
        data,
        price=Decimal("4.25"),
        pricing_basis="per_camera",
        max_camera_count=4,
        max_device_count=7,
    )

    subscription = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )

    assert subscription.price_snapshot == Decimal("17.00")
    assert subscription.max_camera_count == 4
    assert subscription.max_device_count == 7
    assert subscription.feature_keys == ["cameras", "dashboard"]
    assert subscription.status == "pending_payment"

    updated_plan = authority.update_plan(
        db,
        plan.plan_id,
        {"price": Decimal("5.00"), "max_device_count": 8},
        data["owner_id"],
    )
    assert updated_plan.price == Decimal("5.00")
    assert updated_plan.max_device_count == 8
    assert subscription.price_snapshot == Decimal("17.00")

    other_profile = db.get(data["models"].CustomerProfile, data["other_profile_id"])
    other_profile.workflow_status = "UNDER_REVIEW"
    other_profile.account_status = "PENDING"
    db.commit()
    independent = authority.assign_subscription(
        db, data["other_profile_id"], plan.plan_id, data["owner_id"]
    )
    assert independent.status == "pending_payment"
    assert other_profile.workflow_status == "UNDER_REVIEW"
    assert other_profile.account_status == "PENDING"

    updated_plan.is_enabled = False
    db.commit()
    with pytest.raises(authority.LicenseAuthorityError, match="Enabled"):
        authority.assign_subscription(
            db, data["other_profile_id"], plan.plan_id, data["owner_id"]
        )


def test_payment_rejection_is_audited_and_does_not_change_account_lifecycle(license_db):
    db, data = license_db
    plan = _create_plan(db, data)
    subscription = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )
    payment = authority.submit_payment(
        db,
        subscription.subscription_id,
        data["profile_id"],
        data["customer_id"],
        external_reference="EXT-REF",
        amount=Decimal("12.50"),
        customer_note=None,
    )
    rejected, unchanged = authority.decide_payment(
        db,
        payment.payment_id,
        data["owner_id"],
        approve=False,
        decision_note="Unverified external transfer",
    )

    assert rejected.status == "rejected"
    assert unchanged.status == "pending_payment"
    assert db.get(data["models"].CustomerProfile, data["profile_id"]).account_status == "ACTIVE"
    assert db.query(data["models"].SubscriptionEvent).filter_by(
        event_type="payment_rejected"
    ).count() == 1
    assert db.query(data["models"].ActivityLog).filter_by(
        event_type="payment_rejected"
    ).count() == 1


def test_approval_activates_authority_and_restricts_existing_feature_grants(license_db):
    db, data = license_db
    plan = _create_plan(db, data, feature_keys=["dashboard"])
    subscription = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )
    _payment, active = _submit_and_approve(db, data, subscription)
    license_record = db.query(data["models"].CentralLicense).one()

    assert active.status == "active"
    assert active.start_at is not None
    assert active.end_at == active.renewal_at
    assert license_record.status == "active"
    assert license_record.entitlement_version >= 1
    assert license_record.max_camera_count == 3
    assert license_record.max_device_count == 2
    assert authority.central_camera_quota(db, data["profile_id"]) == 3
    assert authority.central_device_quota(db, data["profile_id"]) == 2
    profile = db.get(data["models"].CustomerProfile, data["profile_id"])
    profile.all_features = False
    db.add(
        data["models"].CustomerFeaturePermission(
            customer_profile_id=data["profile_id"],
            feature_key="dashboard",
            is_allowed=True,
        )
    )
    db.add(
        data["models"].CustomerFeaturePermission(
            customer_profile_id=data["profile_id"],
            feature_key="alerts",
            is_allowed=True,
        )
    )
    db.commit()
    assert has_customer_feature(
        db, str(data["customer_id"]), "Admin", "dashboard"
    )
    assert not has_customer_feature(
        db, str(data["customer_id"]), "Admin", "cameras"
    )
    assert not has_customer_feature(
        db, str(data["customer_id"]), "Admin", "alerts"
    )


def test_renewal_creates_history_and_never_leaves_two_active_records(license_db):
    db, data = license_db
    plan = _create_plan(db, data)
    first = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )
    _submit_and_approve(db, data, first)

    renewal = authority.renew_subscription(
        db, first.subscription_id, data["owner_id"]
    )
    assert renewal.status == "pending_payment"
    assert renewal.supersedes_subscription_id == first.subscription_id
    assert (
        db.query(data["models"].CustomerSubscription)
        .filter_by(customer_profile_id=data["profile_id"], status="active")
        .count()
        == 1
    )

    _submit_and_approve(db, data, renewal)

    assert db.get(data["models"].CustomerSubscription, first.subscription_id).status == "expired"
    assert db.get(data["models"].CustomerSubscription, renewal.subscription_id).status == "active"
    assert (
        db.query(data["models"].CustomerSubscription)
        .filter_by(customer_profile_id=data["profile_id"], status="active")
        .count()
        == 1
    )
    assert db.query(data["models"].SubscriptionEvent).filter_by(
        event_type="renewal_created"
    ).count() == 1


def test_customer_cannot_submit_payment_for_another_customers_subscription(license_db):
    db, data = license_db
    plan = _create_plan(db, data)
    subscription = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )

    with pytest.raises(authority.LicenseAuthorityError, match="not found"):
        authority.submit_payment(
            db,
            subscription.subscription_id,
            data["other_profile_id"],
            data["customer_id"],
            external_reference="OTHER-CUSTOMER",
            amount=Decimal("12.50"),
            customer_note=None,
        )


def test_lifecycle_status_changes_revoke_or_suspend_the_central_license(license_db):
    db, data = license_db
    plan = _create_plan(db, data)
    subscription = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )
    _submit_and_approve(db, data, subscription)

    suspended = authority.update_subscription_status(
        db, subscription.subscription_id, data["owner_id"], "suspended", "review"
    )
    license_record = db.query(data["models"].CentralLicense).one()
    assert suspended.status == "suspended"
    assert license_record.status == "suspended"
    with pytest.raises(authority.LicenseAuthorityError, match="Invalid"):
        authority.update_subscription_status(
            db, subscription.subscription_id, data["owner_id"], "active", None
        )

    authority.update_subscription_status(
        db, subscription.subscription_id, data["owner_id"], "cancelled", "closed"
    )
    assert license_record.status == "revoked"


def test_due_subscription_is_marked_expired_and_entitlement_is_removed(license_db):
    db, data = license_db
    plan = _create_plan(db, data)
    subscription = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )
    _submit_and_approve(db, data, subscription)
    subscription.end_at = authority._now()
    db.commit()

    history = authority.subscription_for_profile(db, data["profile_id"])

    assert history[0].status == "expired"
    assert db.query(data["models"].CentralLicense).one().status == "expired"
    assert authority.central_feature_keys(db, data["profile_id"]) == set()


def test_owner_authorization_and_customer_portal_subscription_isolation(license_db):
    db, data = license_db
    plan = _create_plan(db, data)
    own_subscription = authority.assign_subscription(
        db, data["profile_id"], plan.plan_id, data["owner_id"]
    )
    other_subscription = authority.assign_subscription(
        db, data["other_profile_id"], plan.plan_id, data["owner_id"]
    )
    engine = db.get_bind()
    app = FastAPI()
    app.include_router(owner_api.router, prefix="/api/v1")
    app.include_router(portal_api.router, prefix="/api/v1")
    current_identity = {
        "role": "Admin",
        "_user": db.get(data["models"].User, data["customer_id"]),
    }

    def override_identity():
        return current_identity

    def override_db():
        with Session(engine) as request_db:
            request_db.info["aeroguard_runtime_profile"] = "central"
            request_db.info["aeroguard_models"] = data["models"]
            yield request_db

    app.dependency_overrides[get_authenticated_user] = override_identity
    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        assert client.get("/api/v1/owner/subscriptions/plans").status_code == 403

        current_identity.update(
            role="Owner",
            _user=db.get(data["models"].User, data["owner_id"]),
        )
        assert client.get("/api/v1/owner/subscriptions/plans").status_code == 200

        current_identity.update(
            role="Admin",
            _user=db.get(data["models"].User, data["customer_id"]),
        )
        account_response = client.get("/api/v1/portal/account")
        assert account_response.status_code == 200
        account = account_response.json()
        assert [item["subscription_id"] for item in account["subscriptions"]] == [
            str(own_subscription.subscription_id)
        ]
        assert str(other_subscription.subscription_id) not in str(account)

        accepted = client.post(
            f"/api/v1/portal/subscriptions/{own_subscription.subscription_id}/payments",
            json={
                "external_reference": "CUSTOMER-OWN-REFERENCE",
                "amount": 12.5,
            },
        )
        assert accepted.status_code == 201
        denied = client.post(
            f"/api/v1/portal/subscriptions/{other_subscription.subscription_id}/payments",
            json={
                "external_reference": "CROSS-CUSTOMER-REFERENCE",
                "amount": 12.5,
            },
        )
        assert denied.status_code == 404
    app.dependency_overrides.clear()
