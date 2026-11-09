import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.local import LocalBase
from app.models.runtime_models import models_for_profile
from app.services import license_signing, local_license
from app.services.license_verifier import (
    LicenseVerificationError,
    validate_jwks,
    verify_license_artifact,
)


DEVICE_THUMBPRINT = "A" * 43


class FakeJwksClient:
    def __init__(self, jwks, refreshed=None):
        self.jwks = jwks
        self.refreshed = refreshed if refreshed is not None else jwks
        self.calls = []

    def get(self, *, force_refresh=False):
        self.calls.append(force_refresh)
        return self.refreshed if force_refresh else self.jwks


@pytest.fixture
def local_context():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    LocalBase.metadata.create_all(engine)
    models = models_for_profile("local")
    db = Session(engine)
    db.info["aeroguard_runtime_profile"] = "local"
    db.info["aeroguard_models"] = models
    profile_id = uuid4()
    device_id = uuid4()
    db.add(
        models.LocalCustomerProfile(
            customer_profile_id=profile_id,
            workflow_status="PLATFORM_CUSTOMER",
            account_status="ACTIVE",
        )
    )
    db.commit()
    identity = {
        "role": "Admin",
        "customer_profile_id": str(profile_id),
        "_local_session": SimpleNamespace(
            central_device_id=str(device_id),
            device_thumbprint=DEVICE_THUMBPRINT,
        ),
    }
    key = Ed25519PrivateKey.generate()
    kid = uuid4().hex
    public_jwk = license_signing._public_jwk(key.public_key(), kid)
    jwks = {"keys": [public_jwk]}
    try:
        yield db, models, identity, key, kid, jwks
    finally:
        db.close()
        engine.dispose()


def _artifact(
    key,
    kid,
    profile_id,
    device_id,
    *,
    now=None,
    version=1,
    claims_changes=None,
    header_changes=None,
):
    current = now or datetime.now(timezone.utc)
    issued = int(current.timestamp()) - 1
    claims = {
        "schema_version": 2,
        "iss": "urn:aeroguard:central-license-authority",
        "aud": "urn:aeroguard:license-verifier",
        "license_id": str(uuid4()),
        "customer_profile_id": str(profile_id),
        "subscription_id": str(uuid4()),
        "device_id": str(device_id),
        "device_thumbprint": DEVICE_THUMBPRINT,
        "license_state": "active",
        "subscription_state": "active",
        "iat": issued,
        "nbf": issued,
        "exp": int((current + timedelta(hours=2)).timestamp()),
        "jti": str(uuid4()),
        "camera_quota": 8,
        "device_quota": 3,
        "features": ["dashboard", "cameras"],
        "entitlement_version": version,
    }
    claims.update(claims_changes or {})
    header = {"alg": "EdDSA", "kid": kid, "typ": "JWT"}
    header.update(header_changes or {})
    return _sign_payload(key, kid, claims, header)


def _sign_payload(key, kid, claims, header=None):
    protected = header or {"alg": "EdDSA", "kid": kid, "typ": "JWT"}
    header_segment = license_signing._b64url_encode(
        json.dumps(protected, sort_keys=True, separators=(",", ":")).encode()
    )
    payload_segment = license_signing._b64url_encode(
        json.dumps(claims, sort_keys=True, separators=(",", ":")).encode()
    )
    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    signature = license_signing._b64url_encode(key.sign(signing_input))
    return f"{header_segment}.{payload_segment}.{signature}"


def _decode_segment(segment):
    padded = segment + "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))


def test_local_license_verification_persists_idempotently_and_exposes_safe_status(
    local_context,
):
    db, models, identity, key, kid, jwks = local_context
    profile_id = identity["customer_profile_id"]
    device_id = identity["_local_session"].central_device_id
    artifact = _artifact(key, kid, profile_id, device_id)
    client = FakeJwksClient(jwks)

    status = local_license.synchronize_license(
        db, artifact, identity, jwks_client=client
    )
    first = db.query(models.LocalLicenseState).one()
    first_hash = first.artifact_hash
    first_artifact = first.signed_artifact
    repeated = local_license.synchronize_license(
        db, artifact, identity, jwks_client=client
    )

    assert status["status"] == repeated["status"] == "VALID"
    assert repeated["camera_quota"] == 8
    assert repeated["device_quota"] == 3
    assert set(repeated["features"]) == {"dashboard", "cameras"}
    assert repeated["customer_profile_id"] == profile_id
    assert "signed_artifact" not in repeated
    assert "device_thumbprint" not in repeated
    assert first.artifact_hash == first_hash
    assert first.signed_artifact == first_artifact
    assert first.entitlement_version == 1


