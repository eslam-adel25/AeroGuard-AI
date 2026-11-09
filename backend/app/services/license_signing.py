from __future__ import annotations

import base64
import binascii
import ctypes
import hashlib
import json
import os
import re
import stat
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from ctypes import wintypes

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..models.runtime_models import models_for_session
from .license_verifier import (
    LICENSE_AUDIENCE,
    LICENSE_ISSUER,
    LICENSE_SCHEMA_VERSION,
    LICENSE_TOKEN_TYPE,
    LicenseArtifactClaims,
    LicenseVerificationError,
    validate_license_claims,
    verify_license_artifact as verify_license_artifact_stateless,
)


LOCAL_IDENTITY_AUDIENCE = "urn:aeroguard:local-runtime"
DEFAULT_ARTIFACT_TTL = timedelta(hours=1)
MAX_ARTIFACT_TTL = timedelta(days=1)
_KID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


class SigningKeyError(ValueError):
    def __init__(
        self,
        reason: str,
        message: str,
        status_code: int = 409,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.status_code = status_code


def _validate_claim_policy(claims: LicenseArtifactClaims) -> None:
    try:
        validate_license_claims(claims)
    except LicenseVerificationError as exc:
        raise ValueError(str(exc)) from exc


class SigningKeyProvider(Protocol):
    def store_private_key(self, kid: str, private_key: Ed25519PrivateKey) -> str:
        ...

    def load_private_key(self, provider_reference: str) -> Ed25519PrivateKey:
        ...


class ProtectedFileKeyProvider:
    """Protected key files outside the repository, bound to the Central identity."""

    _REFERENCE_PREFIX = "protected-file:"

    def __init__(self, directory: str | Path | None = None) -> None:
        configured = directory or os.getenv("AEROGUARD_CENTRAL_SIGNING_KEY_DIR")
        if not configured:
            raise SigningKeyError(
                "provider_not_configured",
                "Central signing-key storage is not configured",
                503,
            )
        configured_path = Path(configured).expanduser()
        if not configured_path.is_absolute():
            raise SigningKeyError(
                "provider_path_not_absolute",
                "Signing-key storage path must be absolute",
                503,
            )
        self.directory = configured_path.resolve()
        if self.directory == _REPOSITORY_ROOT or _REPOSITORY_ROOT in self.directory.parents:
            raise SigningKeyError(
                "provider_path_in_repository",
                "Signing-key storage must be outside the repository",
                503,
            )
    def _ensure_secure_directory(self) -> None:
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = self.directory.stat()
        except OSError as exc:
            raise SigningKeyError(
                "provider_unavailable",
                "Protected signing-key storage is unavailable",
                503,
            ) from exc
        if self.directory.is_symlink():
            raise SigningKeyError(
                "provider_invalid_storage",
                "Protected signing-key storage cannot be a symbolic link",
                503,
            )
        if not stat.S_ISDIR(info.st_mode):
            raise SigningKeyError(
                "provider_invalid_storage",
                "Protected signing-key storage is not a directory",
                503,
            )
        if os.name == "posix":
            if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
                raise SigningKeyError(
                    "provider_owner_invalid",
                    "Signing-key storage is not owned by the Central service identity",
                    503,
                )
            try:
                os.chmod(self.directory, 0o700)
                info = self.directory.stat()
            except OSError as exc:
                raise SigningKeyError(
                    "provider_permissions_invalid",
                    "Could not restrict signing-key directory permissions",
                    503,
                ) from exc
            if info.st_mode & 0o077:
                raise SigningKeyError(
                    "provider_permissions_invalid",
                    "Signing-key storage permissions are too broad",
                    503,
                )

    def _key_path(self, kid: str) -> Path:
        if not _KID_PATTERN.fullmatch(kid):
            raise SigningKeyError("invalid_kid", "Invalid signing-key identifier", 422)
        suffix = ".ed25519.pem" if os.name == "posix" else ".ed25519.dpapi"
        return self.directory / f"{kid}{suffix}"

    @staticmethod
    def _windows_protect(data: bytes, *, protect: bool) -> bytes:
        class DataBlob(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_byte)),
            ]

        input_buffer = ctypes.create_string_buffer(data)
        input_blob = DataBlob(
            len(data),
            ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_byte)),
        )
        output_blob = DataBlob()
        crypt32 = ctypes.WinDLL("Crypt32.dll", use_last_error=True)
        if protect:
            transform = crypt32.CryptProtectData
            transform.argtypes = [
                ctypes.POINTER(DataBlob),
                wintypes.LPCWSTR,
                ctypes.POINTER(DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(DataBlob),
            ]
            transform.restype = wintypes.BOOL
            succeeded = transform(
                ctypes.byref(input_blob),
                "AeroGuard Central Ed25519 signing key",
                None,
                None,
                None,
                0x1,
                ctypes.byref(output_blob),
            )
        else:
            transform = crypt32.CryptUnprotectData
            transform.argtypes = [
                ctypes.POINTER(DataBlob),
                ctypes.POINTER(wintypes.LPWSTR),
                ctypes.POINTER(DataBlob),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(DataBlob),
            ]
            transform.restype = wintypes.BOOL
            succeeded = transform(
                ctypes.byref(input_blob),
                None,
                None,
                None,
                None,
                0x1,
                ctypes.byref(output_blob),
            )
        if not succeeded:
            raise SigningKeyError(
                "provider_protection_failed",
                "Windows could not protect or unlock the Central signing key",
                503,
            )
        try:
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            kernel32 = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
            local_free = kernel32.LocalFree
            local_free.argtypes = [ctypes.c_void_p]
            local_free.restype = ctypes.c_void_p
            local_free(output_blob.pbData)

    def store_private_key(self, kid: str, private_key: Ed25519PrivateKey) -> str:
        self._ensure_secure_directory()
        path = self._key_path(kid)
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        stored_data = (
            private_pem
            if os.name == "posix"
            else self._windows_protect(private_pem, protect=True)
        )
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(path, flags, 0o600)
            try:
                if os.name == "posix":
                    os.fchmod(descriptor, 0o600)
                with os.fdopen(descriptor, "wb", closefd=False) as key_file:
                    key_file.write(stored_data)
                    key_file.flush()
                    os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except FileExistsError as exc:
            raise SigningKeyError(
                "provider_reference_exists",
                "Signing-key storage reference already exists",
                409,
            ) from exc
        except OSError as exc:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise SigningKeyError(
                "provider_write_failed",
                "Could not store the Central signing key",
                503,
            ) from exc
        return f"{self._REFERENCE_PREFIX}{kid}"

    def load_private_key(self, provider_reference: str) -> Ed25519PrivateKey:
        if not provider_reference.startswith(self._REFERENCE_PREFIX):
            raise SigningKeyError(
                "provider_reference_invalid",
                "Signing-key provider reference is invalid",
                503,
            )
        kid = provider_reference[len(self._REFERENCE_PREFIX) :]
        self._ensure_secure_directory()
        path = self._key_path(kid)
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        if os.name == "nt" and path.is_symlink():
            raise SigningKeyError(
                "provider_invalid_storage",
                "Signing-key file cannot be a symbolic link",
                503,
            )
        try:
            descriptor = os.open(path, flags)
            try:
                info = os.fstat(descriptor)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or (
                        os.name == "posix"
                        and info.st_mode & 0o077
                    )
                    or (
                        os.name == "posix"
                        and
                        hasattr(os, "geteuid")
                        and info.st_uid != os.geteuid()
                    )
                ):
                    raise SigningKeyError(
                        "provider_permissions_invalid",
                        "Signing-key file permissions or ownership are invalid",
                        503,
                    )
                with os.fdopen(descriptor, "rb", closefd=False) as key_file:
                    stored_data = key_file.read(32_768)
            finally:
                os.close(descriptor)
            pem = (
                stored_data
                if os.name == "posix"
                else self._windows_protect(stored_data, protect=False)
            )
            private_key = serialization.load_pem_private_key(pem, password=None)
        except SigningKeyError:
            raise
        except (OSError, ValueError, TypeError) as exc:
            raise SigningKeyError(
                "provider_read_failed",
                "Could not load the Central signing key",
                503,
            ) from exc
        if not isinstance(private_key, Ed25519PrivateKey):
            raise SigningKeyError(
                "provider_key_type_invalid",
                "Stored signing key is not an Ed25519 private key",
                503,
            )
        return private_key


