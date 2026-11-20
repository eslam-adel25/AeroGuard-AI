import base64
import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1 import desktop as desktop_api
from app.models.central import CentralBase
from app.models.local import LocalBase
from app.models.runtime_models import models_for_profile
from app.services import desktop_authority
from app.services import license_authority
from app.services import license_signing
from app.services.dpop import DpopProofError, verify_dpop_proof
from app.api.v1 import auth as auth_api
from app.core.auth_middleware import get_authenticated_user, load_user_from_token
from app.main import create_central_app, create_local_app


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _public_jwk(private_key):
    numbers = private_key.public_key().public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "x": _b64url(numbers.x.to_bytes(32, "big")),
        "y": _b64url(numbers.y.to_bytes(32, "big")),
    }


def _dpop_proof(private_key, jwk, method, url, *, access_token=None, jti=None):
    protected = _b64url(
        json.dumps(
            {"typ": "dpop+jwt", "alg": "ES256", "jwk": jwk},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    claims = {
        "jti": jti or uuid4().hex,
        "htm": method.upper(),
        "htu": url,
        "iat": int(datetime.now(timezone.utc).timestamp()),
    }
    if access_token is not None:
        claims["ath"] = _b64url(
            hashlib.sha256(access_token.encode("ascii")).digest()
        )
    payload = _b64url(
        json.dumps(claims, separators=(",", ":")).encode("utf-8")
    )
    message = f"{protected}.{payload}".encode("ascii")
    der_signature = private_key.sign(message, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_signature)
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{protected}.{payload}.{_b64url(signature)}"


class _MemorySigningKeyProvider:
    def __init__(self):
        self.keys = {}

    def store_private_key(self, kid, private_key):
        reference = f"memory:{kid}"
        self.keys[reference] = private_key
        return reference

    def load_private_key(self, reference):
        return self.keys[reference]


@pytest.fixture
def desktop_db(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv(
        "AEROGUARD_DEV_CENTRAL_ORIGIN", "http://127.0.0.1:8000"
    )
    monkeypatch.setenv("SECRET_KEY", "desktop-test-secret-that-is-long-enough")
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
        username="desktop-owner",
        email="desktop-owner@example.com",
        password_hash="unused",
        status="Active",
        is_verified=True,
    )
    customer = models.User(
        user_id=uuid4(),
        role=customer_role,
        full_name="Customer",
        username="desktop-customer",
        email="desktop-customer@example.com",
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
        username="desktop-other",
        email="desktop-other@example.com",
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

    plan = license_authority.create_plan(
        db,
        {
            "name": f"Desktop plan {uuid4().hex[:8]}",
            "description": None,
            "currency": "USD",
            "billing_interval": "monthly",
            "price": Decimal("12.50"),
            "pricing_basis": "fixed",
            "included_camera_count": 4,
            "max_camera_count": 4,
            "max_device_count": 1,
            "feature_keys": ["dashboard", "cameras"],
            "is_enabled": True,
        },
        owner.user_id,
    )
    subscription = license_authority.assign_subscription(
        db,
        customer.customer_profile.customer_profile_id,
        plan.plan_id,
        owner.user_id,
    )
    payment = license_authority.submit_payment(
        db,
        subscription.subscription_id,
        customer.customer_profile.customer_profile_id,
        customer.user_id,
        external_reference="TEST-DESKTOP-TRANSFER",
        amount=Decimal(subscription.price_snapshot),
        customer_note=None,
    )
    license_authority.decide_payment(
        db,
        payment.payment_id,
        owner.user_id,
        approve=True,
        decision_note="Test payment approved",
    )
    values = {
        "models": models,
        "owner": owner,
        "customer": customer,
        "profile_id": customer.customer_profile.customer_profile_id,
        "other_customer": other_customer,
        "other_profile_id": other_customer.customer_profile.customer_profile_id,
    }
    try:
        yield db, values
    finally:
        db.close()
        engine.dispose()


def test_dpop_proof_checks_signature_binding_and_replay(desktop_db):
    db, _ = desktop_db
    private_key = ec.generate_private_key(ec.SECP256R1())
    jwk = _public_jwk(private_key)
    url = "http://central.example.test/api/v1/oauth/token"
    token = "desktop-access-token"
    proof = _dpop_proof(
        private_key,
        jwk,
        "POST",
        url,
        access_token=token,
        jti="unique-proof-identifier",
    )
    thumbprint, claims = verify_dpop_proof(
        db,
        proof,
        method="POST",
        url=url,
        access_token=token,
    )
    assert thumbprint
    assert claims["htu"] == url
    with pytest.raises(DpopProofError, match="dpop_proof_replayed"):
        verify_dpop_proof(
            db,
            proof,
            method="POST",
            url=url,
            access_token=token,
        )
    with pytest.raises(DpopProofError, match="dpop_htu_mismatch"):
        verify_dpop_proof(
            db,
            _dpop_proof(private_key, jwk, "POST", url),
            method="POST",
            url=f"{url}/different",
        )
    with pytest.raises(DpopProofError, match="invalid_dpop_htu"):
        verify_dpop_proof(
            db,
            _dpop_proof(private_key, jwk, "POST", f"{url}?forbidden=1"),
            method="POST",
            url=url,
        )


def test_development_central_origin_is_loopback_only(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv(
        "AEROGUARD_DEV_CENTRAL_ORIGIN", "http://127.0.0.1:8000"
    )
    monkeypatch.setenv(
        "AEROGUARD_CENTRAL_ORIGIN", "https://central.example.test"
    )

    assert desktop_authority.central_origin() == "http://127.0.0.1:8000"

    monkeypatch.setenv(
        "AEROGUARD_DEV_CENTRAL_ORIGIN", "http://central.example.test:8000"
    )
    with pytest.raises(desktop_authority.DesktopAuthError) as error:
        desktop_authority.central_origin()
    assert error.value.code == "CENTRAL_ORIGIN_NOT_CONFIGURED"

    monkeypatch.setenv(
        "AEROGUARD_DEV_CENTRAL_ORIGIN", "http://[invalid"
    )
    with pytest.raises(desktop_authority.DesktopAuthError) as error:
        desktop_authority.central_origin()
    assert error.value.code == "CENTRAL_ORIGIN_NOT_CONFIGURED"

    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(desktop_authority.DesktopAuthError) as error:
        desktop_authority.central_origin()
    assert error.value.code == "CENTRAL_ORIGIN_NOT_CONFIGURED"


def test_oauth_pkce_device_registration_ticket_exchange_refresh_and_revocation(
    desktop_db, monkeypatch
):
    db, values = desktop_db
    models = values["models"]
    customer = values["customer"]
    profile_id = values["profile_id"]
    signing_provider = _MemorySigningKeyProvider()
    monkeypatch.setattr(
        license_signing,
        "ProtectedFileKeyProvider",
        lambda: signing_provider,
    )
    license_signing.rotate_signing_key(
        db,
        values["owner"].user_id,
        reason="Test Desktop identity signing",
        provider=signing_provider,
    )
    private_key = ec.generate_private_key(ec.SECP256R1())
    jwk = _public_jwk(private_key)
    verifier = _b64url(b"v" * 48)
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    state = _b64url(b"s" * 32)
    redirect_uri = "http://127.0.0.1:43129/oauth/callback"

    callback = desktop_authority.authorize_desktop(
        db,
        customer,
        client_id=desktop_authority.DESKTOP_CLIENT_ID,
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=challenge,
        code_challenge_method="S256",
        device_public_jwk=jwk,
        display_name="Test Windows",
        platform="Windows",
        app_version="1.0.0",
    )
    callback_query = parse_qs(urlsplit(callback).query)
    code = callback_query["code"][0]
    assert callback_query["state"] == [state]
    assert callback_query["iss"] == ["http://127.0.0.1:8000"]
    assert any(
        event.event_type == "desktop_authorization_requested"
        for event in desktop_authority.device_audit_events(db, profile_id)
    )

    token_url = "http://127.0.0.1:8000/api/v1/oauth/token"
    tokens = desktop_authority.exchange_authorization_code(
        db,
        client_id=desktop_authority.DESKTOP_CLIENT_ID,
        code=code,
        redirect_uri=redirect_uri,
        code_verifier=verifier,
        state=state,
        proof=_dpop_proof(private_key, jwk, "POST", token_url),
    )
    device_id = tokens["device"]["device_id"]
    assert tokens["token_type"] == "DPoP"
    assert tokens["expires_in"] == 600
    with pytest.raises(HTTPException) as desktop_scope:
        load_user_from_token(tokens["access_token"], db)
    assert desktop_scope.value.status_code == 403

    ticket_url = "http://127.0.0.1:8000/api/v1/oauth/local-ticket"
    ticket = desktop_authority.create_local_exchange_ticket(
        db,
        access_token=tokens["access_token"],
        proof=_dpop_proof(
            private_key,
            jwk,
            "POST",
            ticket_url,
            access_token=tokens["access_token"],
        ),
        device_id=device_id,
    )
    local_exchange_url = "http://127.0.0.1:8000/api/v1/oauth/local-exchange"
    result = desktop_authority.consume_local_exchange_ticket(
        db,
        ticket=ticket["ticket"],
        proof=_dpop_proof(private_key, jwk, "POST", local_exchange_url),
    )
    assertion = license_signing.verify_local_identity_assertion(
        result["assertion"],
        license_signing.signing_key_jwks(db),
    )
    assert assertion["sub"] == str(customer.user_id)
    assert assertion["customer_profile_id"] == str(profile_id)
    assert assertion["device_id"] == device_id
    with pytest.raises(desktop_authority.DesktopAuthError, match="already used"):
        desktop_authority.consume_local_exchange_ticket(
            db,
            ticket=ticket["ticket"],
            proof=_dpop_proof(private_key, jwk, "POST", local_exchange_url),
        )

    refreshed = desktop_authority.rotate_desktop_refresh_token(
        db,
        client_id=desktop_authority.DESKTOP_CLIENT_ID,
        refresh_token=tokens["refresh_token"],
        proof=_dpop_proof(
            private_key,
            jwk,
            "POST",
            "http://127.0.0.1:8000/api/v1/oauth/refresh",
        ),
    )
    assert refreshed["refresh_token"] != tokens["refresh_token"]
    with pytest.raises(desktop_authority.DesktopAuthError, match="reuse"):
        desktop_authority.rotate_desktop_refresh_token(
            db,
            client_id=desktop_authority.DESKTOP_CLIENT_ID,
            refresh_token=tokens["refresh_token"],
            proof=_dpop_proof(
                private_key,
                jwk,
                "POST",
                "http://127.0.0.1:8000/api/v1/oauth/refresh",
            ),
        )
    assert (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token_family_id.is_not(None))
        .filter(models.RefreshToken.revoked.is_(False))
        .count()
        == 0
    )

    with pytest.raises(desktop_authority.DesktopAuthError) as quota_error:
        second_private_key = ec.generate_private_key(ec.SECP256R1())
        second_jwk = _public_jwk(second_private_key)
        desktop_authority.authorize_desktop(
            db,
            customer,
            client_id=desktop_authority.DESKTOP_CLIENT_ID,
            redirect_uri=redirect_uri,
            state=_b64url(b"t" * 32),
            code_challenge=challenge,
            code_challenge_method="S256",
            device_public_jwk=second_jwk,
            display_name="Second Windows",
            platform="Windows",
            app_version="1.0.0",
        )
    assert quota_error.value.code == "DEVICE_LIMIT_REACHED"
    assert db.query(models.CentralDevice).filter_by(customer_profile_id=profile_id).count() == 1


def test_customer_device_apis_are_tenant_scoped_and_owner_can_review(desktop_db):
    db, values = desktop_db
    models = values["models"]
    customer = values["customer"]
    other_customer = values["other_customer"]
    owner = values["owner"]
    device = models.CentralDevice(
        device_id=uuid4(),
        customer_profile_id=values["profile_id"],
        user_id=customer.user_id,
        public_jwk={"kty": "EC", "crv": "P-256", "x": "x", "y": "y"},
        thumbprint="test-thumbprint",
        display_name="Customer desktop",
        platform="Windows",
        app_version="1.0.0",
        status="active",
    )
    db.add(device)
    db.commit()

    customer_response = desktop_api.list_customer_devices(
        {"_user": customer, "role": "Admin"}, db
    )
    assert customer_response.active_device_count == 1
    assert [item.device_id for item in customer_response.items] == [device.device_id]

    other_response = desktop_api.list_customer_devices(
        {"_user": other_customer, "role": "Admin"}, db
    )
    assert other_response.items == []
    assert other_response.active_device_count == 0

    with pytest.raises(HTTPException) as not_owner:
        desktop_api.deactivate_customer_device(
            device.device_id,
            desktop_api.DeviceRevocationRequest(reason="Cross tenant attempt"),
            {"_user": other_customer, "role": "Admin"},
            db,
        )
    assert getattr(not_owner.value, "status_code", None) == 404

    owner_response = desktop_api.list_owner_customer_devices(
        values["profile_id"], {"_user": owner, "role": "Owner"}, db
    )
    assert owner_response.active_device_count == 1
    assert len(owner_response.items) == 1
    revoked = desktop_api.revoke_owner_device(
        device.device_id,
        desktop_api.DeviceRevocationRequest(reason="Owner security review"),
        {"_user": owner, "role": "Owner"},
        db,
    )
    assert revoked.status == "revoked"


def test_local_runtime_consumes_central_identity_assertion_into_local_session(
    monkeypatch,
):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    LocalBase.metadata.create_all(engine)
    user_id = uuid4()
    profile_id = uuid4()
    assertion_id = uuid4()
    monkeypatch.setattr(
        auth_api,
        "exchange_local_ticket",
        lambda ticket, proof: {
            "sub": str(user_id),
            "customer_profile_id": str(profile_id),
            "device_id": str(uuid4()),
            "device_thumbprint": "A" * 43,
            "jti": str(assertion_id),
            "role": "Admin",
            "iat": int(datetime.now(timezone.utc).timestamp()),
        },
    )
    app = create_local_app(database_engine=engine, start_local_runtime=False)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/auth/desktop/exchange",
                json={"ticket": "c" * 40, "proof": "p" * 100},
            )
            assert response.status_code == 201
            result = response.json()
            assert result["user"]["user_id"] == str(user_id)
            assert result["user"]["customer_profile_id"] == str(profile_id)
            assert result["user"]["is_owner"] is False

            auth_response = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {result['access_token']}"},
            )
            assert auth_response.status_code == 200
            assert auth_response.json()["user_id"] == str(user_id)

            replay = client.post(
                "/api/v1/auth/desktop/exchange",
                json={"ticket": "r" * 40, "proof": "p" * 100},
            )
            assert replay.status_code == 409

            logout = client.post(
                "/api/v1/auth/logout",
                headers={"Authorization": f"Bearer {result['access_token']}"},
            )
            assert logout.status_code == 200
            assert client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {result['access_token']}"},
            ).status_code == 401
            assert client.get("/openapi.json").status_code == 200
    finally:
        engine.dispose()


