import base64
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.v1 import owner as owner_api
from app.core.auth_middleware import get_authenticated_user
from app.main import create_central_app
from app.models.base import Base as LegacyBase
from app.models.central import CentralBase
from app.models.local import LocalBase
from app.models.runtime_models import models_for_profile
from app.services import license_authority
from app.services import license_signing as signing


class MemoryKeyProvider:
    def __init__(self):
        self.keys = {}

    def store_private_key(self, kid, private_key):
        reference = f"memory:{kid}"
        self.keys[reference] = private_key
        return reference

    def load_private_key(self, provider_reference):
        try:
            return self.keys[provider_reference]
        except KeyError as exc:
            raise signing.SigningKeyError(
                "provider_read_failed",
                "Could not load the Central signing key",
                503,
            ) from exc


@pytest.fixture
def signing_context():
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
    admin_role = models.Role(role_id=uuid4(), role_name="Admin")
    officer_role = models.Role(role_id=uuid4(), role_name="Officer")
    owner = models.User(
        user_id=uuid4(),
        role=owner_role,
        full_name="Platform Owner",
        username="signing-owner",
        email="signing-owner@example.com",
        password_hash="unused",
        status="Active",
        is_verified=True,
    )
    customer = models.User(
        user_id=uuid4(),
        role=admin_role,
        full_name="Customer Admin",
        username="signing-admin",
        email="signing-admin@example.com",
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
    officer = models.User(
        user_id=uuid4(),
        role=officer_role,
        full_name="Customer Officer",
        username="signing-officer",
        email="signing-officer@example.com",
        password_hash="unused",
        status="Active",
        is_verified=True,
    )
    device_id = uuid4()
    device_thumbprint = "A" * 43
    device = models.CentralDevice(
        device_id=device_id,
        customer_profile_id=customer.customer_profile.customer_profile_id,
        user_id=customer.user_id,
        public_jwk={"kty": "OKP", "crv": "Ed25519", "x": "test"},
        thumbprint=device_thumbprint,
        display_name="Test Desktop",
        platform="windows",
        app_version="test",
        status="active",
    )
    db.add_all([owner, customer, officer, device])
    db.commit()
    values = {
        "models": models,
        "owner": owner,
        "customer": customer,
        "officer": officer,
        "profile_id": customer.customer_profile.customer_profile_id,
        "device_id": device_id,
        "device_thumbprint": device_thumbprint,
        "provider": MemoryKeyProvider(),
    }
    try:
        yield db, values
    finally:
        db.close()
        engine.dispose()


def _activate_customer_license(db, values):
    models = values["models"]
    plan = license_authority.create_plan(
        db,
        {
            "name": f"Signing plan {uuid4().hex[:8]}",
            "description": None,
            "currency": "USD",
            "billing_interval": "monthly",
            "price": Decimal("12.50"),
            "pricing_basis": "fixed",
            "included_camera_count": 4,
            "max_camera_count": 4,
            "max_device_count": 2,
            "feature_keys": ["dashboard", "cameras"],
            "is_enabled": True,
        },
        values["owner"].user_id,
    )
    subscription = license_authority.assign_subscription(
        db,
        values["profile_id"],
        plan.plan_id,
        values["owner"].user_id,
    )
    payment = license_authority.submit_payment(
        db,
        subscription.subscription_id,
        values["profile_id"],
        values["customer"].user_id,
        external_reference="TEST-TRANSFER",
        amount=Decimal(subscription.price_snapshot),
        customer_note=None,
    )
    license_authority.decide_payment(
        db,
        payment.payment_id,
        values["owner"].user_id,
        approve=True,
        decision_note="Test payment approved",
    )
    return db.query(models.CentralLicense).one()


def _active_key(db, actor_id, provider):
    return signing.rotate_signing_key(
        db,
        actor_id,
        reason="Test rotation",
        provider=provider,
    )


def _decode_segment(segment):
    return json.loads(
        base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    )


def _make_signed_token(private_key, kid, header, claims):
    encoded_header = signing._b64url_encode(
        json.dumps(header, separators=(",", ":"), sort_keys=True).encode()
    )
    encoded_claims = signing._b64url_encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode()
    )
    message = f"{encoded_header}.{encoded_claims}".encode("ascii")
    signature = signing._b64url_encode(private_key.sign(message))
    return f"{encoded_header}.{encoded_claims}.{signature}"


