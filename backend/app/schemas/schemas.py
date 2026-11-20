from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List
from uuid import UUID
from datetime import date, datetime
from decimal import Decimal


class ORMBaseModel(BaseModel):
    if hasattr(BaseModel, "model_validate"):
        model_config = {"from_attributes": True}
    else:
        class Config:
            orm_mode = True

    @classmethod
    def model_validate(cls, obj, *args, **kwargs):
        if hasattr(BaseModel, "model_validate"):
            return super().model_validate(obj, *args, **kwargs)
        if isinstance(obj, cls):
            return obj
        return cls.from_orm(obj)

    def model_dump(self, *args, **kwargs):
        if hasattr(BaseModel, "model_dump"):
            return super().model_dump(*args, **kwargs)
        return self.dict(*args, **kwargs)


# ==========================================
# 1. قوالب الكاميرات (Section 5)
# ==========================================

class CameraCreate(ORMBaseModel):
    camera_name: str
    location: str
    stream_url: str
    camera_type: str  # LIVE, UPLOAD, USB

class CameraResponse(CameraCreate):
    """Camera response; embedded stream credentials are redacted by the API."""

    camera_id: UUID
    status: str
    created_at: datetime
    quota_eligible: Optional[bool] = None
    quota_status: Optional[str] = None


# ==========================================
# 2. قوالب المستخدمين والهوية (Section 1 & 3)
# ==========================================

# يستخدم عند تسجيل مستخدم جديد لنفسه (بدون تحديد Role)
class UserRegister(BaseModel):
    full_name: str
    username: str
    email: EmailStr
    password: str
    phone: str
    organization: Optional[str] = None

# يستخدم بواسطة الأدمن لإنشاء موظفين وتحديد رتبهم (حل مشكلة ImportError)
class UserCreate(UserRegister):
    role_id: UUID
    customer_profile_id: Optional[UUID] = None

class UserLogin(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    refresh_token: str | None = None


class RefreshRequest(BaseModel):
    refresh_token: str


class DesktopAuthorizationRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=64)
    redirect_uri: str = Field(min_length=1, max_length=512)
    state: str = Field(min_length=43, max_length=128)
    code_challenge: str = Field(min_length=43, max_length=128)
    code_challenge_method: str
    device_public_jwk: dict
    display_name: str = Field(min_length=1, max_length=120)
    platform: str = Field(min_length=1, max_length=32)
    app_version: str = Field(min_length=1, max_length=64)


class DesktopAuthorizationResponse(BaseModel):
    redirect_uri: str


class LegacyDesktopAuthorizationRequest(DesktopAuthorizationRequest):
    assertion: str = Field(min_length=20, max_length=16384)


class DesktopTokenRequest(BaseModel):
    grant_type: str
    client_id: str
    code: str = Field(min_length=20, max_length=512)
    redirect_uri: str = Field(min_length=1, max_length=512)
    code_verifier: str = Field(min_length=43, max_length=128)
    state: str = Field(min_length=43, max_length=128)


class DesktopRefreshRequest(BaseModel):
    grant_type: str
    client_id: str
    refresh_token: str = Field(min_length=32, max_length=512)


class DesktopLocalTicketRequest(BaseModel):
    device_id: UUID


class DesktopLocalExchangeRequest(BaseModel):
    ticket: str = Field(min_length=32, max_length=512)
    proof: str = Field(min_length=20, max_length=16384)


class DesktopTokenResponse(BaseModel):
    access_token: str
    token_type: str
    refresh_token: str
    expires_in: int
    device: Optional[dict] = None


class DesktopLocalTicketResponse(BaseModel):
    ticket: str
    expires_in: int


class LocalIdentityAssertionResponse(BaseModel):
    assertion: str


class DeviceRevocationRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class CentralDeviceResponse(ORMBaseModel):
    device_id: UUID
    display_name: str
    platform: str
    app_version: str
    status: str
    created_at: datetime
    last_seen_at: datetime
    revoked_at: Optional[datetime] = None
    revocation_reason: Optional[str] = None


class CustomerDevicesResponse(BaseModel):
    items: List[CentralDeviceResponse]
    effective_device_limit: Optional[int] = None
    active_device_count: int


