from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.tenant import customer_profile_for_user
from ..core.security import create_access_token, verify_token
from ..models.runtime_models import models_for_session
from . import license_authority, license_signing
from . import revocation
from .dpop import DpopProofError, b64url_encode, jwk_thumbprint, verify_dpop_proof


DESKTOP_CLIENT_ID = "aeroguard-desktop"
DESKTOP_ACCESS_SCOPE = "desktop:local-exchange"
LOCAL_RUNTIME_AUDIENCE = "urn:aeroguard:local-runtime"
_URLSAFE_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class DesktopAuthError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _central_models(db: Session):
    if db.info.get("aeroguard_runtime_profile") != "central":
        raise DesktopAuthError("CENTRAL_RUNTIME_REQUIRED", "Central runtime required", 404)
    return models_for_session(db)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def central_origin() -> str:
    development_value = (os.getenv("AEROGUARD_DEV_CENTRAL_ORIGIN") or "").strip()
    if development_value:
        environment = (
            os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or ""
        ).strip().lower()
        try:
            development = urlsplit(development_value)
            development_port = development.port
        except ValueError as exc:
            raise DesktopAuthError(
                "CENTRAL_ORIGIN_NOT_CONFIGURED",
                "The development Central origin must be http://127.0.0.1:8000 and is allowed only in development",
                503,
            ) from exc
        if (
            environment == "development"
            and development.scheme == "http"
            and development.hostname == "127.0.0.1"
            and development_port == 8000
            and not development.username
            and not development.password
            and development.path in {"", "/"}
            and not development.query
            and not development.fragment
        ):
            return "http://127.0.0.1:8000"
        raise DesktopAuthError(
            "CENTRAL_ORIGIN_NOT_CONFIGURED",
            "The development Central origin must be http://127.0.0.1:8000 and is allowed only in development",
            503,
        )

    value = (os.getenv("AEROGUARD_CENTRAL_ORIGIN") or "").strip()
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise DesktopAuthError(
            "CENTRAL_ORIGIN_NOT_CONFIGURED",
            "A trusted HTTPS Central origin is not configured",
            503,
        ) from exc
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        if os.getenv("AEROGUARD_TEST_ALLOW_HTTP_ORIGIN") == "1":
            parsed = urlsplit(value)
            if parsed.scheme == "http" and parsed.hostname:
                return f"http://{parsed.netloc}"
        raise DesktopAuthError(
            "CENTRAL_ORIGIN_NOT_CONFIGURED",
            "A trusted HTTPS Central origin is not configured",
            503,
        )
    return f"https://{parsed.netloc}"


def _validate_redirect_uri(value: str) -> str:
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError as exc:
        raise DesktopAuthError("INVALID_REDIRECT_URI", "Redirect URI is invalid", 400) from exc
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or not port
        or parsed.username
        or parsed.password
        or parsed.path != "/oauth/callback"
        or parsed.query
        or parsed.fragment
    ):
        raise DesktopAuthError(
            "INVALID_REDIRECT_URI",
            "Only an ephemeral 127.0.0.1 OAuth callback URI is allowed",
            400,
        )
    return value


def _validate_pkce(state: str, challenge: str, method: str) -> None:
    if (
        method != "S256"
        or not _URLSAFE_RE.fullmatch(state)
        or not 43 <= len(state) <= 128
        or not _URLSAFE_RE.fullmatch(challenge)
        or len(challenge) != 43
    ):
        raise DesktopAuthError("INVALID_PKCE_REQUEST", "PKCE S256 is required", 400)