def _valid_claims(**changes):
    now = int(datetime.now(timezone.utc).timestamp())
    values = {
        "schema_version": signing.LICENSE_SCHEMA_VERSION,
        "iss": signing.LICENSE_ISSUER,
        "aud": signing.LICENSE_AUDIENCE,
        "license_id": str(uuid4()),
        "customer_profile_id": str(uuid4()),
        "subscription_id": str(uuid4()),
        "device_id": str(uuid4()),
        "device_thumbprint": "A" * 43,
        "license_state": "active",
        "subscription_state": "active",
        "iat": now,
        "nbf": now,
        "exp": now + 600,
        "jti": str(uuid4()),
        "camera_quota": 4,
        "device_quota": 2,
        "features": ["dashboard", "cameras"],
        "entitlement_version": 1,
    }
    values.update(changes)
    return values


def test_ed25519_rotation_registers_and_activates_a_self_tested_key(signing_context):
    db, values = signing_context
    key_record = _active_key(db, values["owner"].user_id, values["provider"])

    assert key_record.status == "active"
    assert key_record.algorithm == "EdDSA"
    assert key_record.kid
    assert key_record.provider_reference == f"memory:{key_record.kid}"
    assert key_record.public_jwk["kty"] == "OKP"
    assert key_record.public_jwk["crv"] == "Ed25519"
    assert key_record.public_jwk["alg"] == "EdDSA"
    assert key_record.public_jwk["kid"] == key_record.kid
    assert key_record.thumbprint == signing._thumbprint(key_record.public_jwk)
    assert not {
        "private_key",
        "private_key_pem",
        "private_material",
    } & set(key_record.__table__.columns.keys())
    assert "PRIVATE KEY" not in key_record.provider_reference
    assert db.query(values["models"].ActivityLog).filter(
        values["models"].ActivityLog.event_type.in_(
            (
                "signing_key_generated",
                "signing_key_registered",
                "signing_key_activated",
                "signing_key_rotated",
            )
        )
    ).count() == 4


def test_rotation_retires_old_key_and_preserves_verification(signing_context):
    db, values = signing_context
    first = _active_key(db, values["owner"].user_id, values["provider"])
    claims = signing.LicenseArtifactClaims(**_valid_claims())
    old_token = signing._encode_license_jws(
        claims,
        first.kid,
        values["provider"].load_private_key(first.provider_reference),
    )

    second = _active_key(db, values["owner"].user_id, values["provider"])
    db.refresh(first)
    assert second.status == "active"
    assert first.status == "retired"
    assert second.replaces_key_id == first.signing_key_id
    assert signing.verify_license_artifact(db, old_token).jti == claims.jti
    active_record, _private_key = signing._load_active_key(db, values["provider"])
    assert active_record.kid == second.kid
    assert active_record.kid != first.kid
    assert (
        db.query(values["models"].CentralSigningKey)
        .filter_by(status="active")
        .count()
        == 1
    )
    jwks_kids = {item["kid"] for item in signing.signing_key_jwks(db)["keys"]}
    assert jwks_kids == {first.kid, second.kid}
    signing.revoke_signing_key(
        db,
        first.kid,
        values["owner"].user_id,
        reason="Retired key compromise",
    )
    assert {item["kid"] for item in signing.signing_key_jwks(db)["keys"]} == {
        second.kid
    }
    with pytest.raises(signing.SigningKeyError) as error:
        signing.verify_license_artifact(db, old_token)
    assert error.value.reason == "key_revoked"