def _central_models(db: Session):
    if db.info.get("aeroguard_runtime_profile") != "central":
        raise SigningKeyError(
            "central_runtime_required",
            "Signing-key operations require the Central runtime",
            404,
        )
    return models_for_session(db)


def _b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    if not value or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid base64url segment")
    decoded = base64.b64decode(
        value + "=" * (-len(value) % 4),
        altchars=b"-_",
        validate=True,
    )
    if _b64url_encode(decoded) != value:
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


def _public_jwk(public_key: Ed25519PublicKey, kid: str) -> dict[str, Any]:
    raw_key = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {
        "kty": "OKP",
        "crv": "Ed25519",
        "x": _b64url_encode(raw_key),
        "use": "sig",
        "key_ops": ["verify"],
        "alg": "EdDSA",
        "kid": kid,
    }


def _thumbprint(public_jwk: dict[str, Any]) -> str:
    required = {
        "crv": public_jwk["crv"],
        "kty": public_jwk["kty"],
        "x": public_jwk["x"],
    }
    canonical = json.dumps(required, sort_keys=True, separators=(",", ":"))
    return _b64url_encode(hashlib.sha256(canonical.encode("ascii")).digest())


def _public_key_from_jwk(public_jwk: dict[str, Any]) -> Ed25519PublicKey:
    if (
        public_jwk.get("kty") != "OKP"
        or public_jwk.get("crv") != "Ed25519"
        or public_jwk.get("alg") != "EdDSA"
        or public_jwk.get("use") != "sig"
        or public_jwk.get("key_ops") != ["verify"]
        or set(public_jwk) != {"kty", "crv", "x", "use", "key_ops", "alg", "kid"}
        or not isinstance(public_jwk.get("kid"), str)
        or not _KID_PATTERN.fullmatch(public_jwk["kid"])
    ):
        raise SigningKeyError(
            "public_key_metadata_invalid",
            "Registered public-key metadata is invalid",
            503,
        )
    try:
        raw_key = _b64url_decode(public_jwk["x"])
        if len(raw_key) != 32:
            raise ValueError("Invalid Ed25519 public-key length")
        return Ed25519PublicKey.from_public_bytes(raw_key)
    except (ValueError, TypeError, binascii.Error) as exc:
        raise SigningKeyError(
            "public_key_metadata_invalid",
            "Registered public-key metadata is invalid",
            503,
        ) from exc