def _validate_identity(db: Session, user, *, require_license: bool = True):
    models = _central_models(db)
    role = user.role.role_name if user.role else None
    if role == "Owner":
        raise DesktopAuthError(
            "NO_ELIGIBLE_CUSTOMER_PROFILE",
            "Platform Owners cannot connect to a customer Desktop",
            403,
        )
    if (user.status or "").strip().lower() != "active":
        raise DesktopAuthError("USER_DISABLED", "User account is disabled", 403)
    profile = customer_profile_for_user(user)
    if profile is None:
        raise DesktopAuthError(
            "NO_ELIGIBLE_CUSTOMER_PROFILE",
            "No eligible customer profile is associated with this user",
            403,
        )
    if profile.account_status == "INACTIVE":
        raise DesktopAuthError("ACCOUNT_DISABLED", "Customer account is disabled", 403)
    if profile.account_status != "ACTIVE" or profile.workflow_status != "PLATFORM_CUSTOMER":
        raise DesktopAuthError("ACCOUNT_NOT_APPROVED", "Customer account is not approved", 403)
    if role not in {"Admin", "Administrator", "Officer"}:
        raise DesktopAuthError(
            "NO_ELIGIBLE_CUSTOMER_PROFILE",
            "Customer access is required",
            403,
        )
    if (
        (os.getenv("REQUIRE_EMAIL_VERIFICATION") or "").strip().lower()
        in {"1", "true", "yes", "on"}
        and not user.is_verified
    ):
        raise DesktopAuthError("ACCOUNT_NOT_APPROVED", "Email is not verified", 403)
    license_record = license_authority.effective_license(db, profile.customer_profile_id)
    if license_record is None and require_license:
        raise DesktopAuthError(
            "SUBSCRIPTION_LICENSE_NOT_ACTIVE",
            "An active subscription and license are required",
            403,
        )
    subscription = None
    if license_record is not None:
        subscription = (
            db.query(models.CustomerSubscription)
            .filter(
                models.CustomerSubscription.subscription_id == license_record.subscription_id,
                models.CustomerSubscription.status == "active",
            )
            .first()
        )
    if require_license and subscription is None:
        raise DesktopAuthError(
            "SUBSCRIPTION_LICENSE_NOT_ACTIVE",
            "An active subscription and license are required",
            403,
        )
    return profile, role, license_record


def _audit(db: Session, models, actor_id, action: str, details: dict) -> None:
    db.add(
        models.ActivityLog(
            user_id=actor_id,
            event_type=action,
            details=details,
        )
    )


def _validate_device_jwk(jwk: dict) -> str:
    try:
        return jwk_thumbprint(jwk)
    except DpopProofError as exc:
        raise DesktopAuthError("INVALID_DEVICE_KEY", "Device public key is invalid", 422) from exc


def _quota_check(db: Session, models, profile_id, thumbprint: str):
    license_record = license_authority.effective_license(db, profile_id)
    if license_record is None:
        raise DesktopAuthError(
            "SUBSCRIPTION_LICENSE_NOT_ACTIVE",
            "An active subscription and license are required",
            403,
        )
    existing = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.customer_profile_id == profile_id,
            models.CentralDevice.thumbprint == thumbprint,
        )
        .with_for_update()
        .first()
    )
    if existing is not None:
        if existing.status != "active":
            raise DesktopAuthError("DEVICE_REVOKED", "This device has been revoked", 403)
        return existing, license_record.max_device_count
    profile = (
        db.query(models.CustomerProfile)
        .filter(models.CustomerProfile.customer_profile_id == profile_id)
        .with_for_update()
        .first()
    )
    if profile is None:
        raise DesktopAuthError("NO_ELIGIBLE_CUSTOMER_PROFILE", "Customer profile is unavailable", 403)
    active_count = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.customer_profile_id == profile_id,
            models.CentralDevice.status == "active",
        )
        .count()
    )
    limit = license_record.max_device_count
    if limit is not None and active_count >= limit:
        raise DesktopAuthError(
            "DEVICE_LIMIT_REACHED",
            "Deactivate an existing device or ask the Owner to adjust the subscription",
            409,
        )
    return None, limit


