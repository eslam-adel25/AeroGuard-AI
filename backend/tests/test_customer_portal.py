from datetime import datetime
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1 import portal
from app.core.security import create_access_token
from app.database.session import Base, get_db
from app.models.models import CustomerFeaturePermission, CustomerProfile, Role, User
from app.models.runtime_models import models_for_profile


@pytest.fixture
def portal_api():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        customer_role = Role(role_name="Admin")
        owner_role = Role(role_name="Owner")
        db.add_all([customer_role, owner_role])
        db.flush()
        customer = User(
            full_name="Portal Customer",
            username="portal_customer",
            email="portal@example.com",
            password_hash="not-returned",
            role=customer_role,
            status="Pending",
            is_verified=False,
            customer_profile=CustomerProfile(
                workflow_status="AWAITING_EMAIL_VERIFICATION",
                account_status="PENDING",
                owner_notes="Private review note",
            ),
        )
        other_customer = User(
            full_name="Other Customer",
            username="other_customer",
            email="other@example.com",
            password_hash="also-not-returned",
            role=customer_role,
            status="Active",
            is_verified=True,
            customer_profile=CustomerProfile(
                workflow_status="PLATFORM_CUSTOMER",
                account_status="ACTIVE",
                owner_notes="Another private note",
            ),
        )
        owner = User(
            full_name="Platform Owner",
            username="platform_owner",
            email="owner@example.com",
            password_hash="owner-secret",
            role=owner_role,
            status="Active",
            is_verified=True,
        )
        db.add_all([customer, other_customer, owner])
        db.commit()
        customer_id = str(customer.user_id)
        other_customer_id = str(other_customer.user_id)
        owner_id = str(owner.user_id)
        customer_profile_id = str(customer.customer_profile.customer_profile_id)
        other_profile_id = str(other_customer.customer_profile.customer_profile_id)

    app = FastAPI()
    app.include_router(portal.router, prefix="/api/v1")

    def override_get_db():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db

    def headers(user_id: str) -> dict[str, str]:
        token = create_access_token({"user_id": user_id})
        return {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        yield {
            "client": client,
            "engine": engine,
            "headers": headers,
            "customer_id": customer_id,
            "other_customer_id": other_customer_id,
            "owner_id": owner_id,
            "customer_profile_id": customer_profile_id,
            "other_profile_id": other_profile_id,
        }
    app.dependency_overrides.clear()
    engine.dispose()


def test_portal_onboarding_returns_only_authenticated_customers_own_summary(portal_api):
    response = portal_api["client"].get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["customer_profile_id"] == portal_api["customer_profile_id"]
    assert body["full_name"] == "Portal Customer"
    assert body["username"] == "portal_customer"
    assert body["email"] == "portal@example.com"
    assert body["is_verified"] is False
    assert body["workflow_status"] == "AWAITING_EMAIL_VERIFICATION"
    assert body["account_status"] == "PENDING"
    assert body["next_action"] == "VERIFY_EMAIL"
    assert body["feature_permissions"]
    assert all(
        permission["assignment_status"] == "unassigned"
        for permission in body["feature_permissions"]
    )
    assert portal_api["other_profile_id"] not in str(body)
    assert "owner_notes" not in body
    assert "password_hash" not in body
    assert "password" not in body


def test_portal_onboarding_ignores_arbitrary_profile_ids(portal_api):
    response = portal_api["client"].get(
        f"/api/v1/portal/onboarding?customer_profile_id={portal_api['other_profile_id']}",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )

    assert response.status_code == 200
    assert response.json()["customer_profile_id"] == portal_api["customer_profile_id"]
    assert response.json()["full_name"] == "Portal Customer"
    assert portal_api["other_profile_id"] not in str(response.json())


def test_portal_onboarding_handles_missing_profile_without_creating_one(portal_api):
    with Session(portal_api["engine"]) as db:
        role = db.query(Role).filter(Role.role_name == "Admin").one()
        user = User(
            full_name="Unconfigured Customer",
            username="unconfigured",
            email="unconfigured@example.com",
            password_hash="not-returned",
            role=role,
            status="Pending",
            is_verified=False,
        )
        db.add(user)
        db.commit()
        user_id = str(user.user_id)

    response = portal_api["client"].get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](user_id),
    )

    assert response.status_code == 404
    with Session(portal_api["engine"]) as db:
        assert db.query(CustomerProfile).filter(CustomerProfile.user_id == user_id).count() == 0