class OwnerDeviceResponse(CentralDeviceResponse):
    user_id: UUID
    customer_profile_id: UUID
    thumbprint: str


class DeviceAuditResponse(BaseModel):
    id: UUID
    user_id: UUID
    event_type: str
    details: dict
    created_at: datetime


class LocalDesktopExchangeRequest(BaseModel):
    ticket: str = Field(min_length=32, max_length=512)
    proof: str = Field(min_length=20, max_length=16384)


class LocalDesktopExchangeResponse(BaseModel):
    access_token: str
    token_type: str
    user: dict


class ResendVerificationRequest(BaseModel):
    email: str

class RoleResponse(ORMBaseModel):
    role_id: UUID
    role_name: str

class UserResponse(ORMBaseModel):
    user_id: UUID
    full_name: str
    username: str
    email: str
    phone: Optional[str] = None
    organization: Optional[str] = None
    profile_picture: Optional[str] = None
    status: str
    role_id: UUID
    role: Optional[RoleResponse] = None
    creator_name: Optional[str] = None
    created_at: datetime


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    organization: Optional[str] = None


class PasswordChangeRequest(BaseModel):
    old_password: str
    new_password: str


class OwnerFeatureOption(BaseModel):
    feature_key: str
    label: str


class OwnerCustomerSummary(BaseModel):
    customer_profile_id: UUID
    user_id: UUID
    full_name: str
    phone: Optional[str] = None
    organization: Optional[str] = None
    registration_date: Optional[datetime] = None
    last_updated: Optional[datetime] = None
    is_verified: bool
    workflow_status: str
    account_status: str


class OwnerCustomerList(BaseModel):
    items: List[OwnerCustomerSummary]
    total: int
    limit: int
    offset: int


class OwnerCustomerDetails(OwnerCustomerSummary):
    username: str
    email: EmailStr
    password: str
    max_camera_count: Optional[int] = None
    owner_notes: Optional[str] = None
    rejection_message: Optional[str] = None
    rejected_at: Optional[datetime] = None
    rejected_by_user_id: Optional[UUID] = None


class OwnerCustomerConfigurationUpdate(BaseModel):
    max_camera_count: Optional[int] = Field(ge=0)
    owner_notes: Optional[str] = Field(default=None, max_length=4000)

    class Config:
        extra = "forbid"


class OwnerCustomerActivation(BaseModel):
    max_camera_count: Optional[int] = Field(ge=0)

    class Config:
        extra = "forbid"


class OwnerCustomerRejection(BaseModel):
    message: str = Field(min_length=1, max_length=1000)

    class Config:
        extra = "forbid"


class OwnerCustomerPermissions(BaseModel):
    all_features: bool
    feature_keys: List[str]
    available_feature_keys: List[str] = Field(default_factory=list)


class OwnerCustomerAllFeaturesUpdate(BaseModel):
    all_features: bool

    class Config:
        extra = "forbid"


class OwnerCustomerFeatureUpdate(BaseModel):
    is_allowed: bool

    class Config:
        extra = "forbid"


class CustomerPortalAccount(BaseModel):
    customer_profile_id: UUID
    full_name: str
    email: str
    is_verified: bool
    workflow_status: str
    account_status: str
    username: Optional[str] = None
    phone: Optional[str] = None
    organization: Optional[str] = None
    registration_date: Optional[datetime] = None
    rejection_message: Optional[str] = None
    feature_permissions: List["CustomerPortalFeaturePermission"] = Field(
        default_factory=list
    )
    subscription: Optional["CustomerPortalSubscription"] = None
    subscriptions: List["CustomerPortalSubscription"] = Field(default_factory=list)
    payments: List["CustomerPortalPayment"] = Field(default_factory=list)


class CustomerPortalFeaturePermission(BaseModel):
    feature_key: str
    label: str
    assignment_status: str
    availability_status: str


class CustomerPortalOnboarding(BaseModel):
    customer_profile_id: UUID
    full_name: str
    username: str
    email: str
    phone: Optional[str] = None
    organization: Optional[str] = None
    registration_date: Optional[datetime] = None
    is_verified: bool
    workflow_status: str
    account_status: str
    next_action: str
    rejection_message: Optional[str] = None
    feature_permissions: List[CustomerPortalFeaturePermission] = Field(
        default_factory=list
    )


class SubscriptionPlanCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=4000)
    currency: str = Field(min_length=3, max_length=3)
    billing_interval: str
    price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    pricing_basis: str
    included_camera_count: Optional[int] = Field(default=None, ge=0)
    max_camera_count: Optional[int] = Field(default=None, ge=0)
    max_device_count: Optional[int] = Field(default=None, ge=0)
    feature_keys: List[str]
    is_enabled: bool = True


class SubscriptionPlanUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=4000)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    billing_interval: Optional[str] = None
    price: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    pricing_basis: Optional[str] = None
    included_camera_count: Optional[int] = Field(default=None, ge=0)
    max_camera_count: Optional[int] = Field(default=None, ge=0)
    max_device_count: Optional[int] = Field(default=None, ge=0)
    feature_keys: Optional[List[str]] = None
    is_enabled: Optional[bool] = None


class SubscriptionPlanResponse(ORMBaseModel):
    plan_id: UUID
    name: str
    description: Optional[str] = None
    currency: str
    billing_interval: str
    price: Decimal
    pricing_basis: str
    included_camera_count: Optional[int] = None
    max_camera_count: Optional[int] = None
    max_device_count: Optional[int] = None
    feature_keys: List[str]
    is_enabled: bool
    created_at: datetime
    updated_at: Optional[datetime] = None


class CustomerSubscriptionResponse(ORMBaseModel):
    subscription_id: UUID
    customer_profile_id: UUID
    plan_id: UUID
    status: str
    price_snapshot: Decimal
    currency_snapshot: str
    billing_interval_snapshot: str
    pricing_basis_snapshot: str
    max_camera_count: Optional[int] = None
    max_device_count: Optional[int] = None
    feature_keys: List[str]
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    renewal_at: Optional[datetime] = None
    supersedes_subscription_id: Optional[UUID] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class CustomerEntitlementResponse(BaseModel):
    license_id: UUID
    customer_profile_id: UUID
    subscription_id: UUID
    status: str
    valid_from: datetime
    valid_until: Optional[datetime] = None
    max_camera_count: Optional[int] = None
    max_device_count: Optional[int] = None
    feature_keys: List[str]
    effective_feature_keys: List[str]
    entitlement_version: int


class SubscriptionPaymentResponse(ORMBaseModel):
    payment_id: UUID
    subscription_id: UUID
    status: str
    amount: Decimal
    currency: str
    external_reference: str
    customer_note: Optional[str] = None
    decision_note: Optional[str] = None
    submitted_at: datetime
    decided_at: Optional[datetime] = None


class SubscriptionPaymentSubmit(BaseModel):
    external_reference: str = Field(min_length=1, max_length=255)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    customer_note: Optional[str] = Field(default=None, max_length=2000)


class SubscriptionPaymentDecision(BaseModel):
    decision_note: Optional[str] = Field(default=None, max_length=2000)


class SubscriptionAssign(BaseModel):
    plan_id: UUID


class SubscriptionStatusUpdate(BaseModel):
    status: str
    decision_note: Optional[str] = Field(default=None, max_length=2000)


class SigningKeyRotateRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class SigningKeyRevokeRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class SigningKeyResponse(ORMBaseModel):
    signing_key_id: UUID
    kid: str
    issuer: str
    algorithm: str
    public_jwk: dict
    thumbprint: str
    status: str
    replaces_key_id: Optional[UUID] = None
    created_by_user_id: UUID
    activated_by_user_id: Optional[UUID] = None
    retired_by_user_id: Optional[UUID] = None
    revoked_by_user_id: Optional[UUID] = None
    revocation_reason: Optional[str] = None
    created_at: datetime
    activated_at: Optional[datetime] = None
    retired_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


class CustomerPortalSubscription(BaseModel):
    subscription_id: UUID
    plan_name: str
    status: str
    price: Decimal
    currency: str
    billing_interval: str
    max_camera_count: Optional[int] = None
    max_device_count: Optional[int] = None
    feature_keys: List[str]
    effective_feature_keys: List[str] = Field(default_factory=list)
    start_at: Optional[datetime] = None
    end_at: Optional[datetime] = None
    renewal_at: Optional[datetime] = None
    license_status: Optional[str] = None
    entitlement_version: Optional[int] = None