def authorize_desktop(
    db: Session,
    user,
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    code_challenge_method: str,
    device_public_jwk: dict,
    display_name: str,
    platform: str,
    app_version: str,
) -> str:
    models = _central_models(db)
    if client_id != DESKTOP_CLIENT_ID:
        raise DesktopAuthError("INVALID_CLIENT", "OAuth client is not registered", 400)
    redirect_uri = _validate_redirect_uri(redirect_uri)
    _validate_pkce(state, code_challenge, code_challenge_method)
    issuer = central_origin()
    profile, _role, _license = _validate_identity(db, user)
    thumbprint = _validate_device_jwk(device_public_jwk)
    existing = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.customer_profile_id == profile.customer_profile_id,
            models.CentralDevice.thumbprint == thumbprint,
        )
        .first()
    )
    if existing and existing.status != "active":
        raise DesktopAuthError("DEVICE_REVOKED", "This device has been revoked", 403)
    if not existing:
        _quota_check(db, models, profile.customer_profile_id, thumbprint)
    code = secrets.token_urlsafe(32)
    now = _now()
    db.add(
        models.CentralOAuthCode(
            authorization_id=uuid.uuid4(),
            code_hash=_sha256(code),
            client_id=client_id,
            redirect_uri=redirect_uri,
            state_hash=_sha256(state),
            code_challenge=code_challenge,
            user_id=user.user_id,
            customer_profile_id=profile.customer_profile_id,
            device_public_jwk=device_public_jwk,
            device_thumbprint=thumbprint,
            display_name=display_name.strip(),
            platform=platform,
            app_version=app_version.strip(),
            expires_at=now + timedelta(minutes=2),
        )
    )
    _audit(
        db,
        models,
        user.user_id,
        "desktop_authorization_requested",
        {
            "customer_profile_id": str(profile.customer_profile_id),
            "device_thumbprint": thumbprint,
        },
    )
    db.commit()
    callback_query = urlencode(
        {
            "code": code,
            "state": state,
            "iss": issuer,
        }
    )
    return urlunsplit(
        (
            urlsplit(redirect_uri).scheme,
            urlsplit(redirect_uri).netloc,
            urlsplit(redirect_uri).path,
            callback_query,
            "",
        )
    )


def _dpop_for_request(
    db: Session,
    proof: str | None,
    *,
    method: str,
    path: str,
    expected_thumbprint: str | None = None,
    access_token: str | None = None,
) -> str:
    if not proof:
        raise DesktopAuthError("DPOP_PROOF_REQUIRED", "A DPoP proof is required", 401)
    try:
        thumbprint, _claims = verify_dpop_proof(
            db,
            proof,
            method=method,
            url=f"{central_origin()}{path}",
            expected_thumbprint=expected_thumbprint,
            access_token=access_token,
        )
        return thumbprint
    except DpopProofError as exc:
        status = 409 if str(exc) == "dpop_proof_replayed" else 401
        raise DesktopAuthError(str(exc).upper(), "DPoP proof is invalid", status) from exc


