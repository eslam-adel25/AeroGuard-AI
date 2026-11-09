import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import CheckConstraint, UniqueConstraint, create_engine, inspect
from sqlalchemy.orm import configure_mappers

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.models.base import Base as LegacyBase
from app.models.central import (
    CENTRAL_TABLES,
    ActivityLog as CentralActivityLog,
    CentralBase,
    CustomerFeaturePermission,
    CustomerProfile,
    EmailVerificationToken,
    RefreshToken as CentralRefreshToken,
    Role,
    User,
    central_registry,
)
from app.models.local import (
    LOCAL_TABLES,
    AIEvent,
    ActivityLog as LocalActivityLog,
    Camera,
    Detection,
    LocalBase,
    LocalCustomerProfile,
    LocalFeatureEntitlement,
    LocalIdentityUser,
    LocalSession,
    Report,
    RestrictedZone,
    SystemSettings,
    Tracking,
    UserSettings,
    local_registry,
)
from app.models.models import Base


EXPECTED_LEGACY_TABLES = {
    "roles",
    "users",
    "customer_profiles",
    "customer_feature_permissions",
    "system_settings",
    "cameras",
    "restricted_zones",
    "detections",
    "email_verifications",
    "refresh_tokens",
    "activity_logs",
    "user_settings",
    "reports",
    "trackings",
    "ai_events",
}

EXPECTED_LOCAL_TABLES = {
    "system_settings",
    "cameras",
    "restricted_zones",
    "detections",
    "user_settings",
    "reports",
    "trackings",
    "ai_events",
    "activity_logs",
    "local_sessions",
    "local_customer_profiles",
    "local_identity_users",
    "local_feature_entitlements",
    "local_license_states",
    "local_revocation_events",
}


def _assert_fk_closure(metadata):
    table_names = set(metadata.tables)
    for table in metadata.tables.values():
        for constraint in table.foreign_key_constraints:
            for foreign_key in constraint.elements:
                target_table = foreign_key.target_fullname.split(".")[-2]
                assert target_table in table_names, (
                    table.name,
                    foreign_key.target_fullname,
                )


def test_central_and_local_registries_have_independent_metadata():
    assert central_registry is not local_registry
    assert central_registry.metadata is CentralBase.metadata
    assert local_registry.metadata is LocalBase.metadata
    assert CentralBase.metadata is not LocalBase.metadata
    assert CentralBase.registry is central_registry
    assert LocalBase.registry is local_registry


def test_profile_metadata_owns_only_approved_tables():
    assert set(CentralBase.metadata.tables) == set(CENTRAL_TABLES)
    assert set(LocalBase.metadata.tables) == EXPECTED_LOCAL_TABLES
    assert set(LOCAL_TABLES) <= EXPECTED_LOCAL_TABLES
    assert "password_hash" not in LocalIdentityUser.__table__.c
    assert "token" not in LocalIdentityUser.__table__.c
    assert "owner_notes" not in LocalCustomerProfile.__table__.c
    assert "rejected_by_user_id" not in LocalCustomerProfile.__table__.c


