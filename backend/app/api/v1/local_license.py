from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, StrictStr
from sqlalchemy.orm import Session

from ...core.auth_middleware import get_authenticated_user
from ...database.session import get_db
from ...services import local_license
from ...services.local_license import LocalLicenseError


router = APIRouter(prefix="/license", tags=["Local license"])


class LicenseSynchronizationRequest(BaseModel):
    artifact: StrictStr = Field(min_length=32, max_length=16_384)

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


class RevocationEventRequest(BaseModel):
    signed_event: StrictStr = Field(min_length=32, max_length=16_384)

    if hasattr(BaseModel, "model_validate"):
        model_config = {"extra": "forbid"}
    else:
        class Config:
            extra = "forbid"


def _ensure_local_desktop(request: Request, db: Session, identity: dict) -> None:
    if db.info.get("aeroguard_runtime_profile") != "local":
        raise HTTPException(status_code=404, detail={"code": "LOCAL_RUNTIME_REQUIRED"})
    client_host = request.client.host if request.client else ""
    if client_host not in {"127.0.0.1", "::1", "testclient"}:
        raise HTTPException(status_code=403, detail={"code": "LOOPBACK_ACCESS_REQUIRED"})
    if identity.get("role") not in {"Admin", "Administrator", "Officer"}:
        raise HTTPException(status_code=403, detail={"code": "CUSTOMER_ACCESS_REQUIRED"})


def _raise_license_error(error: LocalLicenseError) -> None:
    retryable = error.state in {"CENTRAL_UNAVAILABLE", "STORAGE_ERROR"}
    if retryable:
        code = 503
    elif error.state in {"CUSTOMER_MISMATCH", "DEVICE_MISMATCH"}:
        code = 403
    elif error.state == "VERSION_ROLLBACK":
        code = 409
    else:
        code = 401
    raise HTTPException(
        status_code=code,
        detail={
            "code": error.code,
            "status": error.state,
            "nack_code": error.state,
            "result": "RETRYABLE_ERROR" if retryable else "REJECTED",
        },
    ) from error


@router.get("/status")
def get_license_status(
    request: Request,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    _ensure_local_desktop(request, db, identity)
    try:
        return local_license.license_status(db, identity)
    except LocalLicenseError as exc:
        _raise_license_error(exc)


@router.get("/policy")
def get_license_policy(
    request: Request,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    _ensure_local_desktop(request, db, identity)
    try:
        return local_license.evaluate_policy(db, identity)
    except LocalLicenseError as exc:
        _raise_license_error(exc)


@router.post("/policy/central-unavailable")
def record_central_unavailable(
    request: Request,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    _ensure_local_desktop(request, db, identity)
    try:
        return local_license.mark_central_unavailable(db, identity)
    except LocalLicenseError as exc:
        _raise_license_error(exc)


@router.post("/synchronize")
def synchronize_license(
    payload: LicenseSynchronizationRequest,
    request: Request,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    _ensure_local_desktop(request, db, identity)
    try:
        return local_license.synchronize_license(db, payload.artifact, identity)
    except LocalLicenseError as exc:
        _raise_license_error(exc)


@router.post("/revocation")
def apply_revocation(
    payload: RevocationEventRequest,
    request: Request,
    identity: dict = Depends(get_authenticated_user),
    db: Session = Depends(get_db),
):
    _ensure_local_desktop(request, db, identity)
    try:
        return local_license.apply_revocation(db, payload.signed_event, identity)
    except LocalLicenseError as exc:
        _raise_license_error(exc)
