import logging
import json

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ...database.session import get_db
from ...schemas.schemas import (
    SigningKeyResponse,
    SigningKeyRevokeRequest,
    SigningKeyRotateRequest,
)
from ...services import license_signing
from ...services.license_signing import SigningKeyError
from .owner import require_owner


logger = logging.getLogger(__name__)
router = APIRouter(tags=["License signing"])


def _key_response(record) -> SigningKeyResponse:
    return SigningKeyResponse(
        signing_key_id=record.signing_key_id,
        kid=record.kid,
        issuer=record.issuer,
        algorithm=record.algorithm,
        public_jwk=record.public_jwk,
        thumbprint=record.thumbprint,
        status=record.status,
        replaces_key_id=record.replaces_key_id,
        created_by_user_id=record.created_by_user_id,
        activated_by_user_id=record.activated_by_user_id,
        retired_by_user_id=record.retired_by_user_id,
        revoked_by_user_id=record.revoked_by_user_id,
        revocation_reason=record.revocation_reason,
        created_at=record.created_at,
        activated_at=record.activated_at,
        retired_at=record.retired_at,
        revoked_at=record.revoked_at,
    )


def _raise_key_operation_error(
    db: Session,
    identity: dict,
    operation: str,
    error: SigningKeyError,
    kid: str | None = None,
) -> None:
    try:
        license_signing.record_failed_operation(
            db,
            identity["_user"].user_id,
            operation=operation,
            reason=error.reason,
            kid=kid,
        )
    except SigningKeyError:
        logger.exception("Could not audit failed signing-key operation")
        raise HTTPException(
            status_code=503,
            detail="Signing-key operation failed and its audit record could not be saved",
        ) from error
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.reason, "message": str(error)},
    ) from error


@router.get("/.well-known/jwks.json")
def publish_signing_keys(db: Session = Depends(get_db)):
    try:
        jwks = license_signing.signing_key_jwks(db)
    except SigningKeyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return Response(
        content=json.dumps(
            jwks,
            sort_keys=True,
            separators=(",", ":"),
        ),
        media_type="application/jwk-set+json",
        headers={"Cache-Control": "public, max-age=60, must-revalidate"},
    )


@router.get(
    "/owner/signing-keys",
    response_model=list[SigningKeyResponse],
)
def list_owner_signing_keys(
    db: Session = Depends(get_db),
    _identity: dict = Depends(require_owner),
):
    try:
        return [_key_response(record) for record in license_signing.list_signing_keys(db)]
    except SigningKeyError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post(
    "/owner/signing-keys/rotate",
    response_model=SigningKeyResponse,
    status_code=201,
)
def rotate_owner_signing_key(
    payload: SigningKeyRotateRequest,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        record = license_signing.rotate_signing_key(
            db,
            identity["_user"].user_id,
            reason=payload.reason,
        )
    except SigningKeyError as exc:
        _raise_key_operation_error(db, identity, "rotate", exc)
    return _key_response(record)


@router.post(
    "/owner/signing-keys/{kid}/activate",
    response_model=SigningKeyResponse,
)
def activate_owner_signing_key(
    kid: str,
    payload: SigningKeyRotateRequest,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        record = license_signing.activate_pending_signing_key(
            db,
            kid,
            identity["_user"].user_id,
            reason=payload.reason,
        )
    except SigningKeyError as exc:
        _raise_key_operation_error(db, identity, "activate", exc, kid)
    return _key_response(record)


@router.post(
    "/owner/signing-keys/{kid}/revoke",
    response_model=SigningKeyResponse,
)
def revoke_owner_signing_key(
    kid: str,
    payload: SigningKeyRevokeRequest,
    db: Session = Depends(get_db),
    identity: dict = Depends(require_owner),
):
    try:
        record = license_signing.revoke_signing_key(
            db,
            kid,
            identity["_user"].user_id,
            reason=payload.reason,
        )
    except SigningKeyError as exc:
        _raise_key_operation_error(db, identity, "revoke", exc, kid)
    return _key_response(record)