def test_legacy_metadata_and_import_paths_remain_combined():
    assert Base is LegacyBase
    assert set(LegacyBase.metadata.tables) == EXPECTED_LEGACY_TABLES
    from app.models.models import (
        AIEvent as LegacyAIEvent,
        ActivityLog as LegacyActivityLog,
        Camera as LegacyCamera,
        CustomerProfile as LegacyCustomerProfile,
        Detection as LegacyDetection,
        EmailVerificationToken as LegacyEmailVerificationToken,
        RefreshToken as LegacyRefreshToken,
        Report as LegacyReport,
        RestrictedZone as LegacyRestrictedZone,
        Role as LegacyRole,
        SystemSettings as LegacySystemSettings,
        Tracking as LegacyTracking,
        User as LegacyUser,
        UserSettings as LegacyUserSettings,
    )

    assert LegacyRole.__table__.metadata is LegacyBase.metadata
    assert LegacyUser.__table__.metadata is LegacyBase.metadata
    assert LegacyCustomerProfile.__table__.metadata is LegacyBase.metadata
    assert LegacyEmailVerificationToken.__table__.metadata is LegacyBase.metadata
    assert LegacyRefreshToken.__table__.metadata is LegacyBase.metadata
    assert LegacyActivityLog.__table__.metadata is LegacyBase.metadata
    assert LegacySystemSettings.__table__.metadata is LegacyBase.metadata
    assert LegacyCamera.__table__.metadata is LegacyBase.metadata
    assert LegacyRestrictedZone.__table__.metadata is LegacyBase.metadata
    assert LegacyDetection.__table__.metadata is LegacyBase.metadata
    assert LegacyTracking.__table__.metadata is LegacyBase.metadata
    assert LegacyAIEvent.__table__.metadata is LegacyBase.metadata
    assert LegacyReport.__table__.metadata is LegacyBase.metadata
    assert LegacyUserSettings.__table__.metadata is LegacyBase.metadata
    assert CentralRefreshToken.__table__ is not LegacyRefreshToken.__table__
    assert LocalSession.__table__.name == "local_sessions"


def test_central_and_local_foreign_keys_are_closed_over_their_metadata():
    _assert_fk_closure(CentralBase.metadata)
    _assert_fk_closure(LocalBase.metadata)
    assert {
        target.split(".")[-2]
        for table in CentralBase.metadata.tables.values()
        for constraint in table.foreign_key_constraints
        for target in (element.target_fullname for element in constraint.elements)
    } <= set(CentralBase.metadata.tables)
    assert {
        target.split(".")[-2]
        for table in LocalBase.metadata.tables.values()
        for constraint in table.foreign_key_constraints
        for target in (element.target_fullname for element in constraint.elements)
    } <= set(LocalBase.metadata.tables)
    assert LocalBase.metadata.tables["cameras"].c.owner_id.foreign_keys
    assert LocalBase.metadata.tables["cameras"].c.customer_profile_id.foreign_keys
    assert not any(
        target.startswith(("users.", "customer_profiles."))
        for table in LocalBase.metadata.tables.values()
        for constraint in table.foreign_key_constraints
        for target in (element.target_fullname for element in constraint.elements)
    )


def test_projection_ids_and_surveillance_relationships_are_preserved():
    from app.models.models import CustomerProfile as LegacyCustomerProfile
    from app.models.models import User as LegacyUser

    assert (
        type(LocalIdentityUser.__table__.c.user_id.type)
        is type(LegacyUser.__table__.c.user_id.type)
    )
    assert (
        LocalIdentityUser.__table__.c.user_id.type.as_uuid
        == LegacyUser.__table__.c.user_id.type.as_uuid
    )
    assert (
        type(LocalCustomerProfile.__table__.c.customer_profile_id.type)
        is type(LegacyCustomerProfile.__table__.c.customer_profile_id.type)
    )
    assert LocalIdentityUser.__table__.c.user_id.primary_key
    assert LocalCustomerProfile.__table__.c.customer_profile_id.primary_key
    assert LocalSession.__table__.c.user_id.foreign_keys
    assert LocalActivityLog.__table__.c.user_id.foreign_keys
    assert CentralActivityLog.__table__.metadata is CentralBase.metadata
    assert LocalActivityLog.__table__.metadata is LocalBase.metadata

    central_registry.configure()
    local_registry.configure()
    configure_mappers()

    assert Camera.zones.property.mapper.class_ is RestrictedZone
    assert Camera.detections.property.mapper.class_ is Detection
    assert Camera.ai_events.property.mapper.class_ is AIEvent
    assert AIEvent.camera.property.mapper.class_ is Camera
    assert AIEvent.owner.property.mapper.class_ is LocalIdentityUser
    assert Tracking.__table__.c.camera_id.foreign_keys
    assert AIEvent.__table__.c.track_id.foreign_keys
    assert AIEvent.__table__.c.camera_id.foreign_keys
    assert Report.owner.property.mapper.class_ is LocalIdentityUser
    assert LocalIdentityUser.__table__.c.customer_profile_id.foreign_keys
    assert LocalFeatureEntitlement.__table__.c.customer_profile_id.foreign_keys