def test_registry_constraint_prevents_multiple_active_keys(signing_context):
    db, values = signing_context
    active = _active_key(db, values["owner"].user_id, values["provider"])
    another_key = Ed25519PrivateKey.generate()
    kid = uuid4().hex
    public_jwk = signing._public_jwk(another_key.public_key(), kid)
    reference = values["provider"].store_private_key(kid, another_key)
    duplicate = values["models"].CentralSigningKey(
        signing_key_id=uuid4(),
        kid=kid,
        issuer=signing.LICENSE_ISSUER,
        algorithm="EdDSA",
        public_jwk=public_jwk,
        thumbprint=signing._thumbprint(public_jwk),
        provider_reference=reference,
        status="active",
        created_by_user_id=values["owner"].user_id,
        activated_by_user_id=values["owner"].user_id,
        activated_at=datetime.now(timezone.utc),
    )
    db.add(duplicate)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    assert (
        db.query(values["models"].CentralSigningKey)
        .filter_by(status="active")
        .count()
        == 1
    )
    assert db.get(values["models"].CentralSigningKey, active.signing_key_id)


def test_signing_uses_authoritative_active_entitlements(signing_context):
    db, values = signing_context
    license_record = _activate_customer_license(db, values)
    _active_key(db, values["owner"].user_id, values["provider"])

    token = signing.issue_license_artifact(
        db,
        values["profile_id"],
        device_id=values["device_id"],
        device_thumbprint=values["device_thumbprint"],
        provider=values["provider"],
    )
    claims = signing.verify_license_artifact(db, token)

    assert claims.license_id == license_record.license_id
    assert claims.customer_profile_id == values["profile_id"]
    assert claims.subscription_id == license_record.subscription_id
    assert claims.device_id == values["device_id"]
    assert claims.device_thumbprint == values["device_thumbprint"]
    assert claims.license_state == "active"
    assert claims.subscription_state == "active"
    assert claims.camera_quota == 4
    assert claims.device_quota == 2
    assert claims.features == ["cameras", "dashboard"]
    assert claims.entitlement_version == license_record.entitlement_version
    assert claims.iss == signing.LICENSE_ISSUER
    assert claims.aud == signing.LICENSE_AUDIENCE
    assert claims.exp - claims.iat <= int(signing.DEFAULT_ARTIFACT_TTL.total_seconds())


def test_permission_changes_advance_the_signed_entitlement_version(
    signing_context,
):
    db, values = signing_context
    license_record = _activate_customer_license(db, values)
    _active_key(db, values["owner"].user_id, values["provider"])
    app = create_central_app(database_engine=db.get_bind())
    app.dependency_overrides[owner_api.require_owner] = lambda: {
        "_user": values["owner"],
        "role": "Owner",
    }
    client = TestClient(app)
    try:
        all_features_response = client.patch(
            f"/api/v1/owner/customers/{values['profile_id']}/permissions",
            json={"all_features": False},
        )
        assert all_features_response.status_code == 200
        feature_response = client.patch(
            f"/api/v1/owner/customers/{values['profile_id']}/permissions/dashboard",
            json={"is_allowed": True},
        )
        assert feature_response.status_code == 200
        assert feature_response.json()["feature_keys"] == ["dashboard"]

        token = signing.issue_license_artifact(
            db,
            values["profile_id"],
            device_id=values["device_id"],
            device_thumbprint=values["device_thumbprint"],
            provider=values["provider"],
        )
        claims = signing.verify_license_artifact(db, token)
        db.refresh(license_record)
        assert claims.features == ["dashboard"]
        assert claims.entitlement_version == license_record.entitlement_version == 3
    finally:
        client.close()


def test_signing_refuses_custom_or_inactive_entitlement_input(signing_context):
    db, values = signing_context
    _active_key(db, values["owner"].user_id, values["provider"])
    with pytest.raises(signing.SigningKeyError, match="no active Central license"):
        signing.issue_license_artifact(
            db,
            values["profile_id"],
            device_id=values["device_id"],
            device_thumbprint=values["device_thumbprint"],
            provider=values["provider"],
        )
    with pytest.raises(signing.SigningKeyError, match="Central runtime"):
        signing.signing_key_jwks(
            type("LocalSession", (), {"info": {"aeroguard_runtime_profile": "local"}})()
        )