def exchange_authorization_code(
    db: Session,
    *,
    client_id: str,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    state: str,
    proof: str | None,
) -> dict:
    models = _central_models(db)
    if client_id != DESKTOP_CLIENT_ID:
        raise DesktopAuthError("INVALID_CLIENT", "OAuth client is not registered", 400)
    _validate_redirect_uri(redirect_uri)
    if not _URLSAFE_RE.fullmatch(code_verifier) or not 43 <= len(code_verifier) <= 128:
        raise DesktopAuthError("INVALID_CODE_VERIFIER", "PKCE verifier is invalid", 400)
    code_record = (
        db.query(models.CentralOAuthCode)
        .filter(models.CentralOAuthCode.code_hash == _sha256(code))
        .with_for_update()
        .first()
    )
    if code_record is None:
        raise DesktopAuthError("INVALID_AUTHORIZATION_CODE", "Authorization code is invalid", 400)
    if code_record.consumed_at is not None:
        raise DesktopAuthError("AUTHORIZATION_CODE_REPLAYED", "Authorization code was already used", 400)
    now = _now()
    if _aware(code_record.expires_at) <= now:
        raise DesktopAuthError("AUTHORIZATION_CODE_EXPIRED", "Authorization code has expired", 400)
    if (
        code_record.client_id != client_id
        or code_record.redirect_uri != redirect_uri
        or not hmac.compare_digest(code_record.state_hash, _sha256(state))
    ):
        raise DesktopAuthError("AUTHORIZATION_REQUEST_MISMATCH", "Authorization request does not match", 400)
    actual_challenge = b64url_encode(hashlib.sha256(code_verifier.encode("ascii")).digest())
    if not hmac.compare_digest(code_record.code_challenge, actual_challenge):
        raise DesktopAuthError("INVALID_CODE_VERIFIER", "PKCE verifier does not match", 400)
    _dpop_for_request(
        db,
        proof,
        method="POST",
        path="/api/v1/oauth/token",
        expected_thumbprint=code_record.device_thumbprint,
    )
    user = db.query(models.User).filter(models.User.user_id == code_record.user_id).first()
    if user is None:
        raise DesktopAuthError("USER_DISABLED", "User account is unavailable", 403)
    profile, role, license_record = _validate_identity(db, user)
    if profile.customer_profile_id != code_record.customer_profile_id:
        raise DesktopAuthError("NO_ELIGIBLE_CUSTOMER_PROFILE", "Customer account changed", 403)
    device, _limit = _quota_check(
        db,
        models,
        profile.customer_profile_id,
        code_record.device_thumbprint,
    )
    is_new_device = device is None
    if is_new_device:
        device = models.CentralDevice(
            device_id=uuid.uuid4(),
            customer_profile_id=profile.customer_profile_id,
            user_id=user.user_id,
            public_jwk=code_record.device_public_jwk,
            thumbprint=code_record.device_thumbprint,
            display_name=code_record.display_name,
            platform=code_record.platform,
            app_version=code_record.app_version,
            status="active",
            last_seen_at=now,
        )
        db.add(device)
        db.flush()
    else:
        device.user_id = user.user_id
        device.display_name = code_record.display_name
        device.platform = code_record.platform
        device.app_version = code_record.app_version
        device.last_seen_at = now
    code_record.consumed_at = now
    family_id = uuid.uuid4()
    refresh_token = secrets.token_urlsafe(48)
    db.add(
        models.RefreshToken(
            user_id=user.user_id,
            token=_sha256(refresh_token),
            expires_at=now + timedelta(days=7),
            revoked=False,
            user_agent="AeroGuard Desktop",
            operating_system=code_record.platform,
            browser="AeroGuard Desktop",
            device_category="desktop",
            device_type="AeroGuard Desktop",
            device_model=code_record.display_name,
            token_family_id=family_id,
            central_device_id=device.device_id,
            key_thumbprint=device.thumbprint,
        )
    )
    access_token = _issue_desktop_access_token(
        user,
        role,
        profile.customer_profile_id,
        device.device_id,
        device.thumbprint,
        license_record.entitlement_version,
    )
    _audit(
        db,
        models,
        user.user_id,
        "desktop_device_registered" if is_new_device else "desktop_device_authenticated",
        {
            "device_id": str(device.device_id),
            "customer_profile_id": str(profile.customer_profile_id),
            "device_thumbprint": device.thumbprint,
        },
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DesktopAuthError(
            "DEVICE_LIMIT_REACHED",
            "Device could not be registered; deactivate an existing device or request an adjustment",
            409,
        ) from exc
    return {
        "access_token": access_token,
        "token_type": "DPoP",
        "refresh_token": refresh_token,
        "expires_in": 600,
        "device": {
            "device_id": str(device.device_id),
            "display_name": device.display_name,
            "platform": device.platform,
            "app_version": device.app_version,
        },
    }


def _issue_desktop_access_token(
    user,
    role: str,
    profile_id,
    device_id,
    thumbprint: str,
    entitlement_version: int,
) -> str:
    return create_access_token(
        {
            "user_id": str(user.user_id),
            "sub": str(user.user_id),
            "role": role,
            "username": user.username,
            "iss": central_origin(),
            "aud": "aeroguard-desktop",
            "scope": DESKTOP_ACCESS_SCOPE,
            "customer_profile_id": str(profile_id),
            "device_id": str(device_id),
            "cnf": {"jkt": thumbprint},
            "entitlement_version": entitlement_version,
        },
        expires_delta=timedelta(minutes=10),
    )


def _validate_desktop_access(
    db: Session,
    access_token: str,
    *,
    proof: str | None,
    path: str,
    require_license: bool = True,
) -> tuple[dict, str]:
    models = _central_models(db)
    payload = verify_token(access_token, audience="aeroguard-desktop")
    if (
        not payload
        or payload.get("iss") != central_origin()
        or payload.get("aud") != "aeroguard-desktop"
        or payload.get("scope") != DESKTOP_ACCESS_SCOPE
        or not isinstance(payload.get("cnf"), dict)
        or not isinstance(payload["cnf"].get("jkt"), str)
    ):
        raise DesktopAuthError("INVALID_ACCESS_TOKEN", "Desktop access token is invalid", 401)
    thumbprint = _dpop_for_request(
        db,
        proof,
        method="POST",
        path=path,
        expected_thumbprint=payload["cnf"]["jkt"],
        access_token=access_token,
    )
    try:
        user_id = uuid.UUID(str(payload.get("user_id")))
        profile_id = uuid.UUID(str(payload.get("customer_profile_id")))
        device_id = uuid.UUID(str(payload.get("device_id")))
    except (ValueError, TypeError, AttributeError) as exc:
        raise DesktopAuthError("INVALID_ACCESS_TOKEN", "Desktop access token is invalid", 401) from exc
    user = db.query(models.User).filter(models.User.user_id == user_id).first()
    if user is None:
        raise DesktopAuthError("USER_DISABLED", "User account is unavailable", 403)
    profile, _role, license_record = _validate_identity(
        db, user, require_license=require_license
    )
    if profile.customer_profile_id != profile_id:
        raise DesktopAuthError("NO_ELIGIBLE_CUSTOMER_PROFILE", "Customer account changed", 403)
    device = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.device_id == device_id,
            models.CentralDevice.customer_profile_id == profile_id,
        )
        .with_for_update()
        .first()
    )
    if device is None:
        raise DesktopAuthError(
            "DEVICE_NOT_REGISTERED", "Desktop device is not registered", 403
        )
    if device.thumbprint != thumbprint:
        raise DesktopAuthError("DEVICE_IDENTITY_MISMATCH", "Device identity does not match", 403)
    if device.status != "active":
        raise DesktopAuthError("DEVICE_REVOKED", "This device has been revoked", 403)
    return {
        "user": user,
        "profile": profile,
        "device": device,
        "license": license_record,
        "payload": payload,
    }, thumbprint


