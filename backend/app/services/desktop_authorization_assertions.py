from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib import error, request

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models.runtime_models import models_for_session
from .desktop_authority import DesktopAuthError, central_origin


ASSERTION_ISSUER = "urn:aeroguard:legacy-website"
ASSERTION_AUDIENCE = "urn:aeroguard:central-desktop-authorization"
ASSERTION_ENDPOINT = "/api/v1/oauth/authorize/legacy"
ASSERTION_METHOD = "POST"
_KID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _required_path(name: str) -> Path:
    value = (os.getenv(name) or "").strip()
    if not value:
        raise DesktopAuthError(
            "LEGACY_ASSERTION_NOT_CONFIGURED",
            f"{name} must be configured",
            503,
        )
    return Path(value)


def _load_private_key() -> tuple[str, Ed25519PrivateKey]:
    path = _required_path("AEROGUARD_LEGACY_ASSERTION_PRIVATE_KEY_PATH")
    kid = (os.getenv("AEROGUARD_LEGACY_ASSERTION_KID") or "").strip()
    if not _KID_PATTERN.fullmatch(kid):
        raise DesktopAuthError(
            "LEGACY_ASSERTION_NOT_CONFIGURED",
            "AEROGUARD_LEGACY_ASSERTION_KID must be configured",
            503,
        )
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    except (OSError, ValueError, TypeError) as exc:
        raise DesktopAuthError(
            "LEGACY_ASSERTION_NOT_CONFIGURED",
            "Legacy assertion signing key is unavailable",
            503,
        ) from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise DesktopAuthError(
            "LEGACY_ASSERTION_NOT_CONFIGURED",
            "Legacy assertion signing key must be Ed25519",
            503,
        )
    return kid, key


def _load_public_key() -> tuple[str, Ed25519PublicKey]:
    path = _required_path("AEROGUARD_CENTRAL_ASSERTION_PUBLIC_KEY_PATH")
    kid = (os.getenv("AEROGUARD_CENTRAL_ASSERTION_KID") or "").strip()
    if not _KID_PATTERN.fullmatch(kid):
        raise DesktopAuthError(
            "CENTRAL_ASSERTION_NOT_CONFIGURED",
            "AEROGUARD_CENTRAL_ASSERTION_KID must be configured",
            503,
        )
    try:
        key = serialization.load_pem_public_key(path.read_bytes())
    except (OSError, ValueError, TypeError) as exc:
        raise DesktopAuthError(
            "CENTRAL_ASSERTION_NOT_CONFIGURED",
            "Central assertion verification key is unavailable",
            503,
        ) from exc
    if not isinstance(key, Ed25519PublicKey):
        raise DesktopAuthError(
            "CENTRAL_ASSERTION_NOT_CONFIGURED",
            "Central assertion verification key must be Ed25519",
            503,
        )
    return kid, key


