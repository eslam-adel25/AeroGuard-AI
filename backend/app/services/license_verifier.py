from __future__ import annotations

import base64
import binascii
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, StrictInt, StrictStr, ValidationError

from ..core.customer_features import FEATURE_KEYS


LICENSE_ISSUER = "urn:aeroguard:central-license-authority"
LICENSE_AUDIENCE = "urn:aeroguard:license-verifier"
LICENSE_SCHEMA_VERSION = 2
LICENSE_TOKEN_TYPE = "JWT"
_KID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
_THUMBPRINT_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")


class LicenseVerificationError(ValueError):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class LicenseArtifactClaims(BaseModel):
    schema_version: StrictInt
    iss: StrictStr
    aud: StrictStr
    license_id: uuid.UUID
    customer_profile_id: uuid.UUID
    subscription_id: uuid.UUID
    device_id: uuid.UUID
    device_thumbprint: StrictStr
    license_state: Literal["active"]
    subscription_state: Literal["active"]
    iat: StrictInt
    nbf: StrictInt
    exp: StrictInt
    jti: uuid.UUID
    camera_quota: Optional[StrictInt]
    device_quota: Optional[StrictInt]
    features: list[StrictStr]
    entitlement_version: StrictInt

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


def _b64url_decode(value: str) -> bytes:
    if not value or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid base64url segment")
    decoded = base64.b64decode(
        value + "=" * (-len(value) % 4),
        altchars=b"-_",
        validate=True,
    )
    if base64.urlsafe_b64encode(decoded).rstrip(b"=").decode("ascii") != value:
        raise ValueError("Non-canonical base64url segment")
    return decoded


def _json_without_duplicate_keys(value: bytes) -> dict[str, Any]:
    def unique_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("Duplicate JSON member")
            result[key] = item
        return result

    decoded = json.loads(value.decode("utf-8"), object_pairs_hook=unique_pairs)
    if not isinstance(decoded, dict):
        raise ValueError("Expected a JSON object")
    return decoded


def _public_key_from_jwk(public_jwk: dict[str, Any]) -> Ed25519PublicKey:
    if (
        set(public_jwk)
        != {"kty", "crv", "x", "use", "key_ops", "alg", "kid"}
        or public_jwk.get("kty") != "OKP"
        or public_jwk.get("crv") != "Ed25519"
        or public_jwk.get("alg") != "EdDSA"
        or public_jwk.get("use") != "sig"
        or public_jwk.get("key_ops") != ["verify"]
        or not isinstance(public_jwk.get("kid"), str)
        or not _KID_PATTERN.fullmatch(public_jwk["kid"])
    ):
        raise LicenseVerificationError("invalid_jwks", "JWKS contains an invalid key")
    try:
        raw_key = _b64url_decode(public_jwk["x"])
        if len(raw_key) != 32:
            raise ValueError("Invalid Ed25519 public-key length")
        return Ed25519PublicKey.from_public_bytes(raw_key)
    except (ValueError, TypeError, binascii.Error) as exc:
        raise LicenseVerificationError(
            "invalid_jwks", "JWKS contains an invalid key"
        ) from exc


def validate_jwks(jwks: Any) -> dict[str, list[dict[str, Any]]]:
    if not isinstance(jwks, dict) or set(jwks) != {"keys"}:
        raise LicenseVerificationError("invalid_jwks", "Central JWKS is invalid")
    keys = jwks["keys"]
    if not isinstance(keys, list):
        raise LicenseVerificationError("invalid_jwks", "Central JWKS is invalid")
    kids = []
    for key in keys:
        if not isinstance(key, dict):
            raise LicenseVerificationError("invalid_jwks", "Central JWKS is invalid")
        _public_key_from_jwk(key)
        kids.append(key["kid"])
    if len(kids) != len(set(kids)):
        raise LicenseVerificationError("invalid_jwks", "Central JWKS has duplicate keys")
    return {"keys": [dict(key) for key in keys]}


def validate_license_claims(claims: LicenseArtifactClaims) -> None:
    if claims.schema_version != LICENSE_SCHEMA_VERSION:
        raise LicenseVerificationError(
            "unsupported_schema", "License claim schema is not supported"
        )
    if claims.iss != LICENSE_ISSUER:
        raise LicenseVerificationError("invalid_issuer", "License issuer is invalid")
    if claims.aud != LICENSE_AUDIENCE:
        raise LicenseVerificationError("invalid_audience", "License audience is invalid")
    if (
        not _THUMBPRINT_PATTERN.fullmatch(claims.device_thumbprint)
        or claims.iat > claims.nbf
        or claims.nbf >= claims.exp
        or claims.iat >= claims.exp
    ):
        raise LicenseVerificationError("invalid_claims", "License claims are invalid")
    if any(
        quota is not None
        and (isinstance(quota, bool) or not isinstance(quota, int) or quota < 0)
        for quota in (claims.camera_quota, claims.device_quota)
    ):
        raise LicenseVerificationError("invalid_claims", "License quota is invalid")
    if claims.entitlement_version < 1:
        raise LicenseVerificationError(
            "invalid_claims", "License entitlement version is invalid"
        )
    if (
        len(claims.features) != len(set(claims.features))
        or set(claims.features) - FEATURE_KEYS
    ):
        raise LicenseVerificationError(
            "invalid_claims", "License feature entitlements are invalid"
        )


