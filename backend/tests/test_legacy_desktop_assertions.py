from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.central import CentralBase
from app.models.runtime_models import bind_models
from app.services import desktop_authorization_assertions as assertions
from app.services.desktop_authority import DesktopAuthError


@pytest.fixture
def assertion_environment(tmp_path: Path, monkeypatch):
    private_key = Ed25519PrivateKey.generate()
    private_path = tmp_path / "legacy-private.pem"
    public_path = tmp_path / "legacy-public.pem"
    private_path.write_bytes(
        private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    public_path.write_bytes(
        private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    monkeypatch.setenv("AEROGUARD_LEGACY_ASSERTION_PRIVATE_KEY_PATH", str(private_path))
    monkeypatch.setenv("AEROGUARD_CENTRAL_ASSERTION_PUBLIC_KEY_PATH", str(public_path))
    monkeypatch.setenv("AEROGUARD_LEGACY_ASSERTION_KID", "legacy-dev-1")
    monkeypatch.setenv("AEROGUARD_CENTRAL_ASSERTION_KID", "legacy-dev-1")


@pytest.fixture
def authorization():
    return {
        "client_id": "aeroguard-desktop",
        "redirect_uri": "http://127.0.0.1:49152/oauth/callback",
        "state": "state-012345678901234567890123456789012345",
        "code_challenge": "challenge-012345678901234567890123456789",
        "code_challenge_method": "S256",
        "device_public_jwk": {
            "kty": "EC",
            "crv": "P-256",
            "x": "A" * 43,
            "y": "B" * 43,
        },
        "display_name": "Windows Desktop",
        "platform": "Windows",
        "app_version": "1.0.0",
    }


def test_assertion_round_trip_binds_request(assertion_environment, authorization):
    user_id = uuid4()
    token = assertions.create_assertion(user_id, authorization)

    claims = assertions.verify_assertion(token, authorization)

    assert claims["sub"] == user_id
    assert claims["method"] == "POST"
    assert claims["endpoint"] == "/api/v1/oauth/authorize/legacy"
    with pytest.raises(DesktopAuthError, match="request binding"):
        assertions.verify_assertion(
            token,
            {**authorization, "state": "changed-state-012345678901234567890123456789"},
        )


def test_assertion_rejects_tampering(assertion_environment, authorization):
    token = assertions.create_assertion(uuid4(), authorization)
    parts = token.split(".")
    parts[1] = parts[1][:-1] + ("A" if parts[1][-1] != "A" else "B")

    with pytest.raises(DesktopAuthError, match="invalid"):
        assertions.verify_assertion(".".join(parts), authorization)


def test_jti_consumption_is_persistent_and_one_time(assertion_environment, authorization):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CentralBase.metadata.create_all(engine)
    session_factory = bind_models(sessionmaker(bind=engine), "central")
    claims = assertions.verify_assertion(
        assertions.create_assertion(uuid4(), authorization),
        authorization,
    )

    with session_factory() as db:
        assertions.consume_jti(db, claims)
        with pytest.raises(DesktopAuthError, match="already used"):
            assertions.consume_jti(db, claims)

    with Session(engine) as db:
        assert db.execute(
            text("select count(*) from central_legacy_assertion_jtis where jti = :jti"),
            {"jti": str(claims["jti"])},
        ).scalar_one() == 1