def create_local_exchange_ticket(
    db: Session,
    *,
    access_token: str,
    proof: str | None,
    device_id,
) -> dict:
    models = _central_models(db)
    identity, _thumbprint = _validate_desktop_access(
        db,
        access_token,
        proof=proof,
        path="/api/v1/oauth/local-ticket",
    )
    if uuid.UUID(str(identity["device"].device_id)) != uuid.UUID(str(device_id)):
        raise DesktopAuthError("DEVICE_IDENTITY_MISMATCH", "Device identity does not match", 403)
    ticket = secrets.token_urlsafe(40)
    now = _now()
    db.add(
        models.CentralLocalExchangeTicket(
            ticket_id=uuid.uuid4(),
            ticket_hash=_sha256(ticket),
            user_id=identity["user"].user_id,
            customer_profile_id=identity["profile"].customer_profile_id,
            device_id=identity["device"].device_id,
            audience=LOCAL_RUNTIME_AUDIENCE,
            expires_at=now + timedelta(seconds=60),
        )
    )
    identity["device"].last_seen_at = now
    _audit(
        db,
        models,
        identity["user"].user_id,
        "desktop_local_exchange_ticket_issued",
        {
            "device_id": str(identity["device"].device_id),
            "customer_profile_id": str(identity["profile"].customer_profile_id),
        },
    )
    db.commit()
    return {"ticket": ticket, "expires_in": 60}


def consume_local_exchange_ticket(
    db: Session,
    *,
    ticket: str,
    proof: str | None,
) -> dict:
    models = _central_models(db)
    ticket_record = (
        db.query(models.CentralLocalExchangeTicket)
        .filter(models.CentralLocalExchangeTicket.ticket_hash == _sha256(ticket))
        .with_for_update()
        .first()
    )
    if ticket_record is None:
        raise DesktopAuthError("INVALID_LOCAL_TICKET", "Local exchange ticket is invalid", 401)
    if ticket_record.consumed_at is not None:
        raise DesktopAuthError("LOCAL_TICKET_REPLAYED", "Local exchange ticket was already used", 401)
    now = _now()
    if _aware(ticket_record.expires_at) <= now or ticket_record.audience != LOCAL_RUNTIME_AUDIENCE:
        raise DesktopAuthError("LOCAL_TICKET_EXPIRED", "Local exchange ticket expired", 401)
    device = (
        db.query(models.CentralDevice)
        .filter(models.CentralDevice.device_id == ticket_record.device_id)
        .with_for_update()
        .first()
    )
    if device is None:
        raise DesktopAuthError("DEVICE_REVOKED", "Device is unavailable", 403)
    _dpop_for_request(
        db,
        proof,
        method="POST",
        path="/api/v1/oauth/local-exchange",
        expected_thumbprint=device.thumbprint,
    )
    user = db.query(models.User).filter(models.User.user_id == ticket_record.user_id).first()
    if user is None:
        raise DesktopAuthError("USER_DISABLED", "User account is unavailable", 403)
    profile, role, _license = _validate_identity(db, user)
    if (
        device.status != "active"
        or device.customer_profile_id != ticket_record.customer_profile_id
        or profile.customer_profile_id != ticket_record.customer_profile_id
    ):
        raise DesktopAuthError("DEVICE_REVOKED", "Device or customer identity is unavailable", 403)
    ticket_record.consumed_at = now
    device.last_seen_at = now
    assertion = license_signing.issue_local_identity_assertion(
        db,
        user_id=user.user_id,
        customer_profile_id=profile.customer_profile_id,
        device_id=device.device_id,
        device_thumbprint=device.thumbprint,
        role=role,
        now=now,
    )
    _audit(
        db,
        models,
        user.user_id,
        "desktop_local_identity_exchanged",
        {
            "device_id": str(device.device_id),
            "customer_profile_id": str(profile.customer_profile_id),
        },
    )
    db.commit()
    return {"assertion": assertion}