def test_pending_key_cannot_sign_until_validated_and_activated(signing_context):
    db, values = signing_context
    pending = signing.register_pending_signing_key(
        db,
        values["owner"].user_id,
        reason="Prepare pending key",
        provider=values["provider"],
    )
    kid = pending.kid
    assert pending.status == "pending"

    with pytest.raises(signing.SigningKeyError, match="Exactly one active"):
        signing._load_active_key(db, values["provider"])
    assert signing.signing_key_jwks(db) == {"keys": []}
    activated = signing.activate_pending_signing_key(
        db,
        kid,
        values["owner"].user_id,
        reason="Activate prepared key",
        provider=values["provider"],
    )
    assert activated.status == "active"
    assert signing._load_active_key(db, values["provider"])[0].kid == kid
    assert signing.signing_key_jwks(db)["keys"][0]["kid"] == kid


def test_revocation_is_terminal_audited_and_excluded_from_jwks(signing_context):
    db, values = signing_context
    active = _active_key(db, values["owner"].user_id, values["provider"])
    claims = signing.LicenseArtifactClaims(**_valid_claims())
    token = signing._encode_license_jws(
        claims,
        active.kid,
        values["provider"].load_private_key(active.provider_reference),
    )

    revoked = signing.revoke_signing_key(
        db,
        active.kid,
        values["owner"].user_id,
        reason="Suspected key exposure",
    )
    assert revoked.status == "revoked"
    assert revoked.revoked_at is not None
    assert revoked.revocation_reason == "Suspected key exposure"
    assert signing.signing_key_jwks(db) == {"keys": []}
    with pytest.raises(signing.SigningKeyError, match="key is revoked"):
        signing.verify_license_artifact(db, token)
    with pytest.raises(signing.SigningKeyError, match="already revoked"):
        signing.revoke_signing_key(
            db,
            active.kid,
            values["owner"].user_id,
            reason="Repeat",
        )
    with pytest.raises(signing.SigningKeyError, match="Exactly one active"):
        signing._load_active_key(db, values["provider"])
    audit = (
        db.query(values["models"].ActivityLog)
        .filter_by(event_type="signing_key_revoked")
        .one()
    )
    assert audit.details["kid"] == active.kid
    assert audit.details["reason"] == "Suspected key exposure"


@pytest.mark.parametrize(
    ("header", "reason"),
    [
        ({"alg": "none", "kid": "placeholder", "typ": "JWT"}, "unsupported_algorithm"),
        ({"alg": "HS256", "kid": "placeholder", "typ": "JWT"}, "unsupported_algorithm"),
        ({"alg": "EdDSA", "typ": "JWT"}, "missing_kid"),
    ],
)
def test_verifier_rejects_none_unsupported_algorithms_and_missing_kid(
    signing_context, header, reason
):
    db, values = signing_context
    active = _active_key(db, values["owner"].user_id, values["provider"])
    private_key = values["provider"].load_private_key(active.provider_reference)
    token = _make_signed_token(private_key, active.kid, header, _valid_claims())

    with pytest.raises(signing.SigningKeyError) as error:
        signing.verify_license_artifact(db, token)
    assert error.value.reason == reason


