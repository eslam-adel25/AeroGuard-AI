from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session


@dataclass(frozen=True)
class RuntimeModels:
    User: Any = None
    Role: Any = None
    CustomerProfile: Any = None
    CustomerFeaturePermission: Any = None
    EmailVerificationToken: Any = None
    RefreshToken: Any = None
    ActivityLog: Any = None
    SubscriptionPlan: Any = None
    CustomerSubscription: Any = None
    SubscriptionPayment: Any = None
    SubscriptionEvent: Any = None
    CentralLicense: Any = None
    CentralSigningKey: Any = None
    CentralDevice: Any = None
    CentralOAuthCode: Any = None
    CentralDpopProof: Any = None
    CentralLegacyAssertionJti: Any = None
    CentralLocalExchangeTicket: Any = None
    CentralRevocationTicket: Any = None
    CentralRevocationEvent: Any = None
    CentralRevocationConnection: Any = None
    CentralRelease: Any = None
    CentralUpdatePolicy: Any = None
    LocalIdentityUser: Any = None
    LocalCustomerProfile: Any = None
    LocalFeatureEntitlement: Any = None
    LocalLicenseState: Any = None
    LocalRevocationEvent: Any = None
    LocalSession: Any = None
    Camera: Any = None
    RestrictedZone: Any = None
    Detection: Any = None
    Tracking: Any = None
    AIEvent: Any = None
    Report: Any = None
    SystemSettings: Any = None
    UserSettings: Any = None


def models_for_profile(profile: str) -> RuntimeModels:
    if profile == "central":
        from .central import (
            ActivityLog,
            CustomerFeaturePermission,
            CustomerProfile,
            EmailVerificationToken,
            RefreshToken,
            Role,
            SubscriptionEvent,
            SubscriptionPayment,
            SubscriptionPlan,
            CustomerSubscription,
            CentralLicense,
            CentralSigningKey,
            CentralDevice,
            CentralOAuthCode,
            CentralDpopProof,
            CentralLegacyAssertionJti,
            CentralLocalExchangeTicket,
            CentralRevocationTicket,
            CentralRevocationEvent,
            CentralRevocationConnection,
            CentralRelease,
            CentralUpdatePolicy,
            User,
        )

        return RuntimeModels(
            User=User,
            Role=Role,
            CustomerProfile=CustomerProfile,
            CustomerFeaturePermission=CustomerFeaturePermission,
            EmailVerificationToken=EmailVerificationToken,
            RefreshToken=RefreshToken,
            ActivityLog=ActivityLog,
            SubscriptionPlan=SubscriptionPlan,
            CustomerSubscription=CustomerSubscription,
            SubscriptionPayment=SubscriptionPayment,
            SubscriptionEvent=SubscriptionEvent,
            CentralLicense=CentralLicense,
            CentralSigningKey=CentralSigningKey,
            CentralDevice=CentralDevice,
            CentralOAuthCode=CentralOAuthCode,
            CentralDpopProof=CentralDpopProof,
            CentralLegacyAssertionJti=CentralLegacyAssertionJti,
            CentralLocalExchangeTicket=CentralLocalExchangeTicket,
            CentralRevocationTicket=CentralRevocationTicket,
            CentralRevocationEvent=CentralRevocationEvent,
            CentralRevocationConnection=CentralRevocationConnection,
            CentralRelease=CentralRelease,
            CentralUpdatePolicy=CentralUpdatePolicy,
        )
    if profile == "local":
        from .local import (
            ActivityLog,
            AIEvent,
            Camera,
            Detection,
            LocalCustomerProfile,
            LocalFeatureEntitlement,
            LocalLicenseState,
            LocalRevocationEvent,
            LocalIdentityUser,
            LocalSession,
            Report,
            RestrictedZone,
            SystemSettings,
            Tracking,
            UserSettings,
        )

        return RuntimeModels(
            User=LocalIdentityUser,
            CustomerProfile=LocalCustomerProfile,
            ActivityLog=ActivityLog,
            LocalIdentityUser=LocalIdentityUser,
            LocalCustomerProfile=LocalCustomerProfile,
            LocalFeatureEntitlement=LocalFeatureEntitlement,
            LocalLicenseState=LocalLicenseState,
            LocalRevocationEvent=LocalRevocationEvent,
            LocalSession=LocalSession,
            Camera=Camera,
            RestrictedZone=RestrictedZone,
            Detection=Detection,
            Tracking=Tracking,
            AIEvent=AIEvent,
            Report=Report,
            SystemSettings=SystemSettings,
            UserSettings=UserSettings,
        )
    if profile == "legacy":
        from . import models

        return RuntimeModels(
            User=models.User,
            Role=models.Role,
            CustomerProfile=models.CustomerProfile,
            CustomerFeaturePermission=models.CustomerFeaturePermission,
            EmailVerificationToken=models.EmailVerificationToken,
            RefreshToken=models.RefreshToken,
            ActivityLog=models.ActivityLog,
            Camera=models.Camera,
            RestrictedZone=models.RestrictedZone,
            Detection=models.Detection,
            Tracking=models.Tracking,
            AIEvent=models.AIEvent,
            Report=models.Report,
            SystemSettings=models.SystemSettings,
            UserSettings=models.UserSettings,
        )
    raise ValueError(f"Unsupported runtime profile: {profile!r}")


def bind_models(session_factory, profile: str):
    models = models_for_profile(profile)

    def create_session(*args, **kwargs):
        session = session_factory(*args, **kwargs)
        session.info["aeroguard_models"] = models
        session.info["aeroguard_runtime_profile"] = profile
        return session

    create_session.kw = session_factory.kw
    create_session.class_ = session_factory.class_
    create_session.configure = session_factory.configure
    create_session.runtime_profile = profile
    return create_session


def models_for_session(db: Session) -> RuntimeModels:
    info = getattr(db, "info", {})
    models = info.get("aeroguard_models")
    if models is not None:
        return models
    if info.get("aeroguard_runtime_profile") in {"central", "local"}:
        raise RuntimeError("Runtime ORM models were not bound to this session.")
    return models_for_profile("legacy")