def test_portal_onboarding_returns_actual_feature_assignments(portal_api):
    with Session(portal_api["engine"]) as db:
        profile = db.get(CustomerProfile, portal_api["customer_profile_id"])
        db.add_all(
            [
                CustomerFeaturePermission(
                    customer_profile_id=profile.customer_profile_id,
                    feature_key="cameras",
                    is_allowed=True,
                ),
                CustomerFeaturePermission(
                    customer_profile_id=profile.customer_profile_id,
                    feature_key="alerts",
                    is_allowed=False,
                ),
            ]
        )
        db.commit()

    response = portal_api["client"].get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )

    assert response.status_code == 200
    permissions = {
        permission["feature_key"]: permission
        for permission in response.json()["feature_permissions"]
    }
    assert permissions["cameras"]["assignment_status"] == "assigned"
    assert permissions["alerts"]["assignment_status"] == "disabled"
    assert permissions["dashboard"]["assignment_status"] == "unassigned"
    assert permissions["dashboard"]["availability_status"] == "available"


def test_portal_onboarding_distinguishes_license_unavailability(
    portal_api, monkeypatch
):
    monkeypatch.setattr(
        portal.license_authority,
        "central_licensed_feature_keys",
        lambda _db, _profile_id: {"cameras"},
    )
    with Session(portal_api["engine"]) as db:
        db.info["aeroguard_runtime_profile"] = "central"
        db.info["aeroguard_models"] = models_for_profile("legacy")
        profile = db.get(CustomerProfile, portal_api["customer_profile_id"])
        permissions = portal._portal_feature_permissions(db, profile)

    by_key = {permission.feature_key: permission for permission in permissions}
    assert by_key["cameras"].availability_status == "available"
    assert by_key["dashboard"].availability_status == "unavailable"
    assert by_key["dashboard"].assignment_status == "unassigned"


def test_verified_pending_customer_is_waiting_for_owner_activation(portal_api):
    with Session(portal_api["engine"]) as db:
        user = db.get(User, portal_api["customer_id"])
        user.is_verified = True
        user.customer_profile.workflow_status = "UNREAD"
        user.customer_profile.account_status = "PENDING"
        db.commit()

    response = portal_api["client"].get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )

    assert response.status_code == 200
    assert response.json()["is_verified"] is True
    assert response.json()["next_action"] == "WAIT_FOR_OWNER"


def test_portal_onboarding_reports_inactive_and_rejected_states(portal_api):
    with Session(portal_api["engine"]) as db:
        user = db.get(User, portal_api["customer_id"])
        user.is_verified = True
        user.customer_profile.account_status = "INACTIVE"
        user.customer_profile.workflow_status = "PLATFORM_CUSTOMER"
        db.commit()

    inactive = portal_api["client"].get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )
    assert inactive.status_code == 200
    assert inactive.json()["next_action"] == "CONTACT_SUPPORT"
    assert inactive.json()["account_status"] == "INACTIVE"

    with Session(portal_api["engine"]) as db:
        user = db.get(User, portal_api["customer_id"])
        user.customer_profile.workflow_status = "REJECTED"
        user.customer_profile.account_status = "PENDING"
        user.customer_profile.rejection_message = "Please contact support."
        user.customer_profile.rejected_at = datetime(2026, 1, 1)
        user.customer_profile.rejected_by_user_id = portal_api["owner_id"]
        db.commit()

    rejected = portal_api["client"].get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )
    assert rejected.status_code == 200
    assert rejected.json()["workflow_status"] == "REJECTED"
    assert rejected.json()["rejection_message"] == "Please contact support."
    assert rejected.json()["next_action"] == "CONTACT_SUPPORT"
    assert "owner_notes" not in rejected.json()


def test_portal_account_resolves_the_requesting_tenant(portal_api):
    response = portal_api["client"].get(
        "/api/v1/portal/account",
        headers=portal_api["headers"](portal_api["other_customer_id"]),
    )
    assert response.status_code == 200
    assert response.json()["customer_profile_id"] == portal_api["other_profile_id"]
    assert response.json()["full_name"] == "Other Customer"
    assert response.json()["email"] == "other@example.com"


@pytest.mark.parametrize(
    ("workflow_status", "account_status", "user_status"),
    [
        ("PLATFORM_CUSTOMER", "ACTIVE", "Active"),
        ("PLATFORM_CUSTOMER", "INACTIVE", "Inactive"),
    ],
)
def test_portal_account_reports_current_persisted_status(
    portal_api, workflow_status, account_status, user_status
):
    with Session(portal_api["engine"]) as db:
        user = db.get(User, portal_api["customer_id"])
        profile = user.customer_profile
        profile.workflow_status = workflow_status
        profile.account_status = account_status
        user.status = user_status
        user.is_verified = True
        db.commit()

    response = portal_api["client"].get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )
    assert response.status_code == 200
    assert response.json()["workflow_status"] == workflow_status
    assert response.json()["account_status"] == account_status
    assert response.json()["is_verified"] is True
    assert response.json()["next_action"] == (
        "CONTACT_SUPPORT" if account_status == "INACTIVE" else "OPEN_PORTAL"
    )


