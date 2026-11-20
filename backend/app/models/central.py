import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    inspect,
    text,
)
from sqlalchemy.orm import relationship

from . import models as legacy_models
from .profile_metadata import copy_tables, new_registry


LEGACY_CENTRAL_TABLES = (
    "roles",
    "users",
    "customer_profiles",
    "customer_feature_permissions",
    "email_verifications",
    "refresh_tokens",
    "activity_logs",
)
CENTRAL_TABLES = LEGACY_CENTRAL_TABLES + (
    "subscription_plans",
    "customer_subscriptions",
    "subscription_payments",
    "subscription_events",
    "central_licenses",
    "central_signing_keys",
    "central_devices",
    "central_oauth_codes",
    "central_dpop_proofs",
    "central_legacy_assertion_jtis",
    "central_local_exchange_tickets",
    "central_revocation_tickets",
    "central_revocation_events",
    "central_revocation_connections",
    "central_releases",
    "central_update_policy",
)

central_registry, CentralBase = new_registry()
CentralBase.__name__ = "CentralBase"
central_tables = copy_tables(CentralBase.metadata, LEGACY_CENTRAL_TABLES)
central_tables["users"].c.password_hash.nullable = True

from .types import GUID

central_tables.update(
    {
        "central_devices": Table(
            "central_devices",
            CentralBase.metadata,
            Column("device_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column(
                "customer_profile_id",
                GUID(as_uuid=True),
                ForeignKey("customer_profiles.customer_profile_id", ondelete="RESTRICT"),
                nullable=False,
                index=True,
            ),
            Column(
                "user_id",
                GUID(as_uuid=True),
                ForeignKey("users.user_id", ondelete="RESTRICT"),
                nullable=False,
                index=True,
            ),
            Column("public_jwk", JSON, nullable=False),
            Column("thumbprint", String(64), nullable=False),
            Column("display_name", String(120), nullable=False),
            Column("platform", String(32), nullable=False),
            Column("app_version", String(64), nullable=False),
            Column("status", String(16), nullable=False, server_default="active"),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("last_seen_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("revoked_at", DateTime(timezone=True)),
            Column("revoked_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("revocation_reason", Text),
            CheckConstraint(
                "status IN ('active', 'revoked')",
                name="ck_central_devices_status",
            ),
            CheckConstraint(
                "(status = 'revoked' AND revoked_at IS NOT NULL AND "
                "revoked_by_user_id IS NOT NULL AND revocation_reason IS NOT NULL) "
                "OR status != 'revoked'",
                name="ck_central_devices_revocation_metadata",
            ),
            UniqueConstraint(
                "customer_profile_id",
                "thumbprint",
                name="uq_central_devices_profile_thumbprint",
            ),
        ),
        "central_oauth_codes": Table(
            "central_oauth_codes",
            CentralBase.metadata,
            Column("authorization_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("code_hash", String(64), nullable=False),
            Column("client_id", String(64), nullable=False),
            Column("redirect_uri", String(512), nullable=False),
            Column("state_hash", String(64), nullable=False),
            Column("code_challenge", String(128), nullable=False),
            Column(
                "user_id",
                GUID(as_uuid=True),
                ForeignKey("users.user_id", ondelete="CASCADE"),
                nullable=False,
            ),
            Column(
                "customer_profile_id",
                GUID(as_uuid=True),
                ForeignKey("customer_profiles.customer_profile_id", ondelete="CASCADE"),
                nullable=False,
            ),
            Column("device_public_jwk", JSON, nullable=False),
            Column("device_thumbprint", String(64), nullable=False),
            Column("display_name", String(120), nullable=False),
            Column("platform", String(32), nullable=False),
            Column("app_version", String(64), nullable=False),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("expires_at", DateTime(timezone=True), nullable=False),
            Column("consumed_at", DateTime(timezone=True)),
            UniqueConstraint("code_hash", name="uq_central_oauth_codes_code_hash"),
        ),
        "central_dpop_proofs": Table(
            "central_dpop_proofs",
            CentralBase.metadata,
            Column("proof_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("thumbprint", String(64), nullable=False),
            Column("jti", String(200), nullable=False),
            Column("expires_at", DateTime(timezone=True), nullable=False, index=True),
            UniqueConstraint(
                "thumbprint",
                "jti",
                name="uq_central_dpop_proof_thumbprint_jti",
            ),
        ),
        "central_legacy_assertion_jtis": Table(
            "central_legacy_assertion_jtis",
            CentralBase.metadata,
            Column("jti", String(200), primary_key=True),
            Column("expires_at", DateTime(timezone=True), nullable=False, index=True),
            Column("consumed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        ),
        "central_local_exchange_tickets": Table(
            "central_local_exchange_tickets",
            CentralBase.metadata,
            Column("ticket_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("ticket_hash", String(64), nullable=False),
            Column("user_id", GUID(as_uuid=True), ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
            Column("customer_profile_id", GUID(as_uuid=True), ForeignKey("customer_profiles.customer_profile_id", ondelete="CASCADE"), nullable=False),
            Column("device_id", GUID(as_uuid=True), ForeignKey("central_devices.device_id", ondelete="CASCADE"), nullable=False),
            Column("audience", String(128), nullable=False),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("expires_at", DateTime(timezone=True), nullable=False),
            Column("consumed_at", DateTime(timezone=True)),
            UniqueConstraint(
                "ticket_hash",
                name="uq_central_local_exchange_tickets_ticket_hash",
            ),
        ),
        "subscription_plans": Table(
            "subscription_plans",
            CentralBase.metadata,
            Column("plan_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("name", String(120), nullable=False),
            Column("description", Text),
            Column("currency", String(3), nullable=False),
            Column("billing_interval", String(20), nullable=False),
            Column("price", Numeric(12, 2), nullable=False),
            Column("pricing_basis", String(20), nullable=False),
            Column("included_camera_count", Integer),
            Column("max_camera_count", Integer),
            Column("max_device_count", Integer),
            Column("feature_keys", JSON, nullable=False),
            Column("is_enabled", Boolean, nullable=False, default=True, server_default="true"),
            Column("created_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("updated_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("updated_at", DateTime(timezone=True), onupdate=func.now()),
            CheckConstraint("price >= 0", name="ck_subscription_plans_price_nonnegative"),
            CheckConstraint(
                "billing_interval IN ('monthly', 'quarterly', 'yearly')",
                name="ck_subscription_plans_billing_interval",
            ),
            CheckConstraint(
                "pricing_basis IN ('fixed', 'per_camera')",
                name="ck_subscription_plans_pricing_basis",
            ),
            CheckConstraint(
                "included_camera_count IS NULL OR included_camera_count >= 0",
                name="ck_subscription_plans_included_camera_nonnegative",
            ),
            CheckConstraint(
                "max_camera_count IS NULL OR max_camera_count >= 0",
                name="ck_subscription_plans_camera_nonnegative",
            ),
            CheckConstraint(
                "max_device_count IS NULL OR max_device_count >= 0",
                name="ck_subscription_plans_device_nonnegative",
            ),
            UniqueConstraint("name", name="uq_subscription_plans_name"),
        ),
        "customer_subscriptions": Table(
            "customer_subscriptions",
            CentralBase.metadata,
            Column("subscription_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column(
                "customer_profile_id",
                GUID(as_uuid=True),
                ForeignKey("customer_profiles.customer_profile_id", ondelete="RESTRICT"),
                nullable=False,
                index=True,
            ),
            Column("plan_id", GUID(as_uuid=True), ForeignKey("subscription_plans.plan_id", ondelete="RESTRICT"), nullable=False),
            Column("status", String(24), nullable=False),
            Column("price_snapshot", Numeric(12, 2), nullable=False),
            Column("currency_snapshot", String(3), nullable=False),
            Column("billing_interval_snapshot", String(20), nullable=False),
            Column("pricing_basis_snapshot", String(20), nullable=False),
            Column("max_camera_count", Integer),
            Column("max_device_count", Integer),
            Column("feature_keys", JSON, nullable=False),
            Column("start_at", DateTime(timezone=True)),
            Column("end_at", DateTime(timezone=True)),
            Column("renewal_at", DateTime(timezone=True)),
            Column("supersedes_subscription_id", GUID(as_uuid=True), ForeignKey("customer_subscriptions.subscription_id")),
            Column("created_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("updated_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("updated_at", DateTime(timezone=True), onupdate=func.now()),
            CheckConstraint(
                "status IN ('pending_payment', 'active', 'past_due', 'expired', 'suspended', 'cancelled')",
                name="ck_customer_subscriptions_status",
            ),
            CheckConstraint("price_snapshot >= 0", name="ck_customer_subscriptions_price_nonnegative"),
            CheckConstraint(
                "max_camera_count IS NULL OR max_camera_count >= 0",
                name="ck_customer_subscriptions_camera_nonnegative",
            ),
            CheckConstraint(
                "max_device_count IS NULL OR max_device_count >= 0",
                name="ck_customer_subscriptions_device_nonnegative",
            ),
        ),
        "subscription_payments": Table(
            "subscription_payments",
            CentralBase.metadata,
            Column("payment_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("subscription_id", GUID(as_uuid=True), ForeignKey("customer_subscriptions.subscription_id", ondelete="RESTRICT"), nullable=False, index=True),
            Column("status", String(16), nullable=False),
            Column("amount", Numeric(12, 2), nullable=False),
            Column("currency", String(3), nullable=False),
            Column("external_reference", String(255), nullable=False),
            Column("customer_note", Text),
            Column("decision_note", Text),
            Column("submitted_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False),
            Column("decided_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("submitted_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("decided_at", DateTime(timezone=True)),
            CheckConstraint(
                "status IN ('submitted', 'approved', 'rejected')",
                name="ck_subscription_payments_status",
            ),
            CheckConstraint("amount >= 0", name="ck_subscription_payments_amount_nonnegative"),
        ),
        "subscription_events": Table(
            "subscription_events",
            CentralBase.metadata,
            Column("event_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("subscription_id", GUID(as_uuid=True), ForeignKey("customer_subscriptions.subscription_id", ondelete="RESTRICT"), nullable=False, index=True),
            Column("actor_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("event_type", String(64), nullable=False),
            Column("details", JSON, nullable=False),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        ),
        "central_licenses": Table(
            "central_licenses",
            CentralBase.metadata,
            Column("license_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("customer_profile_id", GUID(as_uuid=True), ForeignKey("customer_profiles.customer_profile_id", ondelete="RESTRICT"), nullable=False, index=True),
            Column("subscription_id", GUID(as_uuid=True), ForeignKey("customer_subscriptions.subscription_id", ondelete="RESTRICT"), nullable=False),
            Column("status", String(16), nullable=False),
            Column("valid_from", DateTime(timezone=True), nullable=False),
            Column("valid_until", DateTime(timezone=True)),
            Column("max_camera_count", Integer),
            Column("max_device_count", Integer),
            Column("feature_keys", JSON, nullable=False),
            Column("entitlement_version", Integer, nullable=False, default=1, server_default="1"),
            Column("updated_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("updated_at", DateTime(timezone=True), onupdate=func.now()),
            CheckConstraint(
                "status IN ('active', 'expired', 'suspended', 'revoked')",
                name="ck_central_licenses_status",
            ),
            CheckConstraint(
                "max_camera_count IS NULL OR max_camera_count >= 0",
                name="ck_central_licenses_camera_nonnegative",
            ),
            CheckConstraint(
                "max_device_count IS NULL OR max_device_count >= 0",
                name="ck_central_licenses_device_nonnegative",
            ),
            UniqueConstraint(
                "subscription_id",
                name="uq_central_licenses_subscription_id",
            ),
        ),
        "central_signing_keys": Table(
            "central_signing_keys",
            CentralBase.metadata,
            Column(
                "signing_key_id",
                GUID(as_uuid=True),
                primary_key=True,
                default=uuid.uuid4,
            ),
            Column("kid", String(64), nullable=False),
            Column("issuer", String(255), nullable=False),
            Column("algorithm", String(16), nullable=False, server_default="EdDSA"),
            Column("public_jwk", JSON, nullable=False),
            Column("thumbprint", String(64), nullable=False),
            Column("provider_reference", String(255), nullable=False),
            Column("status", String(16), nullable=False),
            Column(
                "replaces_key_id",
                GUID(as_uuid=True),
                ForeignKey("central_signing_keys.signing_key_id"),
            ),
            Column("created_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id"), nullable=False),
            Column("activated_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("retired_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("revoked_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("revocation_reason", Text),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("activated_at", DateTime(timezone=True)),
            Column("retired_at", DateTime(timezone=True)),
            Column("revoked_at", DateTime(timezone=True)),
            CheckConstraint(
                "algorithm = 'EdDSA'",
                name="ck_central_signing_keys_algorithm",
            ),
            CheckConstraint(
                "status IN ('pending', 'active', 'retired', 'revoked')",
                name="ck_central_signing_keys_status",
            ),
            CheckConstraint(
                "(status = 'revoked' AND revoked_at IS NOT NULL AND "
                "revoked_by_user_id IS NOT NULL AND revocation_reason IS NOT NULL) "
                "OR status != 'revoked'",
                name="ck_central_signing_keys_revocation_metadata",
            ),
            UniqueConstraint("kid", name="uq_central_signing_keys_kid"),
        ),
        "central_revocation_tickets": Table(
            "central_revocation_tickets",
            CentralBase.metadata,
            Column("ticket_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("ticket_hash", String(64), nullable=False, unique=True),
            Column("customer_profile_id", GUID(as_uuid=True), ForeignKey("customer_profiles.customer_profile_id", ondelete="CASCADE"), nullable=False, index=True),
            Column("device_id", GUID(as_uuid=True), ForeignKey("central_devices.device_id", ondelete="CASCADE"), nullable=False, index=True),
            Column("expires_at", DateTime(timezone=True), nullable=False),
            Column("consumed_at", DateTime(timezone=True)),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        ),
        "central_revocation_events": Table(
            "central_revocation_events",
            CentralBase.metadata,
            Column("event_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("customer_profile_id", GUID(as_uuid=True), ForeignKey("customer_profiles.customer_profile_id", ondelete="CASCADE"), nullable=False, index=True),
            Column("device_id", GUID(as_uuid=True), ForeignKey("central_devices.device_id", ondelete="CASCADE"), nullable=False, index=True),
            Column("license_id", GUID(as_uuid=True), ForeignKey("central_licenses.license_id", ondelete="RESTRICT"), nullable=False),
            Column("entitlement_version", Integer, nullable=False),
            Column("event_type", String(32), nullable=False),
            Column("reason_code", String(64), nullable=False),
            Column("signed_event", Text, nullable=False),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("acknowledged_at", DateTime(timezone=True)),
            Column("attempts", Integer, nullable=False, server_default="0"),
            Column("last_attempt_at", DateTime(timezone=True)),
            Column("delivery_status", String(16), nullable=False, server_default="PENDING"),
            Column("next_attempt_at", DateTime(timezone=True)),
            Column("last_error_code", String(64)),
            Column("last_error_at", DateTime(timezone=True)),
            Column("poisoned_at", DateTime(timezone=True)),
            Column("connection_id", GUID(as_uuid=True)),
            Column("delivery_expires_at", DateTime(timezone=True)),
        ),
        "central_revocation_connections": Table(
            "central_revocation_connections",
            CentralBase.metadata,
            Column("device_id", GUID(as_uuid=True), ForeignKey("central_devices.device_id", ondelete="CASCADE"), primary_key=True),
            Column("customer_profile_id", GUID(as_uuid=True), ForeignKey("customer_profiles.customer_profile_id", ondelete="CASCADE"), nullable=False),
            Column("connection_id", GUID(as_uuid=True), nullable=False, unique=True),
            Column("acquired_at", DateTime(timezone=True), nullable=False),
            Column("last_heartbeat_at", DateTime(timezone=True), nullable=False),
            Column("lease_expires_at", DateTime(timezone=True), nullable=False, index=True),
        ),
        "central_releases": Table(
            "central_releases",
            CentralBase.metadata,
            Column("release_id", GUID(as_uuid=True), primary_key=True, default=uuid.uuid4),
            Column("version", String(64), nullable=False),
            Column("platform", String(32), nullable=False),
            Column("architecture", String(32), nullable=False),
            Column("channel", String(16), nullable=False),
            Column("manifest", JSON, nullable=False),
            Column("status", String(16), nullable=False, server_default="published"),
            Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("withdrawn_at", DateTime(timezone=True)),
            Column("withdrawn_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            Column("withdrawal_reason", Text),
            CheckConstraint(
                "status IN ('published', 'withdrawn')",
                name="ck_central_releases_status",
            ),
            UniqueConstraint(
                "version", "platform", "architecture", "channel",
                name="uq_central_release_target_version",
            ),
        ),
        "central_update_policy": Table(
            "central_update_policy",
            CentralBase.metadata,
            Column("policy_id", Integer, primary_key=True),
            Column("distribution_enabled", Boolean, nullable=False, server_default="true"),
            Column("mandatory", Boolean, nullable=False, server_default="false"),
            Column("auto_download", Boolean, nullable=False, server_default="true"),
            Column("minimum_supported_version", String(64)),
            Column("check_interval_seconds", Integer, nullable=False, server_default="21600"),
            Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
            Column("updated_by_user_id", GUID(as_uuid=True), ForeignKey("users.user_id")),
            CheckConstraint("policy_id = 1", name="ck_central_update_policy_singleton"),
            CheckConstraint(
                "check_interval_seconds BETWEEN 900 AND 604800",
                name="ck_central_update_policy_interval",
            ),
        ),
    }
)

central_tables["refresh_tokens"].append_column(
    Column(
        "token_family_id",
        GUID(as_uuid=True),
        nullable=True,
        index=True,
    )
)
central_tables["refresh_tokens"].append_column(
    Column(
        "central_device_id",
        GUID(as_uuid=True),
        ForeignKey("central_devices.device_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
)
central_tables["refresh_tokens"].append_column(
    Column("key_thumbprint", String(64), nullable=True)
)

Index(
    "uq_central_signing_keys_one_active_per_issuer",
    central_tables["central_signing_keys"].c.issuer,
    unique=True,
    postgresql_where=text("status = 'active'"),
    sqlite_where=text("status = 'active'"),
)


def _mapped_class(name: str):
    return type(name, (), {"__module__": __name__})


Role = _mapped_class("Role")
User = _mapped_class("User")
CustomerProfile = _mapped_class("CustomerProfile")
CustomerFeaturePermission = _mapped_class("CustomerFeaturePermission")
EmailVerificationToken = _mapped_class("EmailVerificationToken")
RefreshToken = _mapped_class("RefreshToken")
ActivityLog = _mapped_class("ActivityLog")
SubscriptionPlan = _mapped_class("SubscriptionPlan")
CustomerSubscription = _mapped_class("CustomerSubscription")
SubscriptionPayment = _mapped_class("SubscriptionPayment")
SubscriptionEvent = _mapped_class("SubscriptionEvent")
CentralLicense = _mapped_class("CentralLicense")
CentralSigningKey = _mapped_class("CentralSigningKey")
CentralDevice = _mapped_class("CentralDevice")
CentralOAuthCode = _mapped_class("CentralOAuthCode")
CentralDpopProof = _mapped_class("CentralDpopProof")
CentralLegacyAssertionJti = _mapped_class("CentralLegacyAssertionJti")
CentralLocalExchangeTicket = _mapped_class("CentralLocalExchangeTicket")
CentralRevocationTicket = _mapped_class("CentralRevocationTicket")
CentralRevocationEvent = _mapped_class("CentralRevocationEvent")
CentralRevocationConnection = _mapped_class("CentralRevocationConnection")
CentralRelease = _mapped_class("CentralRelease")
CentralUpdatePolicy = _mapped_class("CentralUpdatePolicy")


def _column_properties(model, table):
    source_mapper = inspect(model)
    return {
        attribute.key: table.c[attribute.columns[0].name]
        for attribute in source_mapper.column_attrs
        if attribute.columns[0].table.name == model.__tablename__
    }


central_registry.map_imperatively(
    Role,
    central_tables["roles"],
    properties={"users": relationship(User, back_populates="role")},
)
central_registry.map_imperatively(
    User,
    central_tables["users"],
    properties={
        **_column_properties(legacy_models.User, central_tables["users"]),
        "role": relationship(Role, back_populates="users"),
        "customer_profile": relationship(
            CustomerProfile,
            back_populates="user",
            foreign_keys=[central_tables["customer_profiles"].c.user_id],
            uselist=False,
        ),
        "customer_membership": relationship(
            CustomerProfile,
            back_populates="members",
            foreign_keys=[central_tables["users"].c.customer_profile_id],
        ),
    },
)
central_registry.map_imperatively(
    CustomerProfile,
    central_tables["customer_profiles"],
    properties={
        **_column_properties(
            legacy_models.CustomerProfile,
            central_tables["customer_profiles"],
        ),
        "user": relationship(
            User,
            back_populates="customer_profile",
            foreign_keys=[central_tables["customer_profiles"].c.user_id],
        ),
        "members": relationship(
            User,
            back_populates="customer_membership",
            foreign_keys=[central_tables["users"].c.customer_profile_id],
        ),
        "feature_permissions": relationship(
            CustomerFeaturePermission,
            back_populates="customer_profile",
            cascade="all, delete-orphan",
        ),
    },
)
central_registry.map_imperatively(
    CustomerFeaturePermission,
    central_tables["customer_feature_permissions"],
    properties={
        "customer_profile": relationship(
            CustomerProfile,
            back_populates="feature_permissions",
        )
    },
)
for class_name in ("EmailVerificationToken", "RefreshToken", "ActivityLog"):
    model_class = globals()[class_name]
    legacy_class = getattr(legacy_models, class_name)
    central_registry.map_imperatively(
        model_class,
        central_tables[legacy_class.__tablename__],
        properties={
            **_column_properties(
                legacy_class,
                central_tables[legacy_class.__tablename__],
            ),
            **(
                {
                    "token_family_id": central_tables["refresh_tokens"].c.token_family_id,
                    "central_device_id": central_tables["refresh_tokens"].c.central_device_id,
                    "key_thumbprint": central_tables["refresh_tokens"].c.key_thumbprint,
                }
                if class_name == "RefreshToken"
                else {}
            ),
        },
    )

for class_name in (
    "SubscriptionPlan",
    "CustomerSubscription",
    "SubscriptionPayment",
    "SubscriptionEvent",
    "CentralLicense",
    "CentralSigningKey",
    "CentralDevice",
    "CentralOAuthCode",
    "CentralDpopProof",
    "CentralLegacyAssertionJti",
    "CentralLocalExchangeTicket",
    "CentralRevocationTicket",
    "CentralRevocationEvent",
    "CentralRevocationConnection",
    "CentralRelease",
    "CentralUpdatePolicy",
):
    table_name = {
        "SubscriptionPlan": "subscription_plans",
        "CustomerSubscription": "customer_subscriptions",
        "SubscriptionPayment": "subscription_payments",
        "SubscriptionEvent": "subscription_events",
        "CentralLicense": "central_licenses",
        "CentralSigningKey": "central_signing_keys",
        "CentralDevice": "central_devices",
        "CentralOAuthCode": "central_oauth_codes",
        "CentralDpopProof": "central_dpop_proofs",
        "CentralLegacyAssertionJti": "central_legacy_assertion_jtis",
        "CentralLocalExchangeTicket": "central_local_exchange_tickets",
        "CentralRevocationTicket": "central_revocation_tickets",
        "CentralRevocationEvent": "central_revocation_events",
        "CentralRevocationConnection": "central_revocation_connections",
        "CentralRelease": "central_releases",
        "CentralUpdatePolicy": "central_update_policy",
    }[class_name]
    central_registry.map_imperatively(globals()[class_name], central_tables[table_name])