def test_verifier_rejects_malformed_unknown_and_tampered_tokens(signing_context):
    db, values = signing_context
    active = _active_key(db, values["owner"].user_id, values["provider"])
    private_key = values["provider"].load_private_key(active.provider_reference)
    header = {"alg": "EdDSA", "kid": active.kid, "typ": "JWT"}
    token = _make_signed_token(private_key, active.kid, header, _valid_claims())

    with pytest.raises(signing.SigningKeyError) as error:
        signing.verify_license_artifact(db, "not.a.jws.token")
    assert error.value.reason == "malformed_token"

    unknown_header = dict(header, kid=uuid4().hex)
    unknown_token = _make_signed_token(
        private_key,
        active.kid,
        unknown_header,
        _valid_claims(),
    )
    with pytest.raises(signing.SigningKeyError) as error:
        signing.verify_license_artifact(db, unknown_token)
    assert error.value.reason == "unknown_kid"

    segments = token.split(".")
    changed_payload = _decode_segment(segments[1])
    changed_payload["camera_quota"] = 99
    segments[1] = signing._b64url_encode(
        json.dumps(changed_payload, separators=(",", ":"), sort_keys=True).encode()
    )
    with pytest.raises(signing.SigningKeyError) as error:
        signing.verify_license_artifact(db, ".".join(segments))
    assert error.value.reason == "invalid_signature"

    segments = token.split(".")
    signature = bytearray(signing._b64url_decode(segments[2]))
    signature[0] ^= 0x01
    segments[2] = signing._b64url_encode(bytes(signature))
    with pytest.raises(signing.SigningKeyError) as error:
        signing.verify_license_artifact(db, ".".join(segments))
    assert error.value.reason == "invalid_signature"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"iss": "urn:wrong:issuer"}, "invalid_issuer"),
        ({"aud": "urn:wrong:audience"}, "invalid_audience"),
        ({"exp": 1, "iat": 0, "nbf": 0}, "expired_token"),
        (
            {
                "iat": int(datetime.now(timezone.utc).timestamp()) + 600,
                "nbf": int(datetime.now(timezone.utc).timestamp()) + 600,
                "exp": int(datetime.now(timezone.utc).timestamp()) + 900,
            },
            "premature_token",
        ),
        ({"schema_version": signing.LICENSE_SCHEMA_VERSION + 1}, "invalid_claims"),
        ({"camera_quota": -1}, "invalid_claims"),
        ({"features": ["dashboard", "dashboard"]}, "invalid_claims"),
    ],
)
def test_verifier_enforces_issuer_audience_times_and_claim_schema(
    signing_context, changes, reason
):
    db, values = signing_context
    active = _active_key(db, values["owner"].user_id, values["provider"])
    private_key = values["provider"].load_private_key(active.provider_reference)
    token = _make_signed_token(
        private_key,
        active.kid,
        {"alg": "EdDSA", "kid": active.kid, "typ": "JWT"},
        _valid_claims(**changes),
    )

    with pytest.raises(signing.SigningKeyError) as error:
        signing.verify_license_artifact(db, token)
    assert error.value.reason == reason


def test_claim_schema_rejects_unknown_fields_and_boolean_timestamps():
    with pytest.raises(Exception):
        signing.LicenseArtifactClaims(**_valid_claims(extra="forbidden"))
    with pytest.raises(Exception):
        signing.LicenseArtifactClaims(**_valid_claims(iat=True))


def test_provider_pair_mismatch_fails_closed(signing_context):
    db, values = signing_context
    private_key = Ed25519PrivateKey.generate()
    wrong_key = Ed25519PrivateKey.generate()
    kid = uuid4().hex
    public_jwk = signing._public_jwk(private_key.public_key(), kid)
    reference = values["provider"].store_private_key(kid, wrong_key)
    record = values["models"].CentralSigningKey(
        signing_key_id=uuid4(),
        kid=kid,
        issuer=signing.LICENSE_ISSUER,
        algorithm="EdDSA",
        public_jwk=public_jwk,
        thumbprint=signing._thumbprint(public_jwk),
        provider_reference=reference,
        status="active",
        created_by_user_id=values["owner"].user_id,
        activated_by_user_id=values["owner"].user_id,
        activated_at=datetime.now(timezone.utc),
    )
    db.add(record)
    db.commit()

    with pytest.raises(signing.SigningKeyError) as error:
        signing._load_active_key(db, values["provider"])
    assert error.value.reason == "key_pair_mismatch"


