import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.services import license_signing, revocation


def _signed_event(key, kid, **changes):
    now = int(datetime.now(timezone.utc).timestamp())
    payload = {
        "schema_version": 1,
        "iss": "urn:aeroguard:central-license-authority",
        "aud": "urn:aeroguard:license-revocation",
        "event_id": str(uuid.uuid4()),
        "event_type": "LICENSE_SUSPENDED",
        "reason_code": "license_suspended",
        "license_id": str(uuid.uuid4()),
        "customer_profile_id": str(uuid.uuid4()),
        "device_id": str(uuid.uuid4()),
        "entitlement_version": 2,
        "iat": now - 1,
        "nbf": now - 1,
        "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    payload.update(changes)
    return license_signing._encode_signed_jws(payload, kid, key)


@pytest.fixture
def signing_material():
    key = Ed25519PrivateKey.generate()
    kid = uuid.uuid4().hex
    return key, kid, {"keys": [license_signing._public_jwk(key.public_key(), kid)]}


def test_signed_revocation_event_verifies(signing_material):
    key, kid, jwks = signing_material
    payload = revocation.verify_event(_signed_event(key, kid), jwks)
    assert payload["event_type"] == "LICENSE_SUSPENDED"


def test_revocation_event_rejects_tampering_and_wrong_audience(signing_material):
    key, kid, jwks = signing_material
    token = _signed_event(key, kid)
    with pytest.raises(revocation.RevocationError):
        revocation.verify_event(token[:-1] + ("A" if token[-1] != "A" else "B"), jwks)
    wrong = _signed_event(key, kid, aud="wrong")
    with pytest.raises(revocation.RevocationError):
        revocation.verify_event(wrong, jwks)


def test_revocation_event_rejects_unknown_key(signing_material):
    key, kid, _jwks = signing_material
    token = _signed_event(key, kid)
    with pytest.raises(revocation.RevocationError) as error:
        revocation.verify_event(token, {"keys": []})
    assert error.value.code == "unknown_kid"


def test_revocation_event_rejects_unsupported_type(signing_material):
    key, kid, jwks = signing_material
    token = _signed_event(key, kid, event_type="UNSUPPORTED")
    with pytest.raises(revocation.RevocationError):
        revocation.verify_event(token, jwks)