def test_profile_table_copies_preserve_legacy_columns_and_local_composite_keys():
    from app.models import models as legacy

    def default_signature(default):
        if default is None:
            return None
        argument = default.arg
        if callable(argument):
            return ("callable", argument.__module__, argument.__qualname__)
        return ("value", str(argument))

    column_copies = (
        (legacy.Role, Role),
        (legacy.User, User),
        (legacy.CustomerProfile, CustomerProfile),
        (legacy.CustomerFeaturePermission, CustomerFeaturePermission),
        (legacy.EmailVerificationToken, EmailVerificationToken),
        (legacy.RefreshToken, CentralRefreshToken),
        (legacy.ActivityLog, CentralActivityLog),
        (legacy.SystemSettings, SystemSettings),
        (legacy.Camera, Camera),
        (legacy.RestrictedZone, RestrictedZone),
        (legacy.Detection, Detection),
        (legacy.UserSettings, UserSettings),
        (legacy.Report, Report),
        (legacy.Tracking, Tracking),
        (legacy.AIEvent, AIEvent),
        (legacy.RefreshToken, LocalSession),
    )
    for source_model, copied_model in column_copies:
        source_columns = source_model.__table__.columns
        copied_columns = copied_model.__table__.columns
        local_only_columns = (
            {"crowd_density_threshold"}
            if copied_model is Camera
            else (
                {"central_device_id", "device_thumbprint"}
                if copied_model is LocalSession
                else set()
            )
        )
        central_only_columns = (
            {"token_family_id", "central_device_id", "key_thumbprint"}
            if copied_model is CentralRefreshToken
            else set()
        )
        assert set(copied_columns.keys()) == (
            set(source_columns.keys()) | local_only_columns | central_only_columns
        )
        for column_name in source_columns.keys():
            source_column = source_columns[column_name]
            copied_column = copied_columns[column_name]
            assert type(copied_column.type) is type(source_column.type)
            assert copied_column.nullable == source_column.nullable
            assert copied_column.primary_key == source_column.primary_key
            assert default_signature(copied_column.default) == default_signature(
                source_column.default
            )
            assert default_signature(
                copied_column.server_default
            ) == default_signature(source_column.server_default)
        for column_name in local_only_columns:
            local_column = copied_columns[column_name]
            expected_type = (
                "Integer" if column_name == "crowd_density_threshold" else "String"
            )
            assert type(local_column.type).__name__ == expected_type
            assert local_column.nullable
            assert local_column.default is None
            assert local_column.server_default is None
        if copied_model is CentralRefreshToken:
            assert copied_columns.token_family_id.nullable
            assert copied_columns.central_device_id.nullable
            assert copied_columns.central_device_id.foreign_keys
            assert type(copied_columns.key_thumbprint.type).__name__ == "String"
            assert copied_columns.key_thumbprint.nullable
        source_indexes = {
            (
                (
                    index.name.replace("refresh_tokens", "local_sessions")
                    if copied_model is LocalSession
                    else index.name
                ),
                tuple(column.name for column in index.columns),
                index.unique,
            )
            for index in source_model.__table__.indexes
        }
        if copied_model is CentralRefreshToken:
            source_indexes |= {
                (
                    "ix_refresh_tokens_token_family_id",
                    ("token_family_id",),
                    False,
                ),
                (
                    "ix_refresh_tokens_central_device_id",
                    ("central_device_id",),
                    False,
                ),
            }
        elif copied_model is LocalSession:
            source_indexes.add(
                (
                    "ix_local_sessions_central_device_id",
                    ("central_device_id",),
                    False,
                )
            )
        copied_indexes = {
            (
                index.name,
                tuple(column.name for column in index.columns),
                index.unique,
            )
            for index in copied_model.__table__.indexes
        }
        assert copied_indexes == source_indexes
        source_uniques = {
            (constraint.name, tuple(column.name for column in constraint.columns))
            for constraint in source_model.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        copied_uniques = {
            (constraint.name, tuple(column.name for column in constraint.columns))
            for constraint in copied_model.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        assert copied_uniques == source_uniques
        source_checks = {
            (constraint.name, str(constraint.sqltext))
            for constraint in source_model.__table__.constraints
            if isinstance(constraint, CheckConstraint)
        }
        copied_checks = {
            (constraint.name, str(constraint.sqltext))
            for constraint in copied_model.__table__.constraints
            if isinstance(constraint, CheckConstraint)
        }
        assert copied_checks == source_checks

    expected_composites = {
        "restricted_zones": (
            ("camera_id", "customer_profile_id"),
            ("cameras.camera_id", "cameras.customer_profile_id"),
        ),
        "detections": (
            ("camera_id", "customer_profile_id"),
            ("cameras.camera_id", "cameras.customer_profile_id"),
        ),
        "trackings": (
            ("camera_id", "customer_profile_id"),
            ("cameras.camera_id", "cameras.customer_profile_id"),
        ),
        "ai_events": (
            ("camera_id", "customer_profile_id"),
            ("cameras.camera_id", "cameras.customer_profile_id"),
        ),
    }
    for table_name, (local_columns, remote_columns) in expected_composites.items():
        matching = [
            tuple(element.target_fullname for element in constraint.elements)
            for constraint in LocalBase.metadata.tables[
                table_name
            ].foreign_key_constraints
            if tuple(element.parent.name for element in constraint.elements)
            == local_columns
        ]
        assert remote_columns in matching

    track_tenant_targets = [
        tuple(element.target_fullname for element in constraint.elements)
        for constraint in LocalBase.metadata.tables[
            "ai_events"
        ].foreign_key_constraints
        if tuple(element.parent.name for element in constraint.elements)
        == ("track_id", "customer_profile_id")
    ]
    assert ("trackings.track_id", "trackings.customer_profile_id") in (
        track_tenant_targets
    )


def test_both_profile_metadata_create_isolated_sqlite_schemas():
    central_engine = create_engine("sqlite:///:memory:")
    local_engine = create_engine("sqlite:///:memory:")
    try:
        CentralBase.metadata.create_all(central_engine)
        LocalBase.metadata.create_all(local_engine)
        assert set(inspect(central_engine).get_table_names()) == set(CENTRAL_TABLES)
        assert set(inspect(local_engine).get_table_names()) == EXPECTED_LOCAL_TABLES
    finally:
        central_engine.dispose()
        local_engine.dispose()


def test_importing_profile_models_has_no_application_or_surveillance_side_effects():
    backend_dir = Path(__file__).resolve().parents[1]
    script = """
import sys
from app.models import central
from app.models import local
for forbidden in (
    'app.main',
    'app.database.session',
    'app.ai.processor',
    'app.api.v1.cameras',
    'app.services.go2rtc',
):
    assert forbidden not in sys.modules, forbidden
"""
    environment = os.environ.copy()
    environment.pop("AEROGUARD_RUNTIME_PROFILE", None)
    environment.pop("DATABASE_URL", None)
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_legacy_database_session_base_import_remains_compatible():
    backend_dir = Path(__file__).resolve().parents[1]
    script = """
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
from app.database.session import Base
from app.models.base import Base as ModelBase
assert Base is ModelBase
"""
    environment = os.environ.copy()
    environment.pop("AEROGUARD_RUNTIME_PROFILE", None)
    environment.pop("DATABASE_URL", None)
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend_dir,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
