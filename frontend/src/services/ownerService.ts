import api from "./api";

export interface OwnerCustomerSummary {
  customer_profile_id: string;
  user_id: string;
  full_name: string;
  phone: string | null;
  organization: string | null;
  registration_date: string | null;
  last_updated: string | null;
  is_verified: boolean;
  workflow_status: string;
  account_status: string;
}

export interface OwnerCustomerList {
  items: OwnerCustomerSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface OwnerCustomerDetails extends OwnerCustomerSummary {
  username: string;
  email: string;
  password: string;
  max_camera_count: number | null;
  owner_notes: string | null;
  rejection_message: string | null;
  rejected_at: string | null;
  rejected_by_user_id: string | null;
}

export interface OwnerFeatureOption {
  feature_key: string;
  label: string;
}

export interface OwnerCustomerPermissions {
  all_features: boolean;
  feature_keys: string[];
  available_feature_keys: string[];
}

export interface OwnerCustomerConfiguration {
  max_camera_count: number | null;
  owner_notes: string | null;
}

export interface OwnerCustomerActivation {
  max_camera_count: number | null;
}

export interface SubscriptionPlan {
  plan_id: string;
  name: string;
  description: string | null;
  currency: string;
  billing_interval: "monthly" | "quarterly" | "yearly";
  price: string | number;
  pricing_basis: "fixed" | "per_camera";
  included_camera_count: number | null;
  max_camera_count: number | null;
  max_device_count: number | null;
  feature_keys: string[];
  is_enabled: boolean;
}

export interface CustomerSubscription {
  subscription_id: string;
  customer_profile_id: string;
  plan_id: string;
  status: string;
  price_snapshot: string | number;
  currency_snapshot: string;
  billing_interval_snapshot: string;
  pricing_basis_snapshot: string;
  max_camera_count: number | null;
  max_device_count: number | null;
  feature_keys: string[];
  start_at: string | null;
  end_at: string | null;
  renewal_at: string | null;
  supersedes_subscription_id: string | null;
  created_at: string;
}

export interface SubscriptionPayment {
  payment_id: string;
  subscription_id: string;
  status: string;
  amount: string | number;
  currency: string;
  external_reference: string;
  customer_note: string | null;
  decision_note: string | null;
  submitted_at: string;
  decided_at: string | null;
}

export interface OwnerDesktopDevice {
  device_id: string;
  customer_profile_id: string;
  user_id: string;
  display_name: string;
  platform: string;
  app_version: string;
  status: string;
  created_at: string;
  last_seen_at: string;
  revoked_at: string | null;
  revocation_reason: string | null;
  thumbprint: string;
}

export interface DeviceAuditEvent {
  id: string;
  user_id: string;
  event_type: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface OwnerUpdatePolicy {
  distributionEnabled: boolean;
  mandatory: boolean;
  autoDownload: boolean;
  minimumSupportedVersion: string | null;
  checkIntervalSeconds: number;
}

export interface OwnerDesktopRelease {
  releaseId: string;
  version: string;
  platform: string;
  architecture: string;
  channel: string;
  status: "published" | "withdrawn";
  createdAt: string;
  withdrawnAt: string | null;
  withdrawalReason: string | null;
}

export interface OwnerUpdatePolicyRequest {
  distribution_enabled: boolean;
  mandatory: boolean;
  auto_download: boolean;
  minimum_supported_version: string | null;
  check_interval_seconds: number;
}

export type OwnerQueue = "unread" | "under-review" | "rejected" | "customers";

export const ownerService = {
  listFeatures: () => api.get<OwnerFeatureOption[]>("/owner/features"),
  listCustomers: (
    queue: OwnerQueue,
    params: { search?: string; limit?: number; offset?: number } = {},
  ) => {
    const path = {
      unread: "/owner/requests/unread",
      "under-review": "/owner/requests/under-review",
      rejected: "/owner/requests/rejected",
      customers: "/owner/customers",
    }[queue];
    return api.get<OwnerCustomerList>(path, { params });
  },
  getCustomer: (profileId: string) =>
    api.get<OwnerCustomerDetails>(`/owner/customers/${profileId}`),
  getPermissions: (profileId: string) =>
    api.get<OwnerCustomerPermissions>(
      `/owner/customers/${profileId}/permissions`,
    ),
  updateAllFeatures: (profileId: string, all_features: boolean) =>
    api.patch<OwnerCustomerPermissions>(
      `/owner/customers/${profileId}/permissions`,
      { all_features },
    ),
  updateFeature: (
    profileId: string,
    featureKey: string,
    is_allowed: boolean,
  ) =>
    api.patch<OwnerCustomerPermissions>(
      `/owner/customers/${profileId}/permissions/${encodeURIComponent(featureKey)}`,
      { is_allowed },
    ),
  updateConfiguration: (
    profileId: string,
    configuration: OwnerCustomerConfiguration,
  ) =>
    api.patch<OwnerCustomerDetails>(
      `/owner/customers/${profileId}/configuration`,
      configuration,
    ),
  transition: (
    profileId: string,
    action:
      | "under-review"
      | "activate"
      | "deactivate"
      | "reactivate"
      | "reconsider",
    activation?: OwnerCustomerActivation,
  ) =>
    api.post<OwnerCustomerDetails>(
      `/owner/customers/${profileId}/${action}`,
      activation,
    ),
  rejectCustomer: (profileId: string, message: string) =>
    api.post<OwnerCustomerDetails>(
      `/owner/customers/${profileId}/reject`,
      { message },
    ),
  listPlans: () => api.get<SubscriptionPlan[]>("/owner/subscriptions/plans"),
  getUpdatePolicy: () => api.get<OwnerUpdatePolicy>("/owner/updates/policy"),
  updateUpdatePolicy: (policy: OwnerUpdatePolicyRequest) =>
    api.put<OwnerUpdatePolicy>("/owner/updates/policy", policy),
  listDesktopReleases: () =>
    api.get<OwnerDesktopRelease[]>("/owner/updates/releases"),
  retractDesktopRelease: (releaseId: string, reason: string) =>
    api.post<{ releaseId: string; status: string }>(
      `/owner/updates/releases/${encodeURIComponent(releaseId)}/retract`,
      { reason },
    ),
  createPlan: (plan: Omit<SubscriptionPlan, "plan_id">) =>
    api.post<SubscriptionPlan>("/owner/subscriptions/plans", plan),
  updatePlan: (planId: string, updates: Partial<SubscriptionPlan>) =>
    api.patch<SubscriptionPlan>(`/owner/subscriptions/plans/${planId}`, updates),
  listSubscriptions: (profileId: string) =>
    api.get<CustomerSubscription[]>(
      `/owner/customers/${profileId}/subscriptions`,
    ),
  assignSubscription: (profileId: string, planId: string) =>
    api.post<CustomerSubscription>(
      `/owner/customers/${profileId}/subscriptions`,
      { plan_id: planId },
    ),
  renewSubscription: (subscriptionId: string, planId?: string) =>
    api.post<CustomerSubscription>(
      `/owner/subscriptions/${subscriptionId}/renew`,
      planId ? { plan_id: planId } : null,
    ),
  listPayments: (subscriptionId: string) =>
    api.get<SubscriptionPayment[]>(
      `/owner/subscriptions/${subscriptionId}/payments`,
    ),
  approvePayment: (paymentId: string, decision_note?: string) =>
    api.post<SubscriptionPayment>(
      `/owner/subscriptions/payments/${paymentId}/approve`,
      { decision_note },
    ),
  rejectPayment: (paymentId: string, decision_note?: string) =>
    api.post<SubscriptionPayment>(
      `/owner/subscriptions/payments/${paymentId}/reject`,
      { decision_note },
    ),
  updateSubscriptionStatus: (
    subscriptionId: string,
    status: string,
    decision_note?: string,
  ) =>
    api.patch<CustomerSubscription>(
      `/owner/subscriptions/${subscriptionId}/status`,
      { status, decision_note },
    ),
  listCustomerDevices: (profileId: string) =>
    api.get<{
      items: OwnerDesktopDevice[];
      effective_device_limit: number | null;
      active_device_count: number;
    }>(`/owner/customers/${profileId}/devices`),
  listDeviceAudit: (profileId: string) =>
    api.get<DeviceAuditEvent[]>(
      `/owner/customers/${profileId}/devices/audit`,
    ),
  revokeDevice: (deviceId: string, reason: string) =>
    api.delete<OwnerDesktopDevice>(`/owner/devices/${deviceId}`, {
      data: { reason },
    }),
};
