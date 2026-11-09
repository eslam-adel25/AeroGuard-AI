import logging
import os
import re
import uuid
from datetime import datetime
from typing import Optional, Dict, Any
from ..repositories.ai_repository import AIRepository
from ..websocket.manager import manager
from ..models.runtime_models import models_for_session
from ..core.tenant import tenant_owner_filter
from ..core.runtime_paths import get_upload_subdirectory

UPLOAD_DIR = get_upload_subdirectory("ai_events")
logger = logging.getLogger(__name__)


def _safe_filename_component(value: Optional[str]) -> str:
    if not value:
        return "unknown"
    normalized = re.sub(r"[^A-Za-z0-9]+", "_", value.strip())
    normalized = normalized.strip("_")
    return normalized or "unknown"


def build_screenshot_filename(
    camera_name: Optional[str],
    detection_type: str,
    when: datetime,
) -> str:
    camera_part = _safe_filename_component(camera_name or "camera")
    type_part = _safe_filename_component(detection_type or "alert")
    timestamp = when.strftime("%Y-%m-%d_%H-%M-%S")
    return f"{camera_part}_{type_part}_{timestamp}.jpg"


class AIService:
    def __init__(self, db_session):
        self.repo = AIRepository(db_session)
        self.Camera = models_for_session(db_session).Camera

    def _save_screenshot(
        self,
        image_bytes: bytes,
        camera_name: Optional[str] = None,
        detection_type: str = "event",
        when: Optional[datetime] = None,
    ) -> str:
        when = when or datetime.utcnow()
        filename = build_screenshot_filename(camera_name, detection_type, when)
        path = str(UPLOAD_DIR / filename)
        if os.path.exists(path):
            unique_suffix = uuid.uuid4().hex[:8]
            filename = f"{os.path.splitext(filename)[0]}_{unique_suffix}.jpg"
            path = str(UPLOAD_DIR / filename)
        with open(path, "wb") as f:
            f.write(image_bytes)
        return path

    def register_event(
        self,
        camera_id: str,
        detection_type: str,
        severity: str,
        confidence: Optional[float] = None,
        track_id: Optional[str] = None,
        user_id: Optional[str] = None,
        owner_id: Optional[str] = None,
        customer_profile_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        screenshot_bytes: Optional[bytes] = None,
        broadcast: bool = True,
    ):
        if getattr(self.repo.db, "info", {}).get("aeroguard_runtime_profile") == "local":
            from ..services.local_entitlement import require_feature

            identity = {
                "user_id": str(user_id or owner_id),
                "role": None,
                "customer_profile_id": customer_profile_id,
            }
            models = models_for_session(self.repo.db)
            user = (
                self.repo.db.query(models.User)
                .filter(models.User.user_id == identity["user_id"])
                .first()
            )
            identity["role"] = getattr(user, "local_role", None)
            require_feature(self.repo.db, identity, "alerts")
        payload = {
            "camera_id": camera_id,
            "detected_by": user_id or owner_id,
            "detection_type": detection_type,
            "severity": severity,
            "confidence": confidence,
            "metadata": metadata or {},
        }
        camera = None
        if hasattr(self.repo, "db") and hasattr(self.repo.db, "query"):
            camera_query = self.repo.db.query(self.Camera).filter(
                self.Camera.camera_id == camera_id
            )
            if customer_profile_id:
                camera_query = camera_query.filter(
                    tenant_owner_filter(
                        self.Camera,
                        self.repo.db,
                        customer_profile_id,
                        self.Camera.owner_id,
                    )
                )
            elif owner_id is not None:
                camera_query = camera_query.filter(self.Camera.owner_id == owner_id)
            camera = camera_query.first()
        if not camera:
            raise ValueError("Camera not found or customer membership mismatch")
        audience_customer_profile_id = customer_profile_id
        if audience_customer_profile_id is None:
            audience_customer_profile_id = getattr(
                camera, "customer_profile_id", None
            )
            if audience_customer_profile_id is None:
                camera_owner = getattr(camera, "owner", None)
                from ..core.tenant import customer_profile_for_user

                profile = (
                    customer_profile_for_user(camera_owner)
                    if camera_owner is not None
                    else None
                )
                if profile is not None:
                    audience_customer_profile_id = profile.customer_profile_id
        if audience_customer_profile_id is None:
            raise PermissionError("Camera has no verified customer membership")
        payload["customer_profile_id"] = getattr(
            camera, "customer_profile_id", None
        )
        if track_id is not None:
            try:
                payload["track_id"] = str(track_id)
                # Only keep UUID-compatible values; otherwise leave it unset.
                import uuid
                uuid.UUID(str(track_id))
            except Exception:
                payload["track_id"] = None
        if screenshot_bytes:
            try:
                camera_name = getattr(camera, "camera_name", None) if camera else None
                path = self._save_screenshot(
                    screenshot_bytes,
                    camera_name=camera_name,
                    detection_type=detection_type,
                    when=datetime.utcnow(),
                )
                payload["screenshot_path"] = path
            except Exception:
                logger.exception("Failed to persist AI event screenshot")
                payload["screenshot_path"] = None
        ev = self.repo.create_event(payload)
        if broadcast:
            # send websocket notification (non-blocking callers should await if needed)
            try:
                import asyncio
                asyncio.create_task(manager.broadcast(
                    {
                        "event": "ai_event",
                        "data": {
                            "event_id": str(ev.event_id),
                            "camera_id": str(ev.camera_id),
                            "detection_type": ev.detection_type,
                            "severity": ev.severity,
                            "confidence": ev.confidence,
                            "created_at": ev.created_at.isoformat(),
                            "screenshot": ev.screenshot_path,
                        }
                    },
                    audience_customer_profile_id=(
                        str(audience_customer_profile_id)
                        if audience_customer_profile_id
                        else None
                    ),
                ))
            except Exception:
                # if websocket manager unavailable, continue silently
                pass
        return ev

    async def attach_screenshot(self, event_id: str, image_bytes: bytes):
        ev = self.repo.get_event(event_id)
        if not ev:
            return ev
        notify_event = not ev.screenshot_path

        camera = None
        if hasattr(self.repo, "db") and hasattr(self.repo.db, "query"):
            try:
                camera = self.repo.db.query(self.Camera).filter(self.Camera.camera_id == ev.camera_id).first()
            except Exception:
                camera = None

        try:
            path = self._save_screenshot(
                image_bytes,
                camera_name=getattr(camera, "camera_name", None) if camera else None,
                detection_type=ev.detection_type,
                when=datetime.utcnow(),
            )
        except Exception:
            logger.exception("Failed to persist AI event screenshot")
            return ev

        metadata = dict(ev.event_metadata or {})
        metadata.pop("_pending_screenshot", None)
        screenshot_paths = list(metadata.get("screenshot_paths") or [])
        if ev.screenshot_path and ev.screenshot_path not in screenshot_paths:
            screenshot_paths.append(ev.screenshot_path)
        screenshot_paths.append(path)
        metadata["screenshot_paths"] = screenshot_paths
        ev = self.repo.update_event(
            str(ev.event_id),
            screenshot_path=path,
            event_metadata=metadata,
        )
        if ev is None:
            logger.error("Failed to update AI event %s with screenshot path", event_id)
            return None

        if notify_event:
            try:
                await manager.broadcast(
                    {
                        "event": "ai_event",
                        "data": {
                            "event_id": str(ev.event_id),
                            "camera_id": str(ev.camera_id),
                            "detection_type": ev.detection_type,
                            "severity": ev.severity,
                            "confidence": ev.confidence,
                            "created_at": ev.created_at.isoformat(),
                            "screenshot": ev.screenshot_path,
                        }
                    },
                    audience_customer_profile_id=(
                        str(getattr(camera, "customer_profile_id", None))
                        if getattr(camera, "customer_profile_id", None)
                        else None
                    ),
                )
            except Exception:
                pass
        return ev
        