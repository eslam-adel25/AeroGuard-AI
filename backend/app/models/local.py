from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    JSON,
    String,
    Table,
    TIMESTAMP,
    Text,
    func,
)
from sqlalchemy.orm import relationship

from . import models as legacy_models
from .profile_metadata import (
    copy_tables,
    localize_foreign_keys,
    new_registry,
)
from ..services.local_camera_credentials import (
    PREFIX,
    protect_camera_url,
    reveal_camera_url,
)
from sqlalchemy import event
from sqlalchemy.orm.attributes import set_committed_value


LOCAL_TABLES = (
    "system_settings",
    "cameras",
    "restricted_zones",
    "detections",
    "user_settings",
    "reports",
    "trackings",
    "ai_events",
    "activity_logs",
)

local_registry, LocalBase = new_registry()
LocalBase.__name__ = "LocalBase"
local_tables = copy_tables(
    LocalBase.metadata,
    (*LOCAL_TABLES, "refresh_tokens"),
    renames={"refresh_tokens": "local_sessions"},
)
local_tables["cameras"].append_column(
    Column("crowd_density_threshold", Integer, nullable=True)
)
local_tables["refresh_tokens"].append_column(
    Column("central_device_id", String(36), nullable=True, index=True)
)
local_tables["refresh_tokens"].append_column(
    Column("device_thumbprint", String(64), nullable=True)
)

_user_id_type = legacy_models.User.__table__.c.user_id.type
_profile_id_type = legacy_models.CustomerProfile.__table__.c.customer_profile_id.type
Table(
    "local_customer_profiles",
    LocalBase.metadata,
    Column(
        "customer_profile_id",
        _profile_id_type.copy(),
        primary_key=True,
    ),
    Column("workflow_status", String(32), nullable=False),
    Column("account_status", String(16), nullable=False),
    Column("max_camera_count", Integer, nullable=True),
    Column("entitlement_version", Integer, nullable=False, default=1),
    Column("entitlement_updated_at", TIMESTAMP(timezone=True), nullable=True),
    Column("entitlement_expires_at", TIMESTAMP(timezone=True), nullable=True),
    CheckConstraint(
        "account_status IN ('PENDING', 'ACTIVE', 'INACTIVE')",
        name="ck_local_customer_profiles_account_status",
    ),
    CheckConstraint(
        "workflow_status IN "
        "('AWAITING_EMAIL_VERIFICATION', 'UNREAD', 'UNDER_REVIEW', "
        "'PLATFORM_CUSTOMER', 'REJECTED')",
        name="ck_local_customer_profiles_workflow_status",
    ),
    CheckConstraint(
        "max_camera_count IS NULL OR max_camera_count >= 0",
        name="ck_local_customer_profiles_max_camera_count_nonnegative",
    ),
)

Table(
    "local_identity_users",
    LocalBase.metadata,
    Column("user_id", _user_id_type.copy(), primary_key=True),
    Column(
        "customer_profile_id",
        _profile_id_type.copy(),
        ForeignKey("local_customer_profiles.customer_profile_id"),
        nullable=True,
        index=True,
    ),
    Column("local_role", String(32), nullable=True),
    Column("account_status", String(16), nullable=False),
    Column("is_verified", Boolean, nullable=False, default=False),
    Column("created_at", TIMESTAMP(timezone=True), server_default=func.now()),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=True),
    CheckConstraint(
        "local_role IS NULL OR local_role IN ('Admin', 'Administrator', 'Officer')",
        name="ck_local_identity_users_role",
    ),
    CheckConstraint(
        "account_status IN ('PENDING', 'ACTIVE', 'INACTIVE')",
        name="ck_local_identity_users_account_status",
    ),
)

Table(
    "local_feature_entitlements",
    LocalBase.metadata,
    Column(
        "customer_profile_id",
        _profile_id_type.copy(),
        ForeignKey("local_customer_profiles.customer_profile_id"),
        primary_key=True,
    ),
    Column("feature_key", String(100), primary_key=True),
    Column("is_allowed", Boolean, nullable=False, default=False),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=True),
)

