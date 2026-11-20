from __future__ import annotations

import threading
import time
import asyncio
import os
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from ...core.auth_middleware import get_authenticated_user
from ...core.tenant import customer_profile_for_user
from ...database.session import get_db
from ...models.runtime_models import models_for_session
from ...schemas.schemas import (
    CentralDeviceResponse,
    CustomerDevicesResponse,
    DesktopAuthorizationRequest,
    DesktopAuthorizationResponse,
    LegacyDesktopAuthorizationRequest,
    DesktopLocalExchangeRequest,
    DesktopLocalTicketRequest,
    DesktopLocalTicketResponse,
    DesktopRefreshRequest,
    DesktopTokenRequest,
    DesktopTokenResponse,
    DeviceAuditResponse,
    DeviceRevocationRequest,
    LocalIdentityAssertionResponse,
    OwnerDeviceResponse,
)
from ...services import desktop_authority
from ...services import desktop_authorization_assertions
from ...services.desktop_authority import DesktopAuthError
from ...services import license_authority, license_signing
from ...services.license_signing import SigningKeyError
from ...services import revocation
from .owner import require_owner


router = APIRouter(tags=["Desktop OAuth and devices"])
_license_issue_attempts: dict[str, deque[float]] = defaultdict(deque)
_license_issue_lock = threading.Lock()
_LICENSE_ISSUE_LIMIT = 12
_LICENSE_ISSUE_WINDOW_SECONDS = 60


def _raise_error(error: DesktopAuthError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": str(error)},
    ) from error


def _customer_profile(identity: dict, db: Session):
    user = identity["_user"]
    models = models_for_session(db)
    if identity.get("role") == "Owner":
        raise HTTPException(status_code=403, detail={"code": "CUSTOMER_ACCESS_REQUIRED"})
    profile = customer_profile_for_user(user)
    if profile is None:
        raise HTTPException(
            status_code=403,
            detail={"code": "NO_ELIGIBLE_CUSTOMER_PROFILE"},
        )
    return profile


def _check_license_issue_rate(device_id: str) -> None:
    now = time.monotonic()
    with _license_issue_lock:
        attempts = _license_issue_attempts[device_id]
        while attempts and now - attempts[0] >= _LICENSE_ISSUE_WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= _LICENSE_ISSUE_LIMIT:
            raise HTTPException(
                status_code=429,
                detail={"code": "LICENSE_ISSUE_RATE_LIMITED"},
            )
        attempts.append(now)


def _raise_license_ineligibility(db: Session, profile_id) -> None:
    models = models_for_session(db)
    license_record = (
        db.query(models.CentralLicense)
        .filter(models.CentralLicense.customer_profile_id == profile_id)
        .order_by(
            models.CentralLicense.updated_at.desc(),
            models.CentralLicense.created_at.desc(),
        )
        .first()
    )
    if license_record is None:
        raise HTTPException(
            status_code=403,
            detail={"code": "NO_ACTIVE_SUBSCRIPTION"},
        )
    if license_record.status == "suspended":
        raise HTTPException(
            status_code=403,
            detail={"code": "LICENSE_SUSPENDED"},
        )
    if license_record.status in {"expired", "revoked"}:
        raise HTTPException(
            status_code=403,
            detail={"code": "LICENSE_EXPIRED" if license_record.status == "expired" else "LICENSE_SUSPENDED"},
        )
    subscription = (
        db.query(models.CustomerSubscription)
        .filter(
            models.CustomerSubscription.subscription_id
            == license_record.subscription_id
        )
        .first()
    )
    if subscription is None or subscription.status != "active":
        raise HTTPException(
            status_code=403,
            detail={"code": "SUBSCRIPTION_INACTIVE"},
        )
    now = datetime.now(timezone.utc)
    valid_until = license_record.valid_until
    if valid_until is not None:
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=timezone.utc)
        if valid_until <= now:
            raise HTTPException(
                status_code=403,
                detail={"code": "LICENSE_EXPIRED"},
            )
    raise HTTPException(
        status_code=403,
        detail={"code": "NO_ACTIVE_SUBSCRIPTION"},
    )


