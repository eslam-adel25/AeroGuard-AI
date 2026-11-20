import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.v1 import auth
from app.core.security import hash_password
from app.core.auth_middleware import (
    VerifiedCentralIdentity,
    get_authenticated_user,
    resolve_local_identity_projection,
)
from app.core.customer_features import check_camera_quota, has_customer_feature
from app.core.tenant import tenant_member_user_ids
from app.api.v1 import owner as owner_api
from app.models.central import CentralBase
from app.models.base import Base as LegacyBase
from app.models.local import (
    Camera,
    LocalBase,
    LocalCustomerProfile,
    LocalFeatureEntitlement,
    LocalIdentityUser,
)
from app.models.runtime_models import bind_models, models_for_session
from app.repositories.activity_repository import ActivityRepository
from app.repositories.ai_repository import AIRepository
from app.repositories.camera_repository import CameraRepository
from app.repositories.detection_repository import DetectionRepository
from app.repositories.report_repository import ReportRepository
from app.repositories.settings_repository import SettingsRepository
from app.repositories.token_repository import LocalSessionRepository
from app.schemas.schemas import UserLogin, UserRegister


def _session_factory(metadata, profile):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(engine)
    factory = bind_models(
        sessionmaker(autoflush=False, autocommit=False, bind=engine),
        profile,
    )
    return engine, factory


def test_central_login_and_audit_use_central_mappings(monkeypatch):
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    engine, factory = _session_factory(CentralBase.metadata, "central")
    try:
        with factory() as db:
            models = models_for_session(db)
            username = f"central_{uuid.uuid4().hex}"
            registration = auth.register(
                UserRegister(
                    full_name="Central test account",
                    username=username,
                    email=f"{uuid.uuid4().hex}@example.com",
                    password="test-password-123",
                    phone="5550100",
                ),
                db,
            )
            assert registration["requires_verification"] is False
            user = db.query(models.User).filter_by(username=username).one()
            user_id = user.user_id
            response = auth.login(
                UserLogin(username=username, password="test-password-123"),
                db,
            )

            assert response["user"]["user_id"] == user_id
            assert db.query(models.RefreshToken).filter_by(user_id=user_id).count() == 1
            assert db.query(models.ActivityLog).filter_by(user_id=user_id).count() == 1
            listed = owner_api._list_customers(
                db,
                workflow_status="UNREAD",
                account_status="PENDING",
                limit=10,
                offset=0,
            )
            assert listed.total == 1
            profile = user.customer_profile
            db.add(
                models.CustomerFeaturePermission(
                    customer_profile_id=profile.customer_profile_id,
                    feature_key="cameras",
                    is_allowed=True,
                )
            )
            db.commit()
            permissions = owner_api._customer_permissions(db, profile)
            assert permissions.feature_keys == ["cameras"]
            assert models.Camera is None
            assert models.LocalIdentityUser is None
    finally:
        engine.dispose()


def test_central_federated_user_cannot_password_login(monkeypatch):
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    monkeypatch.setattr(auth, "_check_rate_limit", lambda *args: None)
    engine, factory = _session_factory(CentralBase.metadata, "central")
    try:
        assert CentralBase.metadata.tables["users"].c.password_hash.nullable
        assert not LegacyBase.metadata.tables["users"].c.password_hash.nullable
        with factory() as db:
            models = models_for_session(db)
            role = models.Role(role_name="Admin")
            user = models.User(
                full_name="Federated test account",
                username=f"federated_{uuid.uuid4().hex}",
                email=f"{uuid.uuid4().hex}@example.com",
                password_hash=None,
                role=role,
                status="Active",
                is_verified=True,
            )
            db.add(user)
            db.commit()

            with pytest.raises(HTTPException) as error:
                auth.login(
                    UserLogin(username=user.username, password="unused-password"),
                    db,
                )
            assert error.value.status_code == 401
    finally:
        engine.dispose()


def test_legacy_user_with_password_can_still_login(monkeypatch):
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "0")
    monkeypatch.setattr(auth, "_check_rate_limit", lambda *args: None)
    engine, factory = _session_factory(LegacyBase.metadata, "legacy")
    try:
        with factory() as db:
            models = models_for_session(db)
            role = models.Role(role_name="Admin")
            user = models.User(
                full_name="Legacy test account",
                username=f"legacy_{uuid.uuid4().hex}",
                email=f"{uuid.uuid4().hex}@example.com",
                password_hash=hash_password("test-password-123"),
                role=role,
                status="Active",
                is_verified=True,
            )
            db.add(user)
            db.commit()

            response = auth.login(
                UserLogin(username=user.username, password="test-password-123"),
                db,
            )
            assert response["user"]["user_id"] == user.user_id
            assert response["access_token"]
    finally:
        engine.dispose()