def verify_license_artifact(
    token: str,
    jwks: dict[str, Any],
    *,
    now: datetime | None = None,
) -> LicenseArtifactClaims:
    if not isinstance(token, str) or len(token) > 16_384:
        raise LicenseVerificationError("malformed_token", "License artifact is malformed")
    segments = token.split(".")
    if len(segments) != 3 or any(not segment for segment in segments):
        raise LicenseVerificationError("malformed_token", "License artifact is malformed")
    try:
        protected = _json_without_duplicate_keys(_b64url_decode(segments[0]))
        payload = _json_without_duplicate_keys(_b64url_decode(segments[1]))
        signature = _b64url_decode(segments[2])
    except (ValueError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
        raise LicenseVerificationError(
            "malformed_token", "License artifact is malformed"
        ) from exc
    if (
        set(protected) != {"alg", "kid", "typ"}
        or protected.get("alg") != "EdDSA"
        or protected.get("typ") != LICENSE_TOKEN_TYPE
    ):
        raise LicenseVerificationError(
            "unsupported_algorithm", "License artifact header is invalid"
        )
    kid = protected.get("kid")
    if not isinstance(kid, str) or not _KID_PATTERN.fullmatch(kid):
        raise LicenseVerificationError("missing_kid", "License artifact has no key id")

    keys = jwks.get("keys") if isinstance(jwks, dict) else None
    if not isinstance(keys, list):
        raise LicenseVerificationError("invalid_jwks", "Central JWKS is invalid")
    matched = [key for key in keys if isinstance(key, dict) and key.get("kid") == kid]
    if len(matched) != 1:
        raise LicenseVerificationError("unknown_kid", "License signing key is unknown")
    public_key = _public_key_from_jwk(matched[0])
    try:
        public_key.verify(
            signature,
            f"{segments[0]}.{segments[1]}".encode("ascii"),
        )
    except InvalidSignature as exc:
        raise LicenseVerificationError(
            "invalid_signature", "License signature is invalid"
        ) from exc

    try:
        claims = LicenseArtifactClaims(**payload)
        validate_license_claims(claims)
    except (ValidationError, ValueError, TypeError) as exc:
        if isinstance(exc, LicenseVerificationError):
            raise
        raise LicenseVerificationError(
            "invalid_claims", "License claims are invalid"
        ) from exc

    current_timestamp = int((now or datetime.now(timezone.utc)).timestamp())
    if claims.exp <= current_timestamp:
        raise LicenseVerificationError("expired_token", "License artifact has expired")
    if claims.nbf > current_timestamp or claims.iat > current_timestamp:
        raise LicenseVerificationError(
            "premature_token", "License artifact is not yet valid"
        )
    return claims


def verify_signed_claims(
    token: str,
    jwks: dict[str, Any],
    *,
    issuer: str,
    audience: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    if not isinstance(token, str) or len(token) > 16_384:
        raise LicenseVerificationError("malformed_token", "Signed event is malformed")
    segments = token.split(".")
    if len(segments) != 3 or any(not segment for segment in segments):
        raise LicenseVerificationError("malformed_token", "Signed event is malformed")
    try:
        protected = _json_without_duplicate_keys(_b64url_decode(segments[0]))
        payload = _json_without_duplicate_keys(_b64url_decode(segments[1]))
        signature = _b64url_decode(segments[2])
    except (ValueError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
        raise LicenseVerificationError("malformed_token", "Signed event is malformed") from exc
    if set(protected) != {"alg", "kid", "typ"} or protected.get("alg") != "EdDSA" or protected.get("typ") != LICENSE_TOKEN_TYPE:
        raise LicenseVerificationError("unsupported_algorithm", "Signed event header is invalid")
    kid = protected.get("kid")
    if not isinstance(kid, str) or not _KID_PATTERN.fullmatch(kid):
        raise LicenseVerificationError("missing_kid", "Signed event has no key id")
    keys = jwks.get("keys") if isinstance(jwks, dict) else None
    matched = [key for key in keys or [] if isinstance(key, dict) and key.get("kid") == kid]
    if len(matched) != 1:
        raise LicenseVerificationError("unknown_kid", "Signing key is unknown")
    try:
        _public_key_from_jwk(matched[0]).verify(
            signature, f"{segments[0]}.{segments[1]}".encode("ascii")
        )
    except InvalidSignature as exc:
        raise LicenseVerificationError("invalid_signature", "Signed event signature is invalid") from exc
    if payload.get("iss") != issuer or payload.get("aud") != audience:
        raise LicenseVerificationError("invalid_claims", "Signed event issuer or audience is invalid")
    current = int((now or datetime.now(timezone.utc)).timestamp())
    for name in ("iat", "nbf", "exp"):
        if isinstance(payload.get(name), bool) or not isinstance(payload.get(name), int):
            raise LicenseVerificationError("invalid_claims", "Signed event timestamps are invalid")
    if payload["nbf"] > current or payload["exp"] <= current or payload["iat"] > current:
        raise LicenseVerificationError("expired_token" if payload["exp"] <= current else "premature_token", "Signed event is not currently valid")
    return payload