def _assert_key_pair(
    private_key: Ed25519PrivateKey,
    public_jwk: dict[str, Any],
    thumbprint: str,
) -> None:
    public_key = _public_key_from_jwk(public_jwk)
    private_public = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    registered_public = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    if private_public != registered_public or _thumbprint(public_jwk) != thumbprint:
        raise SigningKeyError(
            "key_pair_mismatch",
            "Signing private key does not match registered public metadata",
            503,
        )


def _validate_key_record(record) -> Ed25519PublicKey:
    if record.algorithm != "EdDSA" or record.public_jwk.get("kid") != record.kid:
        raise SigningKeyError(
            "public_key_metadata_invalid",
            "Registered public-key metadata is invalid",
            503,
        )
    public_key = _public_key_from_jwk(record.public_jwk)
    if _thumbprint(record.public_jwk) != record.thumbprint:
        raise SigningKeyError(
            "public_key_metadata_invalid",
            "Registered public-key thumbprint is invalid",
            503,
        )
    return public_key


def _self_test(private_key: Ed25519PrivateKey, public_key: Ed25519PublicKey) -> None:
    challenge = b"aeroguard-central-ed25519-key-self-test-v1"
    try:
        public_key.verify(private_key.sign(challenge), challenge)
    except InvalidSignature as exc:
        raise SigningKeyError(
            "key_self_test_failed",
            "Signing-key self-test failed",
            503,
        ) from exc


def _audit(db: Session, models, actor_id, action: str, details: dict[str, Any]) -> None:
    db.add(
        models.ActivityLog(
            user_id=actor_id,
            event_type=action,
            details=details,
        )
    )


def _validate_operation_reason(reason: str) -> str:
    normalized = reason.strip()
    if not normalized:
        raise SigningKeyError("reason_required", "An operation reason is required", 422)
    if len(normalized) > 500:
        raise SigningKeyError("reason_too_long", "Operation reason is too long", 422)
    return normalized