def test_local_projection_feature_quota_session_and_auth_boundary():
    engine, factory = _session_factory(LocalBase.metadata, "local")
    try:
        user_id = uuid.uuid4()
        profile_id = uuid.uuid4()
        identity = VerifiedCentralIdentity(
            user_id=user_id,
            customer_profile_id=profile_id,
            local_role="Admin",
            verified_at=datetime.now(timezone.utc),
        )
        with factory() as db:
            profile = LocalCustomerProfile(
                customer_profile_id=profile_id,
                workflow_status="PLATFORM_CUSTOMER",
                account_status="ACTIVE",
                max_camera_count=1,
                entitlement_version=1,
                entitlement_expires_at=datetime.now(timezone.utc)
                + timedelta(hours=1),
            )
            user = LocalIdentityUser(
                user_id=user_id,
                customer_profile_id=profile_id,
                local_role="Admin",
                account_status="ACTIVE",
                is_verified=True,
            )
            db.add_all(
                [
                    profile,
                    user,
                    LocalFeatureEntitlement(
                        customer_profile_id=profile_id,
                        feature_key="cameras",
                        is_allowed=True,
                    ),
                    Camera(
                        camera_name="Local camera",
                        location="Test",
                        stream_url="0",
                        owner_id=user_id,
                        customer_profile_id=profile_id,
                    ),
                ]
            )
            db.commit()

            resolved = resolve_local_identity_projection(db, identity)
            assert resolved["customer_profile_id"] == str(profile_id)
            assert has_customer_feature(db, str(user_id), "Admin", "cameras")
            assert tenant_member_user_ids(db, profile_id).all() == [(user_id,)]
            assert len(
                CameraRepository(db).get_all_cameras(
                    customer_profile_id=profile_id
                )
            ) == 1
            with pytest.raises(HTTPException) as quota_error:
                check_camera_quota(db, str(user_id))
            assert quota_error.value.status_code == 403

            detection = models_for_session(db).Detection(
                camera_id=db.query(Camera.camera_id).one()[0],
                owner_id=user_id,
                customer_profile_id=profile_id,
                detection_type="Person",
                confidence=0.9,
            )
            assert DetectionRepository(db).save_detection(detection) is detection

            camera_id = db.query(Camera.camera_id).one()[0]
            ai_repo = AIRepository(db)
            tracking = ai_repo.create_tracking(camera_id=str(camera_id))
            event = ai_repo.create_event(
                {
                    "camera_id": camera_id,
                    "detected_by": user_id,
                    "customer_profile_id": profile_id,
                    "detection_type": "person",
                    "severity": "Low",
                    "metadata": {},
                }
            )
            report = ReportRepository(db).create_report_record(
                owner_id=str(user_id),
                generated_by=str(user_id),
                title="Local report",
                report_type="custom",
                filters={},
                payload={"summary": {}, "details": []},
                customer_profile_id=str(profile_id),
            )
            local_settings = SettingsRepository(db).create_defaults_for(
                str(user_id)
            )
            assert tracking.customer_profile_id == profile_id
            assert event.event_id is not None
            assert report.owner_id == user_id
            assert local_settings.owner_id == user_id

            local_session = models_for_session(db).LocalSession(
                user_id=user_id,
                token="independent-local-session",
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            )
            saved_session = LocalSessionRepository(db).create(local_session)
            assert saved_session.user_id == user_id

            ActivityRepository(db).log(str(user_id), "local_test_event")
            assert db.query(models_for_session(db).ActivityLog).count() == 1

            user.account_status = "INACTIVE"
            db.commit()
            with pytest.raises(HTTPException) as inactive_error:
                resolve_local_identity_projection(db, identity)
            assert inactive_error.value.status_code == 403
            assert not has_customer_feature(db, str(user_id), "Admin", "cameras")

            with pytest.raises(HTTPException) as activation_error:
                asyncio.run(
                    get_authenticated_user(
                        authorization="Bearer ignored",
                        db=db,
                    )
                )
            assert activation_error.value.status_code == 401
    finally:
        engine.dispose()