def rotate_desktop_refresh_token(
    db: Session,
    *,
    client_id: str,
    refresh_token: str,
    proof: str | None,
) -> dict:
    models = _central_models(db)
    if client_id != DESKTOP_CLIENT_ID:
        raise DesktopAuthError("INVALID_CLIENT", "OAuth client is not registered", 400)
    token_digest = _sha256(refresh_token)
    record = (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token == token_digest)
        .with_for_update()
        .first()
    )
    if record is None or record.token_family_id is None:
        raise DesktopAuthError("INVALID_REFRESH_TOKEN", "Refresh token is invalid", 401)
    if record.revoked:
        db.query(models.RefreshToken).filter(
            models.RefreshToken.token_family_id == record.token_family_id
        ).update({"revoked": True}, synchronize_session=False)
        _audit(
            db,
            models,
            record.user_id,
            "desktop_refresh_token_reuse_detected",
            {
                "device_id": str(record.central_device_id),
                "token_family_id": str(record.token_family_id),
            },
        )
        db.commit()
        raise DesktopAuthError("REFRESH_TOKEN_REUSED", "Refresh token reuse was detected", 401)
    now = _now()
    if _aware(record.expires_at) <= now:
        record.revoked = True
        db.commit()
        raise DesktopAuthError("REFRESH_TOKEN_EXPIRED", "Refresh token has expired", 401)
    if record.central_device_id is None or record.key_thumbprint is None:
        raise DesktopAuthError("DEVICE_IDENTITY_MISMATCH", "Refresh token is not device-bound", 401)
    _dpop_for_request(
        db,
        proof,
        method="POST",
        path="/api/v1/oauth/refresh",
        expected_thumbprint=record.key_thumbprint,
    )
    user = db.query(models.User).filter(models.User.user_id == record.user_id).first()
    if user is None:
        raise DesktopAuthError("USER_DISABLED", "User account is unavailable", 403)
    profile, role, license_record = _validate_identity(db, user)
    device = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.device_id == record.central_device_id,
            models.CentralDevice.customer_profile_id == profile.customer_profile_id,
        )
        .with_for_update()
        .first()
    )
    if device is None or device.status != "active":
        raise DesktopAuthError("DEVICE_REVOKED", "This device has been revoked", 403)
    if device.thumbprint != record.key_thumbprint:
        raise DesktopAuthError("DEVICE_IDENTITY_MISMATCH", "Device key does not match", 403)
    record.revoked = True
    next_refresh_token = secrets.token_urlsafe(48)
    db.add(
        models.RefreshToken(
            user_id=user.user_id,
            token=_sha256(next_refresh_token),
            expires_at=now + timedelta(days=7),
            revoked=False,
            user_agent=record.user_agent,
            operating_system=record.operating_system,
            browser=record.browser,
            device_category=record.device_category,
            device_type=record.device_type,
            device_model=record.device_model,
            token_family_id=record.token_family_id,
            central_device_id=device.device_id,
            key_thumbprint=device.thumbprint,
        )
    )
    device.last_seen_at = now
    access_token = _issue_desktop_access_token(
        user,
        role,
        profile.customer_profile_id,
        device.device_id,
        device.thumbprint,
        license_record.entitlement_version,
    )
    _audit(
        db,
        models,
        user.user_id,
        "desktop_refresh_token_rotated",
        {"device_id": str(device.device_id)},
    )
    db.commit()
    return {
        "access_token": access_token,
        "token_type": "DPoP",
        "refresh_token": next_refresh_token,
        "expires_in": 600,
    }