@router.post("/desktop/license")
def issue_desktop_license(
    authorization: str | None = Header(default=None),
    dpop: str | None = Header(default=None, alias="DPoP"),
    db: Session = Depends(get_db),
):
    if not authorization or not authorization.startswith("DPoP "):
        raise HTTPException(
            status_code=401,
            detail={"code": "DPoP_ACCESS_TOKEN_REQUIRED"},
        )
    access_token = authorization.split(" ", 1)[1].strip()
    try:
        trusted, _thumbprint = desktop_authority._validate_desktop_access(
            db,
            access_token,
            proof=dpop,
            path="/api/v1/desktop/license",
            require_license=False,
        )
    except DesktopAuthError as exc:
        _raise_error(exc)

    profile = trusted["profile"]
    device = trusted["device"]
    user = trusted["user"]
    _check_license_issue_rate(str(device.device_id))
    if trusted["license"] is None:
        _raise_license_ineligibility(db, profile.customer_profile_id)

    try:
        artifact = license_signing.issue_license_artifact(
            db,
            profile.customer_profile_id,
            device_id=device.device_id,
            device_thumbprint=device.thumbprint,
        )
    except SigningKeyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.reason},
        ) from exc

    claims = license_signing.verify_license_artifact(db, artifact)
    desktop_authority._audit(
        db,
        models_for_session(db),
        user.user_id,
        "desktop_license_issued",
        {
            "license_id": str(claims.license_id),
            "device_id": str(device.device_id),
            "entitlement_version": claims.entitlement_version,
        },
    )
    db.commit()
    return {"artifact": artifact}


