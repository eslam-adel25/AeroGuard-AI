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
from app.services import license_signing
from app.services import local_entitlement
from test_local_license_manager import _artifact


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
            device_thumbprint="A" * 43,
        ),
    }
    key = Ed25519PrivateKey.generate()
    kid = uuid4().hex
    jwks = {"keys": [license_signing._public_jwk(key.public_key(), kid)]}
    try:
        yield db, models, identity, key, kid, jwks
    finally:
        db.close()
        engine.dispose()


def test_local_entitlement_uses_accepted_snapshot(local_context):
    db, models, identity, key, kid, jwks = local_context
    from app.services import local_license
    local_license.synchronize_license(
        db,
        _artifact(
            key,
            kid,
            identity["customer_profile_id"],
            identity["_local_session"].central_device_id,
        ),
        identity,
        jwks_client=type("Client", (), {"get": lambda self, force_refresh=False: jwks})(),
    )

    local_entitlement.require_feature(db, identity, "cameras")
    with pytest.raises(local_entitlement.LocalEntitlementError) as denied:
        local_entitlement.require_feature(db, identity, "alerts")
    assert denied.value.detail["code"] == "FEATURE_NOT_ENTITLED"


def test_expired_local_policy_denies_protected_operation(local_context):
    db, models, identity, key, kid, jwks = local_context
    from app.services import local_license

    local_license.synchronize_license(
        db,
        _artifact(
            key,
            kid,
            identity["customer_profile_id"],
            identity["_local_session"].central_device_id,
        ),
        identity,
        jwks_client=type("Client", (), {"get": lambda self, force_refresh=False: jwks})(),
        now=datetime.now(timezone.utc),
    )
    row = db.query(models.LocalLicenseState).one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()

    with pytest.raises(local_entitlement.LocalEntitlementError) as denied:
        local_entitlement.require_feature(db, identity, "cameras")
    assert denied.value.detail["code"] == "LICENSE_EXPIRED"