def test_failed_and_conflicting_updates_keep_the_accepted_artifact(local_context):
    db, models, identity, key, kid, jwks = local_context
    profile_id = identity["customer_profile_id"]
    device_id = identity["_local_session"].central_device_id
    client = FakeJwksClient(jwks)
    original = _artifact(key, kid, profile_id, device_id)
    local_license.synchronize_license(db, original, identity, jwks_client=client)
    snapshot = db.query(models.LocalLicenseState).one()
    accepted = snapshot.signed_artifact

    conflicting = _artifact(
        key,
        kid,
        profile_id,
        device_id,
        claims_changes={"camera_quota": 99},
    )
    with pytest.raises(local_license.LocalLicenseError) as conflict:
        local_license.synchronize_license(
            db, conflicting, identity, jwks_client=client
        )
    assert conflict.value.state == "VERSION_ROLLBACK"

    tampered = original[:-1] + ("A" if original[-1] != "A" else "B")
    with pytest.raises(local_license.LocalLicenseError) as invalid:
        local_license.synchronize_license(db, tampered, identity, jwks_client=client)
    assert invalid.value.state == "INVALID_SIGNATURE"
    db.expire_all()
    retained = db.query(models.LocalLicenseState).one()
    assert retained.signed_artifact == accepted
    assert retained.entitlement_version == 1


def test_local_license_enforces_binding_and_monotonic_entitlement_versions(
    local_context,
):
    db, models, identity, key, kid, jwks = local_context
    profile_id = identity["customer_profile_id"]
    device_id = identity["_local_session"].central_device_id
    client = FakeJwksClient(jwks)

    first = _artifact(key, kid, profile_id, device_id, version=1)
    local_license.synchronize_license(db, first, identity, jwks_client=client)
    newer = _artifact(
        key,
        kid,
        profile_id,
        device_id,
        version=2,
        claims_changes={"jti": str(uuid4())},
    )
    local_license.synchronize_license(db, newer, identity, jwks_client=client)
    older = _artifact(
        key,
        kid,
        profile_id,
        device_id,
        version=1,
        claims_changes={"jti": str(uuid4())},
    )
    with pytest.raises(local_license.LocalLicenseError) as rollback:
        local_license.synchronize_license(db, older, identity, jwks_client=client)
    assert rollback.value.state == "VERSION_ROLLBACK"

    wrong_customer = _artifact(key, kid, str(uuid4()), device_id, version=3)
    with pytest.raises(local_license.LocalLicenseError) as customer_mismatch:
        local_license.synchronize_license(
            db, wrong_customer, identity, jwks_client=client
        )
    assert customer_mismatch.value.state == "CUSTOMER_MISMATCH"

    wrong_device = _artifact(key, kid, profile_id, str(uuid4()), version=3)
    with pytest.raises(local_license.LocalLicenseError) as device_mismatch:
        local_license.synchronize_license(
            db, wrong_device, identity, jwks_client=client
        )
    assert device_mismatch.value.state == "DEVICE_MISMATCH"
    db.expire_all()
    assert db.query(models.LocalLicenseState).one().entitlement_version == 2


def test_unknown_kid_causes_one_jwks_refresh_and_revoked_keys_are_rejected(
    local_context,
):
    db, models, identity, current_key, current_kid, current_jwks = local_context
    profile_id = identity["customer_profile_id"]
    device_id = identity["_local_session"].central_device_id
    next_key = Ed25519PrivateKey.generate()
    next_kid = uuid4().hex
    next_jwks = {
        "keys": [license_signing._public_jwk(next_key.public_key(), next_kid)]
    }
    artifact = _artifact(next_key, next_kid, profile_id, device_id)
    client = FakeJwksClient(current_jwks, refreshed=next_jwks)

    local_license.synchronize_license(db, artifact, identity, jwks_client=client)
    assert client.calls == [False, True]

    revoked_client = FakeJwksClient(next_jwks, refreshed={"keys": []})
    revoked_artifact = _artifact(next_key, next_kid, profile_id, device_id, version=2)
    with pytest.raises(local_license.LocalLicenseError) as revoked:
        local_license.synchronize_license(
            db, revoked_artifact, identity, jwks_client=revoked_client
        )
    assert revoked.value.state == "UNKNOWN_SIGNING_KEY"
    assert revoked_client.calls == [False, True]
    db.expire_all()
    assert db.query(models.LocalLicenseState).one().entitlement_version == 1


def test_stateless_verifier_rejects_untrusted_jwks_headers_and_claims(local_context):
    _db, _models, identity, key, kid, jwks = local_context
    profile_id = identity["customer_profile_id"]
    device_id = identity["_local_session"].central_device_id
    valid = _artifact(key, kid, profile_id, device_id)

    with pytest.raises(LicenseVerificationError, match="header"):
        verify_license_artifact(
            _sign_payload(
                key,
                kid,
                _decode_segment(valid.split(".")[1]),
                    {"alg": "none", "kid": kid, "typ": "JWT"},
                ),
                jwks,
        )
    with pytest.raises(LicenseVerificationError):
        verify_license_artifact(
            _sign_payload(
                key,
                kid,
                {
                    **_decode_segment(valid.split(".")[1]),
                    "camera_quota": -1,
                },
            ),
            jwks,
        )
    with pytest.raises(LicenseVerificationError, match="invalid key"):
        validate_jwks(
            {
                "keys": [
                    {
                        **jwks["keys"][0],
                        "d": "must-not-be-published",
                    }
                ]
            }
        )
    assert hashlib.sha256(valid.encode()).hexdigest() != ""