Table(
    "local_license_states",
    LocalBase.metadata,
    Column("singleton_id", Integer, primary_key=True),
    Column(
        "customer_profile_id",
        _profile_id_type.copy(),
        ForeignKey("local_customer_profiles.customer_profile_id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("device_id", String(36), nullable=False),
    Column("license_id", String(36), nullable=False),
    Column("subscription_id", String(36), nullable=False),
    Column("kid", String(32), nullable=False),
    Column("jti", String(36), nullable=False),
    Column("artifact_hash", String(64), nullable=False),
    Column("entitlement_version", Integer, nullable=False),
    Column("schema_version", Integer, nullable=False),
    Column("issued_at", TIMESTAMP(timezone=True), nullable=False),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    Column("last_verified_at", TIMESTAMP(timezone=True), nullable=False),
    Column("last_synced_at", TIMESTAMP(timezone=True), nullable=False),
    Column("next_check_due_at", TIMESTAMP(timezone=True), nullable=True),
    Column("grace_deadline_at", TIMESTAMP(timezone=True), nullable=True),
    Column("last_central_failure_at", TIMESTAMP(timezone=True), nullable=True),
    Column("policy_status", String(32), nullable=False, server_default="ONLINE_VALID"),
    Column("highest_observed_at", TIMESTAMP(timezone=True), nullable=True),
    Column("validation_status", String(32), nullable=False),
    Column("signed_artifact", Text, nullable=False),
    Column("subscription_status", String(16), nullable=False),
    Column("camera_quota", Integer, nullable=True),
    Column("device_quota", Integer, nullable=True),
    Column("features", JSON, nullable=False),
    CheckConstraint("singleton_id = 1", name="ck_local_license_states_singleton"),
    CheckConstraint(
        "entitlement_version >= 1",
        name="ck_local_license_states_version_positive",
    ),
    CheckConstraint(
        "validation_status IN "
        "('NOT_ACTIVATED', 'VALID', 'EXPIRING', 'EXPIRED', 'INVALID_SIGNATURE', "
        "'UNKNOWN_SIGNING_KEY', 'CUSTOMER_MISMATCH', 'DEVICE_MISMATCH', "
        "'SUBSCRIPTION_INACTIVE', 'LICENSE_SUSPENDED', 'VERSION_ROLLBACK', "
        "'CENTRAL_UNAVAILABLE', 'STORAGE_ERROR')",
        name="ck_local_license_states_status",
    ),
)

Table(
    "local_revocation_events",
    LocalBase.metadata,
    Column("event_id", String(36), primary_key=True),
    Column("license_id", String(36), nullable=False),
    Column("entitlement_version", Integer, nullable=False),
    Column("event_type", String(32), nullable=False),
    Column("reason_code", String(64), nullable=False),
    Column("accepted_at", TIMESTAMP(timezone=True), nullable=False),
    Column("signed_event", Text, nullable=False),
)

localize_foreign_keys(
    LocalBase.metadata,
    local_tables,
    target_table_map={
        "users": "local_identity_users",
        "customer_profiles": "local_customer_profiles",
    },
)


def _mapped_class(name: str):
    return type(name, (), {"__module__": __name__})


LocalCustomerProfile = _mapped_class("LocalCustomerProfile")
LocalIdentityUser = _mapped_class("LocalIdentityUser")
LocalFeatureEntitlement = _mapped_class("LocalFeatureEntitlement")
LocalLicenseState = _mapped_class("LocalLicenseState")
LocalRevocationEvent = _mapped_class("LocalRevocationEvent")
SystemSettings = _mapped_class("SystemSettings")
Camera = _mapped_class("Camera")
RestrictedZone = _mapped_class("RestrictedZone")
Detection = _mapped_class("Detection")
UserSettings = _mapped_class("UserSettings")
Report = _mapped_class("Report")
Tracking = _mapped_class("Tracking")
AIEvent = _mapped_class("AIEvent")
ActivityLog = _mapped_class("ActivityLog")
LocalSession = _mapped_class("LocalSession")

local_registry.map_imperatively(
    LocalCustomerProfile,
    LocalBase.metadata.tables["local_customer_profiles"],
    properties={
        "feature_entitlements": relationship(
            LocalFeatureEntitlement,
            back_populates="customer_profile",
            cascade="all, delete-orphan",
        ),
        "users": relationship(
            LocalIdentityUser,
            back_populates="customer_profile",
        ),
    },
)


local_registry.map_imperatively(
    LocalRevocationEvent,
    LocalBase.metadata.tables["local_revocation_events"],
)
local_registry.map_imperatively(
    LocalIdentityUser,
    LocalBase.metadata.tables["local_identity_users"],
    properties={
        "customer_profile": relationship(
            LocalCustomerProfile,
            back_populates="users",
        ),
        "sessions": relationship(
            LocalSession,
            back_populates="user",
            cascade="all, delete-orphan",
        ),
        "cameras": relationship(
            Camera,
            back_populates="owner",
            foreign_keys=[local_tables["cameras"].c.owner_id],
        ),
        "activity_logs": relationship(
            ActivityLog,
            back_populates="user",
        ),
        "detections": relationship(
            Detection,
            back_populates="owner",
        ),
        "reports": relationship(
            Report,
            back_populates="owner",
            foreign_keys=[local_tables["reports"].c.owner_id],
        ),
        "ai_events": relationship(
            AIEvent,
            back_populates="owner",
            foreign_keys=[local_tables["ai_events"].c.detected_by],
        ),
    },
)
local_registry.map_imperatively(
    LocalFeatureEntitlement,
    LocalBase.metadata.tables["local_feature_entitlements"],
    properties={
        "customer_profile": relationship(
            LocalCustomerProfile,
            back_populates="feature_entitlements",
        ),
    },
)
local_registry.map_imperatively(
    LocalLicenseState,
    LocalBase.metadata.tables["local_license_states"],
)


def _column_properties(model, table):
    from sqlalchemy import inspect

    return {
        attribute.key: table.c[attribute.columns[0].name]
        for attribute in inspect(model).column_attrs
        if attribute.columns[0].table.name == model.__tablename__
    }


for class_name in (
    "SystemSettings",
    "Camera",
    "RestrictedZone",
    "Detection",
    "UserSettings",
    "Report",
    "Tracking",
    "AIEvent",
    "ActivityLog",
):
    model_class = globals()[class_name]
    legacy_class = getattr(legacy_models, class_name)
    properties = _column_properties(
        legacy_class,
        local_tables[legacy_class.__tablename__],
    )
    if class_name == "Camera":
        properties.update(
            {
                "owner": relationship(
                    LocalIdentityUser,
                    back_populates="cameras",
                    foreign_keys=[local_tables["cameras"].c.owner_id],
                ),
                "zones": relationship(
                    RestrictedZone,
                    back_populates="camera",
                    cascade="all, delete-orphan",
                    foreign_keys=[local_tables["restricted_zones"].c.camera_id],
                ),
                "detections": relationship(
                    Detection,
                    back_populates="camera",
                    cascade="all, delete-orphan",
                    foreign_keys=[local_tables["detections"].c.camera_id],
                ),
                "ai_events": relationship(
                    AIEvent,
                    back_populates="camera",
                    cascade="all, delete-orphan",
                    foreign_keys=[local_tables["ai_events"].c.camera_id],
                ),
            }
        )
    elif class_name == "RestrictedZone":
        properties["camera"] = relationship(
            Camera,
            back_populates="zones",
            foreign_keys=[local_tables["restricted_zones"].c.camera_id],
        )
    elif class_name == "Detection":
        properties.update(
            {
                "camera": relationship(
                    Camera,
                    back_populates="detections",
                    foreign_keys=[local_tables["detections"].c.camera_id],
                ),
                "owner": relationship(
                    LocalIdentityUser,
                    back_populates="detections",
                    foreign_keys=[local_tables["detections"].c.owner_id],
                ),
            }
        )
    elif class_name == "Report":
        properties["owner"] = relationship(
            LocalIdentityUser,
            back_populates="reports",
            foreign_keys=[local_tables["reports"].c.owner_id],
        )
    elif class_name == "AIEvent":
        properties.update(
            {
                "camera": relationship(
                    Camera,
                    back_populates="ai_events",
                    foreign_keys=[local_tables["ai_events"].c.camera_id],
                ),
                "owner": relationship(
                    LocalIdentityUser,
                    back_populates="ai_events",
                    foreign_keys=[local_tables["ai_events"].c.detected_by],
                ),
            }
        )
    elif class_name == "ActivityLog":
        properties["user"] = relationship(
            LocalIdentityUser,
            back_populates="activity_logs",
        )
    local_registry.map_imperatively(
        model_class,
        local_tables[legacy_class.__tablename__],
        properties=properties,
    )

local_registry.map_imperatively(
    LocalSession,
    local_tables["refresh_tokens"],
    properties={
        "user_id": local_tables["refresh_tokens"].c.user_id,
        "user": relationship(LocalIdentityUser, back_populates="sessions"),
    },
)


@event.listens_for(Camera, "load")
def _decrypt_loaded_camera_url(camera, _context):
    if camera.stream_url:
        set_committed_value(camera, "stream_url", reveal_camera_url(camera.stream_url))


@event.listens_for(Camera, "before_insert")
def _protect_inserted_camera_url(_mapper, _connection, camera):
    if camera.stream_url and not camera.stream_url.startswith(PREFIX):
        camera.stream_url = protect_camera_url(camera.stream_url)


@event.listens_for(Camera, "after_insert")
def _restore_inserted_camera_url(_mapper, _connection, camera):
    if camera.stream_url:
        set_committed_value(camera, "stream_url", reveal_camera_url(camera.stream_url))


@event.listens_for(Camera, "before_update")
def _protect_updated_camera_url(_mapper, _connection, camera):
    if camera.stream_url and not camera.stream_url.startswith(PREFIX):
        camera.stream_url = protect_camera_url(camera.stream_url)


@event.listens_for(Camera, "after_update")
def _restore_updated_camera_url(_mapper, _connection, camera):
    if camera.stream_url:
        set_committed_value(camera, "stream_url", reveal_camera_url(camera.stream_url))