def _request_hash(payload: dict[str, Any]) -> str:
    fields = {
        key: payload[key]
        for key in (
            "client_id",
            "redirect_uri",
            "state",
            "code_challenge",
            "code_challenge_method",
            "device_public_jwk",
            "display_name",
            "platform",
            "app_version",
        )
    }
    encoded = json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _sign(payload: dict[str, Any], kid: str, key: Ed25519PrivateKey) -> str:
    header = {"alg": "EdDSA", "kid": kid, "typ": "aeroguard-legacy-assertion"}
    protected = _b64url(json.dumps(header, sort_keys=True, separators=(",", ":")).encode())
    body = _b64url(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    signature = key.sign(f"{protected}.{body}".encode("ascii"))
    return f"{protected}.{body}.{_b64url(signature)}"


def create_assertion(user_id, authorization: dict[str, Any]) -> str:
    kid, key = _load_private_key()
    now = int(datetime.now(timezone.utc).timestamp())
    claims = {
        "iss": ASSERTION_ISSUER,
        "aud": ASSERTION_AUDIENCE,
        "sub": str(user_id),
        "iat": now,
        "nbf": now,
        "exp": now + 60,
        "jti": str(uuid.uuid4()),
        "request_hash": _request_hash(authorization),
        "method": ASSERTION_METHOD,
        "endpoint": ASSERTION_ENDPOINT,
    }
    return _sign(claims, kid, key)


def verify_assertion(token: str, authorization: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(token, str) or len(token) > 16384:
        raise DesktopAuthError("INVALID_LEGACY_ASSERTION", "Legacy assertion is invalid", 401)
    parts = token.split(".")
    if len(parts) != 3 or any(not part for part in parts):
        raise DesktopAuthError("INVALID_LEGACY_ASSERTION", "Legacy assertion is invalid", 401)
    try:
        header = json.loads(_decode(parts[0]))
        claims = json.loads(_decode(parts[1]))
        signature = _decode(parts[2])
        _kid, key = _load_public_key()
        if (
            not isinstance(header, dict)
            or header.get("alg") != "EdDSA"
            or header.get("typ") != "aeroguard-legacy-assertion"
            or header.get("kid") != _kid
        ):
            raise ValueError("invalid header")
        key.verify(signature, f"{parts[0]}.{parts[1]}".encode("ascii"))
    except (
        ValueError,
        TypeError,
        binascii.Error,
        json.JSONDecodeError,
        InvalidSignature,
    ) as exc:
        raise DesktopAuthError("INVALID_LEGACY_ASSERTION", "Legacy assertion is invalid", 401) from exc
    if not isinstance(claims, dict):
        raise DesktopAuthError("INVALID_LEGACY_ASSERTION", "Legacy assertion is invalid", 401)
    required = {
        "iss", "aud", "sub", "iat", "nbf", "exp", "jti",
        "request_hash", "method", "endpoint",
    }
    if set(claims) != required or claims["iss"] != ASSERTION_ISSUER or claims["aud"] != ASSERTION_AUDIENCE:
        raise DesktopAuthError("INVALID_LEGACY_ASSERTION", "Legacy assertion claims are invalid", 401)
    try:
        subject = uuid.UUID(str(claims["sub"]))
        uuid.UUID(str(claims["jti"]))
        issued = claims["iat"]
        not_before = claims["nbf"]
        expires = claims["exp"]
        if any(isinstance(value, bool) or not isinstance(value, int) for value in (issued, not_before, expires)):
            raise ValueError("invalid timestamp")
    except (ValueError, TypeError, AttributeError) as exc:
        raise DesktopAuthError("INVALID_LEGACY_ASSERTION", "Legacy assertion claims are invalid", 401) from exc
    now = int(datetime.now(timezone.utc).timestamp())
    if (
        claims["method"] != ASSERTION_METHOD
        or claims["endpoint"] != ASSERTION_ENDPOINT
        or claims["request_hash"] != _request_hash(authorization)
        or not_before > now
        or issued > now
        or expires <= now
        or expires - issued > 60
    ):
        raise DesktopAuthError("INVALID_LEGACY_ASSERTION", "Legacy assertion request binding is invalid", 401)
    claims["sub"] = subject
    return claims


def consume_jti(db: Session, claims: dict[str, Any]) -> None:
    models = models_for_session(db)
    record = models.CentralLegacyAssertionJti(
        jti=claims["jti"],
        expires_at=datetime.fromtimestamp(claims["exp"], timezone.utc),
    )
    db.add(record)
    try:
        db.flush()
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DesktopAuthError("LEGACY_ASSERTION_REPLAYED", "Legacy assertion was already used", 409) from exc


def authorize_via_central(db: Session, user_id, authorization: dict[str, Any]) -> str:
    assertion = create_assertion(user_id, authorization)
    body = dict(authorization)
    body["assertion"] = assertion
    encoded = json.dumps(body, separators=(",", ":")).encode("utf-8")
    url = f"{central_origin()}{ASSERTION_ENDPOINT}"
    req = request.Request(
        url,
        data=encoded,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
    except error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("detail", {})
            code = detail.get("code", "CENTRAL_AUTHORIZATION_FAILED") if isinstance(detail, dict) else "CENTRAL_AUTHORIZATION_FAILED"
            message = detail.get("message", "Central authorization failed") if isinstance(detail, dict) else str(detail)
        except (ValueError, OSError):
            code, message = "CENTRAL_AUTHORIZATION_FAILED", "Central authorization failed"
        raise DesktopAuthError(code, message, exc.code) from exc
    except (error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        raise DesktopAuthError("CENTRAL_UNAVAILABLE", "Central authorization is unavailable", 503) from exc
    redirect_uri = result.get("redirect_uri") if isinstance(result, dict) else None
    if not isinstance(redirect_uri, str):
        raise DesktopAuthError("CENTRAL_AUTHORIZATION_FAILED", "Central returned an invalid authorization response", 502)
    return redirect_uri