def test_inaccessible_private_key_cannot_be_registered_or_activated(signing_context):
    db, values = signing_context

    class InaccessibleProvider:
        def store_private_key(self, kid, private_key):
            return f"missing:{kid}"

        def load_private_key(self, provider_reference):
            raise signing.SigningKeyError(
                "provider_read_failed",
                "Could not load the Central signing key",
                503,
            )

    with pytest.raises(signing.SigningKeyError) as error:
        signing.register_pending_signing_key(
            db,
            values["owner"].user_id,
            reason="Provider failure test",
            provider=InaccessibleProvider(),
        )
    assert error.value.reason == "provider_read_failed"
    assert db.query(values["models"].CentralSigningKey).count() == 0


def test_owner_api_and_jwks_never_expose_provider_references_or_private_keys(
    signing_context, monkeypatch
):
    db, values = signing_context
    _active_key(db, values["owner"].user_id, values["provider"])
    monkeypatch.setattr(
        signing,
        "ProtectedFileKeyProvider",
        lambda: values["provider"],
    )
    app = create_central_app(database_engine=db.get_bind())
    app.dependency_overrides[owner_api.require_owner] = lambda: {
        "_user": values["owner"],
        "role": "Owner",
    }
    client = TestClient(app)
    try:
        key_response = client.get("/api/v1/owner/signing-keys")
        assert key_response.status_code == 200
        key_body = key_response.json()[0]
        assert "provider_reference" not in key_body
        assert "PRIVATE KEY" not in key_response.text

        jwks_response = client.get("/api/v1/.well-known/jwks.json")
        assert jwks_response.status_code == 200
        assert jwks_response.headers["cache-control"] == (
            "public, max-age=60, must-revalidate"
        )
        assert jwks_response.headers["content-type"].startswith(
            "application/jwk-set+json"
        )
        jwks = jwks_response.json()
        assert len(jwks["keys"]) == 1
        assert jwks["keys"][0]["kid"] == key_body["kid"]
        assert "d" not in jwks["keys"][0]
        assert "provider_reference" not in jwks_response.text
        assert "PRIVATE KEY" not in jwks_response.text
    finally:
        client.close()


def test_owner_can_rotate_and_revoke_keys_through_central_api(
    signing_context, monkeypatch
):
    db, values = signing_context
    pending = signing.register_pending_signing_key(
        db,
        values["owner"].user_id,
        reason="Prepare route activation",
        provider=values["provider"],
    )
    monkeypatch.setattr(
        signing,
        "ProtectedFileKeyProvider",
        lambda: values["provider"],
    )
    app = create_central_app(database_engine=db.get_bind())
    app.dependency_overrides[owner_api.require_owner] = lambda: {
        "_user": values["owner"],
        "role": "Owner",
    }
    client = TestClient(app)
    try:
        activated = client.post(
            f"/api/v1/owner/signing-keys/{pending.kid}/activate",
            json={"reason": "Activate through Owner API"},
        )
        assert activated.status_code == 200
        assert activated.json()["status"] == "active"

        rotated = client.post(
            "/api/v1/owner/signing-keys/rotate",
            json={"reason": "Initial key activation"},
        )
        assert rotated.status_code == 201
        response_body = rotated.json()
        assert response_body["status"] == "active"
        assert "provider_reference" not in response_body
        assert "PRIVATE KEY" not in rotated.text

        revoked = client.post(
            f"/api/v1/owner/signing-keys/{response_body['kid']}/revoke",
            json={"reason": "Emergency revocation"},
        )
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "revoked"
        assert {
            entry["kid"]
            for entry in client.get("/api/v1/.well-known/jwks.json").json()["keys"]
        } == {pending.kid}
        failed_transition = client.post(
            f"/api/v1/owner/signing-keys/{response_body['kid']}/revoke",
            json={"reason": "Duplicate revocation"},
        )
        assert failed_transition.status_code == 409
        failed_event = (
            db.query(values["models"].ActivityLog)
            .filter_by(event_type="signing_key_operation_failed")
            .one()
        )
        assert failed_event.details == {
            "operation": "revoke",
            "reason": "invalid_transition",
            "kid": response_body["kid"],
        }
        revoked_retired = client.post(
            f"/api/v1/owner/signing-keys/{pending.kid}/revoke",
            json={"reason": "Finish test revocation"},
        )
        assert revoked_retired.status_code == 200
        assert client.get("/api/v1/.well-known/jwks.json").json() == {"keys": []}
    finally:
        client.close()