def register_pending_signing_key(
    db: Session,
    actor_id,
    *,
    reason: str,
    provider: SigningKeyProvider | None = None,
):
    models = _central_models(db)
    reason = _validate_operation_reason(reason)
    key_provider = provider or ProtectedFileKeyProvider()
    private_key = Ed25519PrivateKey.generate()
    kid = uuid.uuid4().hex
    public_jwk = _public_jwk(private_key.public_key(), kid)
    thumbprint = _thumbprint(public_jwk)
    _self_test(private_key, private_key.public_key())
    provider_reference = key_provider.store_private_key(kid, private_key)
    if not provider_reference or len(provider_reference) > 255:
        raise SigningKeyError(
            "provider_reference_invalid",
            "Signing-key provider returned an invalid reference",
            503,
        )

    try:
        db.rollback()
        new_key = models.CentralSigningKey(
            signing_key_id=uuid.uuid4(),
            kid=kid,
            issuer=LICENSE_ISSUER,
            algorithm="EdDSA",
            public_jwk=public_jwk,
            thumbprint=thumbprint,
            provider_reference=provider_reference,
            status="pending",
            created_by_user_id=actor_id,
        )
        db.add(new_key)
        db.flush()
        _audit(
            db,
            models,
            actor_id,
            "signing_key_generated",
            {"kid": kid, "algorithm": "EdDSA"},
        )
        _audit(
            db,
            models,
            actor_id,
            "signing_key_registered",
            {"kid": kid, "status": "pending", "thumbprint": thumbprint},
        )

        stored_key = key_provider.load_private_key(provider_reference)
        _assert_key_pair(stored_key, public_jwk, thumbprint)
        _self_test(stored_key, _public_key_from_jwk(public_jwk))
        db.commit()
        db.refresh(new_key)
        return new_key
    except SigningKeyError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise SigningKeyError(
            "key_registration_conflict",
            "Signing key could not be registered",
            409,
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise SigningKeyError(
            "registry_unavailable",
            "Central signing-key registry is unavailable",
            503,
        ) from exc


def activate_pending_signing_key(
    db: Session,
    kid: str,
    actor_id,
    *,
    reason: str,
    provider: SigningKeyProvider | None = None,
):
    models = _central_models(db)
    reason = _validate_operation_reason(reason)
    if not _KID_PATTERN.fullmatch(kid):
        raise SigningKeyError("invalid_kid", "Invalid signing-key identifier", 422)
    key_provider = provider or ProtectedFileKeyProvider()
    db.rollback()
    try:
        new_key = (
            db.query(models.CentralSigningKey)
            .filter(
                models.CentralSigningKey.kid == kid,
                models.CentralSigningKey.issuer == LICENSE_ISSUER,
            )
            .with_for_update()
            .first()
        )
        if new_key is None:
            raise SigningKeyError("unknown_kid", "Signing key was not found", 404)
        if new_key.status != "pending":
            raise SigningKeyError(
                "invalid_transition",
                "Only a pending signing key can be activated",
                409,
            )

        stored_key = key_provider.load_private_key(new_key.provider_reference)
        _assert_key_pair(stored_key, new_key.public_jwk, new_key.thumbprint)
        public_key = _public_key_from_jwk(new_key.public_jwk)
        _self_test(stored_key, public_key)

        active_keys = (
            db.query(models.CentralSigningKey)
            .filter(
                models.CentralSigningKey.issuer == LICENSE_ISSUER,
                models.CentralSigningKey.status == "active",
            )
            .with_for_update()
            .all()
        )
        if len(active_keys) > 1:
            raise SigningKeyError(
                "active_key_invariant_broken",
                "More than one active signing key is registered",
                503,
            )

        now = datetime.now(timezone.utc)
        if active_keys:
            old_key = active_keys[0]
            old_key.status = "retired"
            old_key.retired_at = now
            old_key.retired_by_user_id = actor_id
            new_key.replaces_key_id = old_key.signing_key_id
            _audit(
                db,
                models,
                actor_id,
                "signing_key_retired",
                {"kid": old_key.kid, "replacement_kid": kid, "reason": reason},
            )
            db.flush()
        new_key.status = "active"
        new_key.activated_at = now
        new_key.activated_by_user_id = actor_id
        _audit(
            db,
            models,
            actor_id,
            "signing_key_activated",
            {"kid": kid, "algorithm": "EdDSA"},
        )
        _audit(
            db,
            models,
            actor_id,
            "signing_key_rotated",
            {
                "kid": kid,
                "previous_kid": active_keys[0].kid if active_keys else None,
                "reason": reason,
            },
        )
        db.commit()
        db.refresh(new_key)
        return new_key
    except SigningKeyError:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        raise SigningKeyError(
            "concurrent_rotation",
            "Another signing-key rotation changed the active key",
            409,
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise SigningKeyError(
            "registry_unavailable",
            "Central signing-key registry is unavailable",
            503,
        ) from exc


def rotate_signing_key(
    db: Session,
    actor_id,
    *,
    reason: str,
    provider: SigningKeyProvider | None = None,
):
    key_provider = provider or ProtectedFileKeyProvider()
    pending_key = register_pending_signing_key(
        db,
        actor_id,
        reason=reason,
        provider=key_provider,
    )
    return activate_pending_signing_key(
        db,
        pending_key.kid,
        actor_id,
        reason=reason,
        provider=key_provider,
    )


def revoke_signing_key(
    db: Session,
    kid: str,
    actor_id,
    *,
    reason: str,
):
    models = _central_models(db)
    reason = _validate_operation_reason(reason)
    if not _KID_PATTERN.fullmatch(kid):
        raise SigningKeyError("invalid_kid", "Invalid signing-key identifier", 422)
    db.rollback()
    try:
        key_record = (
            db.query(models.CentralSigningKey)
            .filter(
                models.CentralSigningKey.kid == kid,
                models.CentralSigningKey.issuer == LICENSE_ISSUER,
            )
            .with_for_update()
            .first()
        )
        if key_record is None:
            raise SigningKeyError("unknown_kid", "Signing key was not found", 404)
        if key_record.status == "revoked":
            raise SigningKeyError(
                "invalid_transition",
                "Signing key is already revoked",
                409,
            )

        now = datetime.now(timezone.utc)
        previous_status = key_record.status
        key_record.status = "revoked"
        key_record.revoked_at = now
        key_record.revoked_by_user_id = actor_id
        key_record.revocation_reason = reason
        _audit(
            db,
            models,
            actor_id,
            "signing_key_revoked",
            {
                "kid": kid,
                "previous_status": previous_status,
                "reason": reason,
            },
        )
        db.commit()
        db.refresh(key_record)
        return key_record
    except SigningKeyError:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise SigningKeyError(
            "registry_unavailable",
            "Central signing-key registry is unavailable",
            503,
        ) from exc


def record_failed_operation(
    db: Session,
    actor_id,
    *,
    operation: str,
    reason: str,
    kid: str | None = None,
) -> None:
    models = _central_models(db)
    db.rollback()
    details = {"operation": operation, "reason": reason}
    if kid is not None and _KID_PATTERN.fullmatch(kid):
        details["kid"] = kid
    try:
        _audit(
            db,
            models,
            actor_id,
            "signing_key_operation_failed",
            details,
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise SigningKeyError(
            "audit_unavailable",
            "Could not persist the signing-key operation audit event",
            503,
        ) from exc


def list_signing_keys(db: Session):
    models = _central_models(db)
    return (
        db.query(models.CentralSigningKey)
        .filter(models.CentralSigningKey.issuer == LICENSE_ISSUER)
        .order_by(models.CentralSigningKey.created_at.desc())
        .all()
    )


def signing_key_jwks(db: Session) -> dict[str, list[dict[str, Any]]]:
    models = _central_models(db)
    records = (
        db.query(models.CentralSigningKey)
        .filter(
            models.CentralSigningKey.issuer == LICENSE_ISSUER,
            models.CentralSigningKey.status.in_(("active", "retired")),
        )
        .order_by(models.CentralSigningKey.kid.asc())
        .all()
    )
    keys = []
    for record in records:
        public_key = _validate_key_record(record)
        public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        keys.append(dict(record.public_jwk))
    return {"keys": keys}


def _encode_license_jws(
    claims: LicenseArtifactClaims,
    kid: str,
    private_key: Ed25519PrivateKey,
) -> str:
    _validate_claim_policy(claims)
    if hasattr(claims, "model_dump"):
        claims_payload = claims.model_dump(mode="json")
    else:
        claims_payload = json.loads(claims.json())
    return _encode_signed_jws(claims_payload, kid, private_key)


def _encode_signed_jws(
    payload: dict[str, Any],
    kid: str,
    private_key: Ed25519PrivateKey,
) -> str:
    protected_header = {"alg": "EdDSA", "kid": kid, "typ": LICENSE_TOKEN_TYPE}
    header_bytes = json.dumps(
        protected_header,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    payload_bytes = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    protected_segment = _b64url_encode(header_bytes)
    payload_segment = _b64url_encode(payload_bytes)
    signing_input = f"{protected_segment}.{payload_segment}".encode("ascii")
    signature = private_key.sign(signing_input)
    return f"{protected_segment}.{payload_segment}.{_b64url_encode(signature)}"


def issue_local_identity_assertion(
    db: Session,
    *,
    user_id,
    customer_profile_id,
    device_id,
    device_thumbprint: str,
    role: str,
    now: datetime | None = None,
    provider: SigningKeyProvider | None = None,
) -> str:
    if role not in {"Admin", "Administrator", "Officer"}:
        raise SigningKeyError(
            "customer_access_required",
            "Only customer identities can be exchanged to Local",
            403,
        )
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    issued_at = int(current_time.timestamp())
    claims = {
        "iss": LICENSE_ISSUER,
        "aud": LOCAL_IDENTITY_AUDIENCE,
        "sub": str(user_id),
        "customer_profile_id": str(customer_profile_id),
        "device_id": str(device_id),
        "device_thumbprint": device_thumbprint,
        "role": role,
        "jti": str(uuid.uuid4()),
        "iat": issued_at,
        "nbf": issued_at,
        "exp": issued_at + 60,
    }
    key_record, private_key = _load_active_key(db, provider)
    return _encode_signed_jws(claims, key_record.kid, private_key)


def verify_local_identity_assertion(
    token: str,
    jwks: dict[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    if not isinstance(token, str) or len(token) > 16_384:
        raise SigningKeyError("malformed_token", "Malformed Local identity assertion", 401)
    segments = token.split(".")
    if len(segments) != 3 or any(not segment for segment in segments):
        raise SigningKeyError("malformed_token", "Malformed Local identity assertion", 401)
    try:
        protected = _json_without_duplicate_keys(_b64url_decode(segments[0]))
        payload = _json_without_duplicate_keys(_b64url_decode(segments[1]))
        signature = _b64url_decode(segments[2])
    except (ValueError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
        raise SigningKeyError("malformed_token", "Malformed Local identity assertion", 401) from exc
    if (
        set(protected) != {"alg", "kid", "typ"}
        or protected.get("alg") != "EdDSA"
        or protected.get("typ") != LICENSE_TOKEN_TYPE
    ):
        raise SigningKeyError("malformed_header", "Invalid Local identity assertion header", 401)
    kid = protected.get("kid")
    if not isinstance(kid, str) or not _KID_PATTERN.fullmatch(kid):
        raise SigningKeyError("missing_kid", "Local identity assertion has no valid kid", 401)
    keys = jwks.get("keys") if isinstance(jwks, dict) else None
    public_jwk = next(
        (
            key
            for key in keys or []
            if isinstance(key, dict) and key.get("kid") == kid
        ),
        None,
    )
    if public_jwk is None:
        raise SigningKeyError("unknown_kid", "Local identity assertion key is unknown", 401)
    public_key = _public_key_from_jwk(public_jwk)
    try:
        public_key.verify(
            signature,
            f"{segments[0]}.{segments[1]}".encode("ascii"),
        )
    except InvalidSignature as exc:
        raise SigningKeyError("invalid_signature", "Invalid Local identity assertion", 401) from exc
    required = {
        "iss",
        "aud",
        "sub",
        "customer_profile_id",
        "device_id",
        "device_thumbprint",
        "role",
        "jti",
        "iat",
        "nbf",
        "exp",
    }
    if set(payload) != required:
        raise SigningKeyError("invalid_claims", "Invalid Local identity assertion claims", 401)
    try:
        UUID = uuid.UUID
        UUID(payload["sub"])
        UUID(payload["customer_profile_id"])
        UUID(payload["device_id"])
        UUID(payload["jti"])
        if (
            not isinstance(payload["device_thumbprint"], str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", payload["device_thumbprint"])
        ):
            raise ValueError("Invalid device thumbprint")
        issued_at = payload["iat"]
        not_before = payload["nbf"]
        expires_at = payload["exp"]
        if any(isinstance(value, bool) or not isinstance(value, int) for value in (issued_at, not_before, expires_at)):
            raise ValueError("Invalid NumericDate")
    except (ValueError, TypeError, AttributeError) as exc:
        raise SigningKeyError("invalid_claims", "Invalid Local identity assertion claims", 401) from exc
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    current_timestamp = int(current_time.timestamp())
    if (
        payload.get("iss") != LICENSE_ISSUER
        or payload.get("aud") != LOCAL_IDENTITY_AUDIENCE
        or payload.get("role") not in {"Admin", "Administrator", "Officer"}
        or not_before > current_timestamp
        or expires_at <= current_timestamp
        or issued_at > current_timestamp
        or expires_at - issued_at > 60
        or not_before < issued_at
    ):
        raise SigningKeyError("invalid_claims", "Local identity assertion is expired or invalid", 401)
    return payload


def _load_active_key(
    db: Session,
    provider: SigningKeyProvider | None = None,
):
    models = _central_models(db)
    active_keys = (
        db.query(models.CentralSigningKey)
        .filter(
            models.CentralSigningKey.issuer == LICENSE_ISSUER,
            models.CentralSigningKey.status == "active",
        )
        .all()
    )
    if len(active_keys) != 1:
        raise SigningKeyError(
            "active_key_unavailable",
            "Exactly one active Central signing key is required",
            503,
        )
    record = active_keys[0]
    _validate_key_record(record)
    key_provider = provider or ProtectedFileKeyProvider()
    private_key = key_provider.load_private_key(record.provider_reference)
    _assert_key_pair(private_key, record.public_jwk, record.thumbprint)
    return record, private_key


def issue_license_artifact(
    db: Session,
    customer_profile_id,
    *,
    device_id,
    device_thumbprint: str,
    provider: SigningKeyProvider | None = None,
    now: datetime | None = None,
    ttl: timedelta = DEFAULT_ARTIFACT_TTL,
) -> str:
    from . import license_authority

    models = _central_models(db)
    if ttl <= timedelta(0) or ttl > MAX_ARTIFACT_TTL:
        raise SigningKeyError(
            "invalid_artifact_ttl",
            "License artifact lifetime is outside the supported range",
            422,
        )
    license_record = license_authority.effective_license(db, customer_profile_id)
    if license_record is None:
        raise SigningKeyError(
            "license_not_active",
            "Customer has no active Central license",
            409,
        )
    subscription = (
        db.query(models.CustomerSubscription)
        .filter(
            models.CustomerSubscription.subscription_id
            == license_record.subscription_id,
            models.CustomerSubscription.status == "active",
        )
        .first()
    )
    if subscription is None:
        raise SigningKeyError(
            "subscription_not_active",
            "Customer subscription is not active",
            409,
        )
    device = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.device_id == device_id,
            models.CentralDevice.customer_profile_id == customer_profile_id,
            models.CentralDevice.status == "active",
            models.CentralDevice.thumbprint == device_thumbprint,
        )
        .first()
    )
    if device is None:
        raise SigningKeyError(
            "device_identity_mismatch",
            "Registered device identity does not match the customer",
            403,
        )
    effective_features = license_authority.central_feature_keys(
        db, customer_profile_id
    )
    features = sorted(effective_features or set())
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    stable_issue_time = (
        license_record.updated_at
        or license_record.created_at
        or license_record.valid_from
    )
    if stable_issue_time.tzinfo is None:
        stable_issue_time = stable_issue_time.replace(tzinfo=timezone.utc)
    issued_at = int(min(stable_issue_time, current_time).timestamp())
    valid_from = license_record.valid_from
    if valid_from.tzinfo is None:
        valid_from = valid_from.replace(tzinfo=timezone.utc)
    not_before = max(issued_at, int(valid_from.timestamp()))
    expires_at = datetime.fromtimestamp(issued_at, timezone.utc) + ttl
    if license_record.valid_until is not None:
        valid_until = license_record.valid_until
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=timezone.utc)
        expires_at = min(expires_at, valid_until)
    if subscription.end_at is not None:
        subscription_end = subscription.end_at
        if subscription_end.tzinfo is None:
            subscription_end = subscription_end.replace(tzinfo=timezone.utc)
        expires_at = min(expires_at, subscription_end)
    expiration = int(expires_at.timestamp())
    if expiration <= int(current_time.timestamp()):
        license_record.entitlement_version += 1
        license_record.updated_at = current_time
        db.flush()
        issued_at = int(current_time.timestamp())
        not_before = max(issued_at, int(valid_from.timestamp()))
        expires_at = current_time + ttl
        if license_record.valid_until is not None:
            valid_until = license_record.valid_until
            if valid_until.tzinfo is None:
                valid_until = valid_until.replace(tzinfo=timezone.utc)
            expires_at = min(expires_at, valid_until)
        if subscription.end_at is not None:
            subscription_end = subscription.end_at
            if subscription_end.tzinfo is None:
                subscription_end = subscription_end.replace(tzinfo=timezone.utc)
            expires_at = min(expires_at, subscription_end)
        expiration = int(expires_at.timestamp())
        if expiration <= issued_at:
            raise SigningKeyError(
                "license_expired",
                "Central license expires before an artifact can be issued",
                409,
            )

    claims = LicenseArtifactClaims(
        schema_version=LICENSE_SCHEMA_VERSION,
        iss=LICENSE_ISSUER,
        aud=LICENSE_AUDIENCE,
        license_id=license_record.license_id,
        customer_profile_id=license_record.customer_profile_id,
        subscription_id=license_record.subscription_id,
        device_id=device.device_id,
        device_thumbprint=device.thumbprint,
        license_state=license_record.status,
        subscription_state=subscription.status,
        iat=issued_at,
        nbf=not_before,
        exp=expiration,
        jti=uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"aeroguard-license:{license_record.license_id}:{device.device_id}:"
            f"{license_record.entitlement_version}:{issued_at}:{expiration}",
        ),
        camera_quota=license_record.max_camera_count,
        device_quota=license_record.max_device_count,
        features=features,
        entitlement_version=license_record.entitlement_version,
    )
    key_record, private_key = _load_active_key(db, provider)
    return _encode_license_jws(claims, key_record.kid, private_key)


def verify_license_artifact(
    db: Session,
    token: str,
    *,
    now: datetime | None = None,
) -> LicenseArtifactClaims:
    models = _central_models(db)
    try:
        if not isinstance(token, str) or len(token) > 16_384:
            raise ValueError("Malformed license artifact")
        segments = token.split(".")
        if len(segments) != 3 or any(not segment for segment in segments):
            raise ValueError("Malformed license artifact")
        protected = _json_without_duplicate_keys(_b64url_decode(segments[0]))
    except (ValueError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError) as exc:
        raise SigningKeyError(
            "malformed_token",
            "Malformed license artifact",
            401,
        ) from exc
    if protected.get("alg") != "EdDSA":
        raise SigningKeyError(
            "unsupported_algorithm",
            "License artifact algorithm is not supported",
            401,
        )
    kid = protected.get("kid")
    if not isinstance(kid, str) or not _KID_PATTERN.fullmatch(kid):
        raise SigningKeyError("missing_kid", "License artifact has no valid kid", 401)
    key_record = (
        db.query(models.CentralSigningKey)
        .filter(
            models.CentralSigningKey.kid == kid,
            models.CentralSigningKey.issuer == LICENSE_ISSUER,
        )
        .first()
    )
    if key_record is None:
        raise SigningKeyError("unknown_kid", "License artifact key is unknown", 401)
    if key_record.status == "revoked":
        raise SigningKeyError("key_revoked", "License artifact key is revoked", 401)
    if key_record.status not in {"active", "retired"}:
        raise SigningKeyError(
            "key_not_eligible",
            "License artifact key is not eligible for verification",
            401,
        )
    try:
        _validate_key_record(key_record)
        return verify_license_artifact_stateless(
            token,
            {"keys": [dict(key_record.public_jwk)]},
            now=now,
        )
    except LicenseVerificationError as exc:
        reason = "invalid_claims" if exc.reason == "unsupported_schema" else exc.reason
        raise SigningKeyError(reason, str(exc), 401) from exc