def test_portal_account_requires_authentication_and_rejects_owner(portal_api):
    client = portal_api["client"]
    assert client.get("/api/v1/portal/account").status_code == 401
    assert client.get("/api/v1/portal/onboarding").status_code == 401
    owner_response = client.get(
        "/api/v1/portal/account",
        headers=portal_api["headers"](portal_api["owner_id"]),
    )
    assert owner_response.status_code == 403
    assert client.get(
        "/api/v1/portal/onboarding",
        headers=portal_api["headers"](portal_api["owner_id"]),
    ).status_code == 403


def test_pending_customer_cannot_access_active_account_endpoint(portal_api):
    response = portal_api["client"].get(
        "/api/v1/portal/account",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )
    assert response.status_code == 403


def test_active_customer_retains_account_access_and_feature_assignments(portal_api):
    response = portal_api["client"].get(
        "/api/v1/portal/account",
        headers=portal_api["headers"](portal_api["other_customer_id"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["customer_profile_id"] == portal_api["other_profile_id"]
    assert body["feature_permissions"]
    assert all(
        permission["assignment_status"] == "unassigned"
        for permission in body["feature_permissions"]
    )


def test_early_access_download_requires_customer_auth_and_returns_temporary_link(
    portal_api, monkeypatch
):
    download_url = (
        "https://r2.example.test/object?X-Amz-Signature=temporary-signature"
    )
    monkeypatch.setattr(
        portal,
        "_generate_early_access_download_url",
        lambda: download_url,
    )
    client = portal_api["client"]

    assert client.get("/api/v1/portal/early-access/installer").status_code == 401
    response = client.get(
        "/api/v1/portal/early-access/installer",
        headers=portal_api["headers"](portal_api["owner_id"]),
    )
    assert response.status_code == 403

    response = client.get(
        "/api/v1/portal/early-access/installer",
        headers=portal_api["headers"](portal_api["other_customer_id"]),
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "download_url": download_url,
        "expires_in_seconds": 300,
        "version": "1.0.0",
        "channel": "Early Access",
        "platform": "Windows x64",
        "size_bytes": 417895681,
        "sha256": (
            "E9F10D041D3C8300379D13D6792E9A3E107AD38280CF72EDA0209DD7A17590D2"
        ),
    }


def test_early_access_download_rejects_inactive_customer(portal_api, monkeypatch):
    with Session(portal_api["engine"]) as db:
        user = db.get(User, portal_api["other_customer_id"])
        user.customer_profile.account_status = "INACTIVE"
        db.commit()

    monkeypatch.setattr(
        portal,
        "_generate_early_access_download_url",
        lambda: pytest.fail("Inactive customers must not receive a download URL"),
    )
    response = portal_api["client"].get(
        "/api/v1/portal/early-access/installer",
        headers=portal_api["headers"](portal_api["other_customer_id"]),
    )

    assert response.status_code == 403


def test_early_access_download_generates_a_short_lived_r2_signature(
    portal_api, monkeypatch
):
    monkeypatch.setenv("AEROGUARD_EARLY_ACCESS_R2_ACCESS_KEY_ID", "test-access-key")
    monkeypatch.setenv(
        "AEROGUARD_EARLY_ACCESS_R2_SECRET_ACCESS_KEY", "test-secret-key"
    )
    response = portal_api["client"].get(
        "/api/v1/portal/early-access/installer",
        headers=portal_api["headers"](portal_api["other_customer_id"]),
    )

    assert response.status_code == 200
    parsed_url = urlparse(response.json()["download_url"])
    query = parse_qs(parsed_url.query)
    assert parsed_url.scheme == "https"
    assert parsed_url.netloc == "c30ebd2c4fff365c23cb35db9bb07cbe.r2.cloudflarestorage.com"
    assert parsed_url.path == (
        "/aeroguard-desktop-releases/"
        "early-access/v1.0.0/AeroGuard-AI-1.0.0-Windows-x64-Setup.exe"
    )
    assert query["X-Amz-Expires"] == ["300"]
    assert len(query["X-Amz-Signature"][0]) == 64