@router.post(
    "/oauth/authorize",
    response_model=DesktopAuthorizationResponse,
)
def authorize_desktop(
    payload: DesktopAuthorizationRequest,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    try:
        authorization = payload.dict()
        if db.info.get("aeroguard_runtime_profile") == "legacy":
            redirect_uri = desktop_authorization_assertions.authorize_via_central(
                db,
                identity["_user"].user_id,
                authorization,
            )
        else:
            redirect_uri = desktop_authority.authorize_desktop(
                db,
                identity["_user"],
                client_id=payload.client_id,
                redirect_uri=payload.redirect_uri,
                state=payload.state,
                code_challenge=payload.code_challenge,
                code_challenge_method=payload.code_challenge_method,
                device_public_jwk=payload.device_public_jwk,
                display_name=payload.display_name,
                platform=payload.platform,
                app_version=payload.app_version,
            )
        return DesktopAuthorizationResponse(redirect_uri=redirect_uri)
    except DesktopAuthError as exc:
        _raise_error(exc)


@router.post(
    "/oauth/authorize/legacy",
    response_model=DesktopAuthorizationResponse,
)
def authorize_desktop_from_legacy(
    payload: LegacyDesktopAuthorizationRequest,
    db: Session = Depends(get_db),
):
    if db.info.get("aeroguard_runtime_profile") != "central":
        _raise_error(
            DesktopAuthError("CENTRAL_RUNTIME_REQUIRED", "Central runtime required", 404)
        )
    authorization = payload.dict(exclude={"assertion"})
    try:
        claims = desktop_authorization_assertions.verify_assertion(
            payload.assertion,
            authorization,
        )
        desktop_authorization_assertions.consume_jti(db, claims)
        models = models_for_session(db)
        user = (
            db.query(models.User)
            .filter(models.User.user_id == claims["sub"])
            .first()
        )
        if user is None:
            _raise_error(
                DesktopAuthError(
                    "UNKNOWN_CENTRAL_USER",
                    "The authorized user is not present in Central",
                    403,
                )
            )
        redirect_uri = desktop_authority.authorize_desktop(
            db,
            user,
            client_id=payload.client_id,
            redirect_uri=payload.redirect_uri,
            state=payload.state,
            code_challenge=payload.code_challenge,
            code_challenge_method=payload.code_challenge_method,
            device_public_jwk=payload.device_public_jwk,
            display_name=payload.display_name,
            platform=payload.platform,
            app_version=payload.app_version,
        )
        return DesktopAuthorizationResponse(redirect_uri=redirect_uri)
    except DesktopAuthError as exc:
        _raise_error(exc)


@router.post(
    "/oauth/token",
    response_model=DesktopTokenResponse,
)
def exchange_desktop_code(
    payload: DesktopTokenRequest,
    dpop: str | None = Header(default=None, alias="DPoP"),
    db: Session = Depends(get_db),
):
    if payload.grant_type != "authorization_code":
        raise HTTPException(
            status_code=400,
            detail={"code": "UNSUPPORTED_GRANT_TYPE"},
        )
    try:
        return desktop_authority.exchange_authorization_code(
            db,
            client_id=payload.client_id,
            code=payload.code,
            redirect_uri=payload.redirect_uri,
            code_verifier=payload.code_verifier,
            state=payload.state,
            proof=dpop,
        )
    except DesktopAuthError as exc:
        _raise_error(exc)


@router.post(
    "/oauth/refresh",
    response_model=DesktopTokenResponse,
)
def refresh_desktop_token(
    payload: DesktopRefreshRequest,
    dpop: str | None = Header(default=None, alias="DPoP"),
    db: Session = Depends(get_db),
):
    if payload.grant_type != "refresh_token":
        raise HTTPException(
            status_code=400,
            detail={"code": "UNSUPPORTED_GRANT_TYPE"},
        )
    try:
        return desktop_authority.rotate_desktop_refresh_token(
            db,
            client_id=payload.client_id,
            refresh_token=payload.refresh_token,
            proof=dpop,
        )
    except DesktopAuthError as exc:
        _raise_error(exc)


@router.post("/oauth/revoke", status_code=status.HTTP_204_NO_CONTENT)
def revoke_desktop_token_family(
    payload: DesktopRefreshRequest,
    dpop: str | None = Header(default=None, alias="DPoP"),
    db: Session = Depends(get_db),
):
    try:
        desktop_authority.revoke_refresh_family(
            db,
            refresh_token=payload.refresh_token,
            proof=dpop,
        )
    except DesktopAuthError as exc:
        _raise_error(exc)
    return None


@router.post(
    "/oauth/local-ticket",
    response_model=DesktopLocalTicketResponse,
)
def issue_local_ticket_for_device(
    payload: DesktopLocalTicketRequest,
    authorization: str | None = Header(default=None),
    dpop: str | None = Header(default=None, alias="DPoP"),
    db: Session = Depends(get_db),
):
    if not authorization or not authorization.startswith("DPoP "):
        raise HTTPException(status_code=401, detail={"code": "DPoP_ACCESS_TOKEN_REQUIRED"})
    access_token = authorization.split(" ", 1)[1].strip()
    try:
        return desktop_authority.create_local_exchange_ticket(
            db,
            access_token=access_token,
            proof=dpop,
            device_id=payload.device_id,
        )
    except DesktopAuthError as exc:
        _raise_error(exc)


@router.post("/oauth/revocation-ticket")
def issue_revocation_ticket(
    authorization: str | None = Header(default=None),
    dpop: str | None = Header(default=None, alias="DPoP"),
    db: Session = Depends(get_db),
):
    if not authorization or not authorization.startswith("DPoP "):
        raise HTTPException(status_code=401, detail={"code": "DPoP_ACCESS_TOKEN_REQUIRED"})
    try:
        trusted, _ = desktop_authority._validate_desktop_access(
            db,
            authorization.split(" ", 1)[1].strip(),
            proof=dpop,
            path="/api/v1/oauth/revocation-ticket",
            require_license=False,
        )
        return {"ticket": revocation.issue_ticket(
            db,
            customer_profile_id=trusted["profile"].customer_profile_id,
            device_id=trusted["device"].device_id,
        )}
    except (DesktopAuthError, revocation.RevocationError) as exc:
        if isinstance(exc, DesktopAuthError):
            _raise_error(exc)
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc


@router.websocket("/desktop/revocations/connect")
async def revocation_socket(websocket: WebSocket, db: Session = Depends(get_db)):
    origin = websocket.headers.get("origin")
    configured = (os.getenv("AEROGUARD_DESKTOP_ORIGIN") or "").strip()
    if configured and origin != configured:
        await websocket.close(code=1008)
        return
    ticket = websocket.headers.get("x-aeroguard-revocation-ticket")
    try:
        customer_id, device_id = revocation.consume_ticket(db, ticket or "")
        connection_id = uuid.uuid4()
        revocation.acquire_connection(
            db,
            customer_profile_id=customer_id,
            device_id=device_id,
            connection_id=connection_id,
        )
    except revocation.RevocationError:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        while True:
            if not revocation.renew_connection(
                db,
                device_id=device_id,
                connection_id=connection_id,
            ):
                await websocket.close(code=1012)
                return
            delivered = False
            for event in revocation.pending_events(db, device_id):
                if not revocation.begin_delivery(
                    db,
                    event_id=event.event_id,
                    device_id=device_id,
                    connection_id=connection_id,
                ):
                    continue
                delivered = True
                try:
                    await websocket.send_json(
                        {
                            "protocol_version": 1,
                            "type": "SIGNED_REVOCATION_EVENT",
                            "event": event.signed_event,
                        }
                    )
                except Exception:
                    revocation.record_failure(
                        db,
                        event_id=event.event_id,
                        device_id=device_id,
                        connection_id=connection_id,
                        error_code="WSS_SEND_FAILED",
                        retryable=True,
                    )
                    raise
                try:
                    message = await asyncio.wait_for(websocket.receive_json(), timeout=15)
                except asyncio.TimeoutError:
                    revocation.record_failure(
                        db,
                        event_id=event.event_id,
                        device_id=device_id,
                        connection_id=connection_id,
                        error_code="ACK_TIMEOUT",
                        retryable=True,
                    )
                    continue
                if not isinstance(message, dict) or message.get("event_id") != str(event.event_id):
                    revocation.record_failure(
                        db,
                        event_id=event.event_id,
                        device_id=device_id,
                        connection_id=connection_id,
                        error_code="MALFORMED_ACK",
                        retryable=False,
                    )
                    continue
                if message.get("type") == "EVENT_ACK" and message.get("result") in {"APPLIED", "ALREADY_APPLIED"}:
                    revocation.acknowledge(
                        db,
                        event_id=event.event_id,
                        device_id=device_id,
                        connection_id=connection_id,
                    )
                elif message.get("type") == "EVENT_NACK" and message.get("code") in {
                    "RETRYABLE_ERROR",
                    "INVALID_SIGNATURE",
                    "DEVICE_MISMATCH",
                    "CUSTOMER_MISMATCH",
                    "VERSION_ROLLBACK",
                    "INVALID_EVENT",
                }:
                    revocation.negative_acknowledge(
                        db,
                        event_id=event.event_id,
                        device_id=device_id,
                        connection_id=connection_id,
                        error_code=message["code"],
                        retryable=message["code"] == "RETRYABLE_ERROR",
                    )
                else:
                    revocation.record_failure(
                        db,
                        event_id=event.event_id,
                        device_id=device_id,
                        connection_id=connection_id,
                        error_code="MALFORMED_ACK",
                        retryable=False,
                    )
            if not delivered:
                await asyncio.sleep(2)
    except WebSocketDisconnect:
        return
    finally:
        revocation.release_connection(
            db,
            device_id=device_id,
            connection_id=connection_id,
        )


@router.post(
    "/oauth/local-exchange",
    response_model=LocalIdentityAssertionResponse,
)
def exchange_local_ticket(
    payload: DesktopLocalExchangeRequest,
    dpop: str | None = Header(default=None, alias="DPoP"),
    db: Session = Depends(get_db),
):
    try:
        return desktop_authority.consume_local_exchange_ticket(
            db,
            ticket=payload.ticket,
            proof=dpop or payload.proof,
        )
    except DesktopAuthError as exc:
        _raise_error(exc)


@router.get(
    "/devices/me",
    response_model=CustomerDevicesResponse,
)
def list_customer_devices(
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    profile = _customer_profile(identity, db)
    devices, limit, active_count = desktop_authority.list_customer_devices(
        db, profile.customer_profile_id
    )
    devices = [
        device
        for device in devices
        if device.user_id == identity["_user"].user_id
    ]
    return CustomerDevicesResponse(
        items=[CentralDeviceResponse.model_validate(device) for device in devices],
        effective_device_limit=limit,
        active_device_count=active_count,
    )


@router.delete("/devices/me/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_customer_device(
    device_id: UUID,
    payload: DeviceRevocationRequest,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    profile = _customer_profile(identity, db)
    models = models_for_session(db)
    device = (
        db.query(models.CentralDevice)
        .filter(
            models.CentralDevice.device_id == device_id,
            models.CentralDevice.customer_profile_id == profile.customer_profile_id,
            models.CentralDevice.user_id == identity["_user"].user_id,
        )
        .first()
    )
    if device is None:
        raise HTTPException(status_code=404, detail={"code": "DEVICE_NOT_FOUND"})
    try:
        desktop_authority.revoke_device(
            db,
            device_id,
            identity["_user"].user_id,
            reason=payload.reason,
            customer_profile_id=profile.customer_profile_id,
        )
    except DesktopAuthError as exc:
        _raise_error(exc)
    return None


@router.get(
    "/owner/customers/{customer_profile_id}/devices",
    response_model=CustomerDevicesResponse,
)
def list_owner_customer_devices(
    customer_profile_id: UUID,
    _identity: dict = Depends(require_owner),
    db: Session = Depends(get_db),
):
    devices, limit, active_count = desktop_authority.list_customer_devices(
        db, customer_profile_id
    )
    return CustomerDevicesResponse(
        items=[
            OwnerDeviceResponse.model_validate(device)
            for device in devices
        ],
        effective_device_limit=limit,
        active_device_count=active_count,
    )


@router.delete(
    "/owner/devices/{device_id}",
    response_model=OwnerDeviceResponse,
)
def revoke_owner_device(
    device_id: UUID,
    payload: DeviceRevocationRequest,
    identity: dict = Depends(require_owner),
    db: Session = Depends(get_db),
):
    try:
        device = desktop_authority.revoke_device(
            db,
            device_id,
            identity["_user"].user_id,
            reason=payload.reason,
        )
        return OwnerDeviceResponse.model_validate(device)
    except DesktopAuthError as exc:
        _raise_error(exc)


@router.get(
    "/owner/customers/{customer_profile_id}/devices/audit",
    response_model=list[DeviceAuditResponse],
)
def list_owner_device_audit(
    customer_profile_id: UUID,
    _identity: dict = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return [
        DeviceAuditResponse(
            id=event.id,
            user_id=event.user_id,
            event_type=event.event_type,
            details=event.details or {},
            created_at=event.created_at,
        )
        for event in desktop_authority.device_audit_events(db, customer_profile_id)
    ]