class CustomerPortalPayment(BaseModel):
    payment_id: UUID
    subscription_id: UUID
    status: str
    amount: Decimal
    currency: str
    external_reference: str
    customer_note: Optional[str] = None
    submitted_at: datetime
    decided_at: Optional[datetime] = None


if hasattr(CustomerPortalAccount, "model_rebuild"):
    CustomerPortalAccount.model_rebuild()
else:
    CustomerPortalAccount.update_forward_refs(
        CustomerPortalSubscription=CustomerPortalSubscription,
        CustomerPortalPayment=CustomerPortalPayment,
    )


# ==========================================
# 3. قوالب الإعدادات والمناطق (Section 2 & 7)
# ==========================================

class SettingsUpdate(ORMBaseModel):
    # General Settings
    organization_name: Optional[str] = None
    airport_name: Optional[str] = None
    language: Optional[str] = None
    timezone: Optional[str] = None
    system_name: Optional[str] = None
    
    # AI Core Settings
    detection_confidence: Optional[float] = None
    tracking_enabled: Optional[bool] = None
    object_detection_enabled: Optional[bool] = None
    face_detection_enabled: Optional[bool] = None
    face_recognition_enabled: Optional[bool] = None
    max_objects: Optional[int] = None
    
    # Camera & Stream Settings
    default_fps: Optional[int] = None
    recording_quality: Optional[str] = None
    frame_buffer: Optional[int] = None
    auto_reconnect: Optional[bool] = None
    video_resolution: Optional[str] = None
    compression_enabled: Optional[bool] = None
    jpeg_quality: Optional[int] = None
    
    # Alert Settings
    enable_alert_sounds: Optional[bool] = None
    alert_duration: Optional[int] = None
    min_alert_confidence: Optional[float] = None
    show_alert_labels: Optional[bool] = None
    
    # Performance / AI Options
    gpu_enabled: Optional[bool] = None
    frame_skip: Optional[int] = None
    
    # Phase 7 AI Module Toggles
    loitering_enabled: Optional[bool] = None
    loitering_seconds: Optional[int] = None
    crowd_density_enabled: Optional[bool] = None
    crowd_density_threshold: Optional[int] = None
    abandoned_bag_enabled: Optional[bool] = None
    abandoned_bag_seconds: Optional[int] = None
    wrong_direction_enabled: Optional[bool] = None
    wrong_direction_angle_threshold: Optional[int] = None
    restricted_area_enabled: Optional[bool] = None
    fire_detection_enabled: Optional[bool] = None
    smoke_detection_enabled: Optional[bool] = None
    
    # Security Settings
    jwt_expiration: Optional[int] = None
    session_timeout: Optional[int] = None

class SettingsResponse(SettingsUpdate):
    settings_id: Optional[UUID] = None
    owner_id: Optional[UUID] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class ZoneCreate(BaseModel):
    zone_name: str = Field(min_length=1, max_length=100)
    zone_type: str
    polygon_coords: List[List[float]]
    video_width: Optional[int] = None
    video_height: Optional[int] = None
    tripwire_allowed_group_size: Optional[int] = Field(default=None, gt=0)
    tripwire_initial_occupancy: Optional[int] = Field(default=None, ge=0)
    tripwire_entry_direction: Optional[str] = None

class ZoneResponse(BaseModel):
    zone_id: UUID
    zone_name: str
    zone_type: str
    polygon_coords: List[List[float]]
    video_width: Optional[int] = None
    video_height: Optional[int] = None
    tripwire_allowed_group_size: Optional[int] = None
    tripwire_initial_occupancy: Optional[int] = None
    tripwire_current_occupancy: Optional[int] = None
    tripwire_entry_direction: Optional[str] = None
    tripwire_requires_confirmation: bool = False


class TripwireOccupancyConfirmation(BaseModel):
    zone_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    allowed_group_size: Optional[int] = Field(default=None, gt=0)
    current_occupancy: int = Field(ge=0)

# قالب لبيانات الـ FPS القادمة من الـ AI
class AIStatusUpdate(BaseModel):
    fps: int