def test_failed_owner_rotation_is_audited(signing_context, monkeypatch):
    db, values = signing_context

    def unavailable_provider():
        raise signing.SigningKeyError(
            "provider_not_configured",
            "Central signing-key storage is not configured",
            503,
        )

    monkeypatch.setattr(signing, "ProtectedFileKeyProvider", unavailable_provider)
    app = create_central_app(database_engine=db.get_bind())
    app.dependency_overrides[owner_api.require_owner] = lambda: {
        "_user": values["owner"],
        "role": "Owner",
    }
    client = TestClient(app)
    try:
        response = client.post(
            "/api/v1/owner/signing-keys/rotate",
            json={"reason": "Routine rotation"},
        )
        assert response.status_code == 503
        event = (
            db.query(values["models"].ActivityLog)
            .filter_by(event_type="signing_key_operation_failed")
            .one()
        )
        assert event.details == {
            "operation": "rotate",
            "reason": "provider_not_configured",
        }
        assert "PRIVATE KEY" not in json.dumps(event.details)
    finally:
        client.close()


@pytest.mark.parametrize("role", ["Admin", "Officer"])
def test_customer_roles_cannot_manage_signing_keys(signing_context, role):
    db, values = signing_context
    user = values["customer"] if role == "Admin" else values["officer"]
    app = create_central_app(database_engine=db.get_bind())
    app.dependency_overrides[get_authenticated_user] = lambda: {
        "_user": user,
        "role": role,
    }
    client = TestClient(app)
    try:
        response = client.post(
            "/api/v1/owner/signing-keys/rotate",
            json={"reason": "Not authorized"},
        )
        assert response.status_code == 403
    finally:
        client.close()


def test_signing_key_registry_is_central_only():
    assert "central_signing_keys" in CentralBase.metadata.tables
    assert "central_signing_keys" not in LocalBase.metadata.tables
    assert "central_signing_keys" not in LegacyBase.metadata.tables
    assert models_for_profile("central").CentralSigningKey is not None
    assert models_for_profile("local").CentralSigningKey is None
    assert models_for_profile("legacy").CentralSigningKey is None


def test_protected_file_provider_rejects_repository_paths():
    with pytest.raises(signing.SigningKeyError) as error:
        signing.ProtectedFileKeyProvider(signing._REPOSITORY_ROOT / "unsafe-keys")
    assert error.value.reason == "provider_path_in_repository"


def test_protected_file_provider_enforces_permissions_and_roundtrips(tmp_path):
    directory = tmp_path / "central-signing"
    provider = signing.ProtectedFileKeyProvider(directory)
    private_key = Ed25519PrivateKey.generate()
    kid = uuid4().hex

    reference = provider.store_private_key(kid, private_key)
    restored = provider.load_private_key(reference)

    if os.name == "posix":
        stored_file = directory / f"{kid}.ed25519.pem"
        assert directory.stat().st_mode & 0o777 == 0o700
        assert stored_file.stat().st_mode & 0o777 == 0o600
    else:
        stored_file = directory / f"{kid}.ed25519.dpapi"
        assert b"PRIVATE KEY" not in stored_file.read_bytes()
    assert restored.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    ) == private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )


def test_failed_owner_operation_is_audited_without_secret_material(signing_context):
    db, values = signing_context
    error = signing.SigningKeyError(
        "provider_not_configured",
        "Central signing-key storage is not configured",
        503,
    )
    signing.record_failed_operation(
        db,
        values["owner"].user_id,
        operation="rotate",
        reason=error.reason,
    )

    event = (
        db.query(values["models"].ActivityLog)
        .filter_by(event_type="signing_key_operation_failed")
        .one()
    )
    assert event.details == {
        "operation": "rotate",
        "reason": "provider_not_configured",
    }
    assert "PRIVATE KEY" not in json.dumps(event.details)
