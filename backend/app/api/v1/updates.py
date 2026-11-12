from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, StrictBool, StrictInt, StrictStr, validator
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ...database.session import get_db
from ...models.runtime_models import models_for_session
from ...services import desktop_releases
from ...services.desktop_releases import ReleaseValidationError
from .owner import require_owner


router = APIRouter(tags=["Desktop updates"])
MAX_INGEST_MANIFEST_BYTES = 1024 * 1024


class UpdatePolicyRequest(BaseModel):
    distribution_enabled: StrictBool
    mandatory: StrictBool
    auto_download: StrictBool
    minimum_supported_version: StrictStr | None = None
    check_interval_seconds: StrictInt

    @validator("minimum_supported_version")
    def valid_minimum_version(cls, value):
        if value is not None:
            desktop_releases.parse_version(value)
        return value

    @validator("check_interval_seconds")
    def valid_check_interval(cls, value):
        if not 900 <= value <= 604800:
            raise ValueError("Update check interval must be between 15 minutes and 7 days.")
        return value


class RetractReleaseRequest(BaseModel):
    reason: StrictStr

    @validator("reason")
    def valid_reason(cls, value):
        if not value.strip() or len(value) > 1000:
            raise ValueError("Release retraction reason must contain 1 to 1000 characters.")
        return value.strip()


def _policy_record(db: Session):
    return desktop_releases.ensure_policy(db)


@router.get("/updates/latest")
def get_latest_release(
    platform: str,
    architecture: str,
    channel: str = "stable",
    db: Session = Depends(get_db),
):
    if platform != "win32" or architecture != "x64" or channel not in {"stable", "beta", "internal"}:
        raise HTTPException(status_code=400, detail="Unsupported Desktop update target.")
    models = models_for_session(db)
    policy = db.query(models.CentralUpdatePolicy).filter(
        models.CentralUpdatePolicy.policy_id == 1
    ).first()
    policy_value = desktop_releases.policy_payload(policy)
    release = None
    if policy_value["distributionEnabled"]:
        releases = (
            db.query(models.CentralRelease)
            .filter(
                models.CentralRelease.platform == platform,
                models.CentralRelease.architecture == architecture,
                models.CentralRelease.channel == channel,
                models.CentralRelease.status == "published",
            )
            .all()
        )
        if releases:
            latest = desktop_releases.latest_release(releases)
            release = latest.manifest
            if release["mandatory"] or policy_value["mandatory"]:
                policy_value["autoDownload"] = True
    return {"release": release, "policy": policy_value}


@router.post("/updates/ingest", status_code=201)
async def ingest_verified_release(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    token = authorization.removeprefix("Bearer ").strip() if authorization else None
    try:
        desktop_releases.authenticate_uploader(token)
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_INGEST_MANIFEST_BYTES:
            raise HTTPException(status_code=413, detail="Release manifest exceeds the size limit.")
    try:
        manifest = json.loads(
            bytes(content).decode("utf-8"),
            object_pairs_hook=lambda pairs: _unique_json_members(pairs),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Release manifest must be valid JSON.") from exc
    if not isinstance(manifest, dict):
        raise HTTPException(status_code=422, detail="Release manifest must be a JSON object.")
    try:
        record = await run_in_threadpool(desktop_releases.ingest_release, db, manifest)
    except ReleaseValidationError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "releaseId": str(record.release_id),
        "version": record.version,
        "status": record.status,
    }


def _unique_json_members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member.")
        result[key] = value
    return result


@router.get("/owner/updates/policy")
def get_owner_update_policy(
    _identity: dict = Depends(require_owner),
    db: Session = Depends(get_db),
):
    return desktop_releases.policy_payload(_policy_record(db))


@router.put("/owner/updates/policy")
def set_owner_update_policy(
    payload: UpdatePolicyRequest,
    identity: dict = Depends(require_owner),
    db: Session = Depends(get_db),
):
    if payload.mandatory and not payload.auto_download:
        raise HTTPException(
            status_code=422,
            detail="Mandatory updates must be downloaded automatically.",
        )
    if payload.minimum_supported_version:
        models = models_for_session(db)
        stable_releases = (
            db.query(models.CentralRelease)
            .filter(
                models.CentralRelease.platform == "win32",
                models.CentralRelease.architecture == "x64",
                models.CentralRelease.channel == "stable",
                models.CentralRelease.status == "published",
            )
            .all()
        )
        if not stable_releases or desktop_releases.compare_versions(
            payload.minimum_supported_version,
            desktop_releases.latest_release(stable_releases).version,
        ) > 0:
            raise HTTPException(
                status_code=409,
                detail="Minimum supported version must be an available stable release.",
            )
    policy = _policy_record(db)
    policy.distribution_enabled = payload.distribution_enabled
    policy.mandatory = payload.mandatory
    policy.auto_download = payload.auto_download
    policy.minimum_supported_version = payload.minimum_supported_version
    policy.check_interval_seconds = payload.check_interval_seconds
    policy.updated_at = datetime.now(timezone.utc)
    policy.updated_by_user_id = identity["_user"].user_id
    db.commit()
    return desktop_releases.policy_payload(policy)


@router.get("/owner/updates/releases")
def list_owner_releases(
    _identity: dict = Depends(require_owner),
    db: Session = Depends(get_db),
):
    Release = models_for_session(db).CentralRelease
    records = db.query(Release).order_by(Release.created_at.desc()).limit(500).all()
    return [
        {
            "releaseId": str(item.release_id),
            "version": item.version,
            "platform": item.platform,
            "architecture": item.architecture,
            "channel": item.channel,
            "status": item.status,
            "createdAt": item.created_at,
            "withdrawnAt": item.withdrawn_at,
            "withdrawalReason": item.withdrawal_reason,
        }
        for item in records
    ]


@router.post("/owner/updates/releases/{release_id}/retract")
def retract_owner_release(
    release_id: UUID,
    payload: RetractReleaseRequest,
    identity: dict = Depends(require_owner),
    db: Session = Depends(get_db),
):
    Release = models_for_session(db).CentralRelease
    record = db.query(Release).filter(Release.release_id == release_id).with_for_update().first()
    if record is None:
        raise HTTPException(status_code=404, detail="Release not found.")
    if record.status == "withdrawn":
        return {"releaseId": str(record.release_id), "status": record.status}
    record.status = "withdrawn"
    record.withdrawn_at = datetime.now(timezone.utc)
    record.withdrawn_by_user_id = identity["_user"].user_id
    record.withdrawal_reason = payload.reason
    db.commit()
    return {"releaseId": str(record.release_id), "status": record.status}
