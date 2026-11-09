from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models.runtime_models import models_for_session


class DpopProofError(ValueError):
    pass


def b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def b64url_decode(value: str) -> bytes:
    if not value or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid base64url value")
    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if b64url_encode(decoded) != value:
        raise ValueError("Non-canonical base64url value")
    return decoded


def jwk_thumbprint(jwk: dict) -> str:
    if (
        not isinstance(jwk, dict)
        or set(jwk) != {"kty", "crv", "x", "y"}
        or jwk.get("kty") != "EC"
        or jwk.get("crv") != "P-256"
    ):
        raise DpopProofError("invalid_dpop_jwk")
    try:
        x = b64url_decode(jwk["x"])
        y = b64url_decode(jwk["y"])
        if len(x) != 32 or len(y) != 32:
            raise ValueError("Invalid P-256 coordinate length")
        ec.EllipticCurvePublicNumbers(
            int.from_bytes(x, "big"),
            int.from_bytes(y, "big"),
            ec.SECP256R1(),
        ).public_key()
    except (TypeError, ValueError) as exc:
        raise DpopProofError("invalid_dpop_jwk") from exc
    canonical = json.dumps(
        {"crv": "P-256", "kty": "EC", "x": jwk["x"], "y": jwk["y"]},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return b64url_encode(hashlib.sha256(canonical).digest())


def _json_object(segment: str) -> dict:
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON member")
            result[key] = value
        return result

    decoded = json.loads(b64url_decode(segment).decode("utf-8"), object_pairs_hook=unique_pairs)
    if not isinstance(decoded, dict):
        raise ValueError("Expected object")
    return decoded


def normalize_htu(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise DpopProofError("invalid_dpop_htu")
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/", "", ""))


def verify_dpop_proof(
    db: Session,
    proof: str,
    *,
    method: str,
    url: str,
    expected_thumbprint: str | None = None,
    access_token: str | None = None,
    now: datetime | None = None,
) -> tuple[str, dict]:
    if db.info.get("aeroguard_runtime_profile") != "central":
        raise DpopProofError("central_runtime_required")
    if not isinstance(proof, str) or len(proof) > 16_384:
        raise DpopProofError("invalid_dpop_proof")
    segments = proof.split(".")
    if len(segments) != 3 or any(not item for item in segments):
        raise DpopProofError("invalid_dpop_proof")
    try:
        header = _json_object(segments[0])
        claims = _json_object(segments[1])
        signature = b64url_decode(segments[2])
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DpopProofError("invalid_dpop_proof") from exc
    if (
        set(header) != {"typ", "alg", "jwk"}
        or header.get("typ") != "dpop+jwt"
        or header.get("alg") != "ES256"
    ):
        raise DpopProofError("invalid_dpop_header")
    jwk = header["jwk"]
    thumbprint = jwk_thumbprint(jwk)
    if expected_thumbprint and thumbprint != expected_thumbprint:
        raise DpopProofError("dpop_key_mismatch")
    if not isinstance(claims, dict) or set(claims) - {
        "jti",
        "htm",
        "htu",
        "iat",
        "ath",
        "nonce",
    }:
        raise DpopProofError("invalid_dpop_claims")
    jti = claims.get("jti")
    issued_at = claims.get("iat")
    if (
        not isinstance(jti, str)
        or not 16 <= len(jti) <= 200
        or not re.fullmatch(r"[A-Za-z0-9._~-]+", jti)
        or isinstance(issued_at, bool)
        or not isinstance(issued_at, int)
        or claims.get("htm") != method.upper()
    ):
        raise DpopProofError("invalid_dpop_claims")
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    if abs(current_time.timestamp() - issued_at) > 300:
        raise DpopProofError("dpop_iat_out_of_range")
    if normalize_htu(claims.get("htu", "")) != normalize_htu(url):
        raise DpopProofError("dpop_htu_mismatch")
    if access_token is None:
        if "ath" in claims:
            raise DpopProofError("unexpected_dpop_ath")
    else:
        expected_ath = b64url_encode(hashlib.sha256(access_token.encode("ascii")).digest())
        if claims.get("ath") != expected_ath:
            raise DpopProofError("dpop_ath_mismatch")
    try:
        if len(signature) != 64:
            raise ValueError("Invalid ES256 signature length")
        public_numbers = ec.EllipticCurvePublicNumbers(
            int.from_bytes(b64url_decode(jwk["x"]), "big"),
            int.from_bytes(b64url_decode(jwk["y"]), "big"),
            ec.SECP256R1(),
        )
        public_key = public_numbers.public_key()
        der_signature = encode_dss_signature(
            int.from_bytes(signature[:32], "big"),
            int.from_bytes(signature[32:], "big"),
        )
        signing_input = f"{segments[0]}.{segments[1]}".encode("ascii")
        public_key.verify(der_signature, signing_input, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as exc:
        raise DpopProofError("invalid_dpop_signature") from exc
    except (TypeError, ValueError) as exc:
        raise DpopProofError("invalid_dpop_proof") from exc

    models = models_for_session(db)
    db.query(models.CentralDpopProof).filter(
        models.CentralDpopProof.expires_at <= current_time
    ).delete(synchronize_session=False)
    db.add(
        models.CentralDpopProof(
            proof_id=uuid.uuid4(),
            thumbprint=thumbprint,
            jti=jti,
            expires_at=current_time + timedelta(minutes=10),
        )
    )
    try:
        db.flush()
    except IntegrityError as exc:
        raise DpopProofError("dpop_proof_replayed") from exc
    return thumbprint, claims