def test_desktop_device_api_owner_authorization_and_customer_isolation(desktop_db):
    db, values = desktop_db
    models = values["models"]
    customer = values["customer"]
    other_customer = values["other_customer"]
    owner = values["owner"]
    device = models.CentralDevice(
        device_id=uuid4(),
        customer_profile_id=values["profile_id"],
        user_id=customer.user_id,
        public_jwk={"kty": "EC", "crv": "P-256", "x": "x", "y": "y"},
        thumbprint="api-test-thumbprint",
        display_name="API desktop",
        platform="Windows",
        app_version="1.0.0",
        status="active",
    )
    db.add(device)
    db.commit()

    identity = {"_user": customer, "role": "Admin"}
    app = create_central_app(database_engine=db.get_bind())
    app.dependency_overrides[get_authenticated_user] = lambda: identity
    try:
        with TestClient(app) as client:
            own_devices = client.get("/api/v1/devices/me")
            assert own_devices.status_code == 200
            assert [item["device_id"] for item in own_devices.json()["items"]] == [
                str(device.device_id)
            ]
            assert client.get(
                f"/api/v1/owner/customers/{values['profile_id']}/devices"
            ).status_code == 403

            identity.update(_user=other_customer, role="Admin")
            other_devices = client.get("/api/v1/devices/me")
            assert other_devices.status_code == 200
            assert other_devices.json()["items"] == []
            cross_tenant_revoke = client.request(
                "DELETE",
                f"/api/v1/devices/me/{device.device_id}",
                json={"reason": "Cross tenant attempt"},
            )
            assert cross_tenant_revoke.status_code == 404

            identity.update(_user=owner, role="Owner")
            owner_devices = client.get(
                f"/api/v1/owner/customers/{values['profile_id']}/devices"
            )
            assert owner_devices.status_code == 200
            assert owner_devices.json()["active_device_count"] == 1
            assert len(owner_devices.json()["items"]) == 1
    finally:
        app.dependency_overrides.clear()
