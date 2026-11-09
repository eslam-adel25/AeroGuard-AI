import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1 import portal
from app.core.security import create_access_token
from app.database.session import Base, get_db
from app.models.models import CustomerProfile, Role, User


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


def test_portal_account_returns_only_authenticated_customers_own_summary(portal_api):
    response = portal_api["client"].get(
        "/api/v1/portal/account",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "customer_profile_id": portal_api["customer_profile_id"],
        "full_name": "Portal Customer",
        "email": "portal@example.com",
        "is_verified": False,
        "workflow_status": "AWAITING_EMAIL_VERIFICATION",
        "account_status": "PENDING",
    }
    assert portal_api["other_profile_id"] not in str(body)
    assert "owner_notes" not in body
    assert "password_hash" not in body
    assert "password" not in body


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
        "/api/v1/portal/account",
        headers=portal_api["headers"](portal_api["customer_id"]),
    )
    assert response.status_code == 200
    assert response.json()["workflow_status"] == workflow_status
    assert response.json()["account_status"] == account_status
    assert response.json()["is_verified"] is True


def test_portal_account_requires_authentication_and_rejects_owner(portal_api):
    client = portal_api["client"]
    assert client.get("/api/v1/portal/account").status_code == 401
    owner_response = client.get(
        "/api/v1/portal/account",
        headers=portal_api["headers"](portal_api["owner_id"]),
    )
    assert owner_response.status_code == 403