def revoke_refresh_family(db: Session, *, refresh_token: str, proof: str | None) -> None:
    models = _central_models(db)
    record = (
        db.query(models.RefreshToken)
        .filter(models.RefreshToken.token == _sha256(refresh_token))
        .with_for_update()
        .first()
    )
    if record is None or record.token_family_id is None:
        return
    if record.key_thumbprint:
        _dpop_for_request(
            db,
            proof,
            method="POST",
            path="/api/v1/oauth/revoke",
            expected_thumbprint=record.key_thumbprint,
        )
    db.query(models.RefreshToken).filter(
        models.RefreshToken.token_family_id == record.token_family_id
    ).update({"revoked": True}, synchronize_session=False)
    _audit(
        db,
        models,
        record.user_id,
        "desktop_refresh_family_revoked",
        {
            "device_id": str(record.central_device_id),
            "token_family_id": str(record.token_family_id),
        },
    )
    db.commit()


def list_customer_devices(db: Session, profile_id):
    models = _central_models(db)
    quota = license_authority.central_device_quota(db, profile_id)
    items = (
        db.query(models.CentralDevice)
        .filter(models.CentralDevice.customer_profile_id == profile_id)
        .order_by(models.CentralDevice.created_at.desc())
        .all()
    )
    active_count = sum(1 for device in items if device.status == "active")
    return items, quota, active_count


def revoke_device(
    db: Session,
    device_id,
    actor_id,
    *,
    reason: str,
    customer_profile_id=None,
):
    models = _central_models(db)
    reason = reason.strip()
    if len(reason) < 3:
        raise DesktopAuthError("REVOCATION_REASON_REQUIRED", "Revocation reason is required", 422)
    query = db.query(models.CentralDevice).filter(
        models.CentralDevice.device_id == device_id
    )
    if customer_profile_id is not None:
        query = query.filter(models.CentralDevice.customer_profile_id == customer_profile_id)
    device = query.with_for_update().first()
    if device is None:
        raise DesktopAuthError("DEVICE_NOT_FOUND", "Device was not found", 404)
    if device.status == "revoked":
        raise DesktopAuthError("DEVICE_REVOKED", "Device is already revoked", 409)
    now = _now()
    device.status = "revoked"
    device.revoked_at = now
    device.revoked_by_user_id = actor_id
    device.revocation_reason = reason
    db.query(models.RefreshToken).filter(
        models.RefreshToken.central_device_id == device.device_id
    ).update({"revoked": True}, synchronize_session=False)
    _audit(
        db,
        models,
        actor_id,
        "desktop_device_revoked",
        {
            "device_id": str(device.device_id),
            "customer_profile_id": str(device.customer_profile_id),
            "reason": reason,
        },
    )
    license_record = license_authority.effective_license(db, device.customer_profile_id)
    if license_record is not None:
        revocation.create_event(
            db,
            customer_profile_id=device.customer_profile_id,
            device_id=device.device_id,
            event_type="DEVICE_REVOKED",
            reason_code="device_revoked",
            actor_id=actor_id,
        )
    db.commit()
    db.refresh(device)
    return device


def device_audit_events(db: Session, profile_id):
    models = _central_models(db)
    events = (
        db.query(models.ActivityLog)
        .filter(
            models.ActivityLog.event_type.like("desktop_authorization_%")
            | models.ActivityLog.event_type.like("desktop_device_%")
            | models.ActivityLog.event_type.like("desktop_local_%")
            | models.ActivityLog.event_type.like("desktop_refresh_%")
        )
        .order_by(models.ActivityLog.created_at.desc())
        .limit(200)
        .all()
    )
    target = str(profile_id)
    return [
        event
        for event in events
        if (event.details or {}).get("customer_profile_id") == target
    ]
