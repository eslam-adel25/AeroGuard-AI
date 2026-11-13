import axios, { AxiosHeaders } from "axios";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "/api/v1").replace(
  /\/$/,
  "",
);

export interface ZoneCreateData {
  zone_name: string;
  zone_type: string;
  polygon_coords: [number, number][]; // مصفوفة من الإحداثيات [x, y]
  video_width?: number;
  video_height?: number;
  tripwire_allowed_group_size?: number;
  tripwire_initial_occupancy?: number;
  tripwire_entry_direction?: "left" | "right";
}

export interface ZoneData extends ZoneCreateData {
  zone_id: string;
  tripwire_current_occupancy?: number;
  tripwire_requires_confirmation?: boolean;
}

const api = axios.create({
  baseURL: API_BASE_URL,
});

export const getStoredAuthToken = () => {
  if (
    window.aeroguardDesktop?.isDesktop &&
    localStorage.getItem("ag_desktop_authenticated") === "1"
  ) {
    return "desktop-session";
  }
  const token = localStorage.getItem("ag_token");
  if (!token || token === "null" || token === "undefined") {
    localStorage.removeItem("ag_token");
    return null;
  }
  return token;
};

export const clearCustomerScopedState = () => {
  localStorage.removeItem("ag_settings");
  localStorage.removeItem("ag_selected_camera");
  localStorage.removeItem("ag_active_page");
};

export const clearAuthState = () => {
  localStorage.removeItem("ag_token");
  localStorage.removeItem("ag_desktop_authenticated");
  localStorage.removeItem("user");
  clearCustomerScopedState();
};

export const sanitizeFileNameComponent = (value: string) => {
  return (
    value
      .trim()
      .replace(/[^A-Za-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .replace(/_+/g, "_") || "unknown"
  );
};

export const formatScreenshotFilename = (
  cameraName: string,
  alertType: string,
  timeString?: string,
) => {
  const cameraPart = sanitizeFileNameComponent(cameraName || "Unknown_Camera");
  const typePart = sanitizeFileNameComponent(alertType || "Alert");
  const when = timeString ? new Date(timeString) : new Date();
  const safeWhen = Number.isNaN(when.valueOf()) ? new Date() : when;
  const datePart = safeWhen.toISOString().slice(0, 10);
  const timePart = safeWhen.toISOString().slice(11, 19).replace(/:/g, "-");
  return `${cameraPart}_${typePart}_${datePart}_${timePart}.jpg`;
};

export const getFilenameFromContentDisposition = (header?: string) => {
  if (!header) return null;
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(header);
  return match ? decodeURIComponent(match[1]) : null;
};

/**
 * نظام حماية الطلبات: إرفاق توكن JWT تلقائياً (صفحة 79)
 */
api.interceptors.request.use((config) => {
  const token = getStoredAuthToken();
  if (token) {
    const headers =
      config.headers instanceof AxiosHeaders
        ? config.headers
        : new AxiosHeaders(config.headers);

    headers.set("Authorization", `Bearer ${token}`);
    config.headers = headers;
  }
  return config;
});

/**
 * واجهات البيانات (Interfaces) لضمان جودة الكود ومنع أخطاء any
 */
export interface ISystemSettings {
  organization_name: string;
  airport_name: string;
  language: string;
  timezone: string;
  system_name: string;
  detection_confidence: number;
  tracking_enabled: boolean;
  object_detection_enabled: boolean;
  face_detection_enabled: boolean;
  face_recognition_enabled: boolean;
  max_objects: number;
  enable_alert_sounds: boolean;
  alert_duration: number;
  min_alert_confidence: number;
  show_alert_labels: boolean;
  default_fps: number;
  recording_quality: string;
  frame_buffer: number;
  auto_reconnect: boolean;
  video_resolution: string;
  compression_enabled: boolean;
  jpeg_quality: number;
  jwt_expiration: number;
  session_timeout: number;
  // Performance / runtime
  gpu_enabled?: boolean;
  frame_skip?: number;
  // Phase 7 AI module toggles and thresholds
  loitering_enabled?: boolean;
  loitering_seconds?: number;
  crowd_density_enabled?: boolean;
  crowd_density_threshold?: number;
  abandoned_bag_enabled?: boolean;
  abandoned_bag_seconds?: number;
  wrong_direction_enabled?: boolean;
  wrong_direction_angle_threshold?: number;
  restricted_area_enabled?: boolean;
  fire_detection_enabled?: boolean;
  smoke_detection_enabled?: boolean;
}

export interface IUserProfile {
  user_id: string;
  full_name: string;
  username: string;
  email: string;
  phone?: string;
  organization?: string;
  profile_picture?: string;
  status: string;
  created_at: string;
  last_login?: string;
  role_id: string;

  role?: {
    role_name: string;
  };
}

export interface RegisterData {
  full_name: string;
  username: string;
  email: string;
  password: string;
  confirm_password?: string;
  phone: string;
  organization?: string;
}

export interface LoginData {
  username: string;
  password: string;
}

export interface AuthState {
  user_id: string;
  username: string;
  role: string | null;
  is_verified: boolean;
  workflow_status: string | null;
  account_status: "PENDING" | "ACTIVE" | "INACTIVE" | null;
  is_owner: boolean;
  enabled_features?: string[];
}

export interface CustomerPortalAccount {
  customer_profile_id: string;
  full_name: string;
  email: string;
  username?: string;
  phone?: string | null;
  organization?: string | null;
  registration_date?: string | null;
  is_verified: boolean;
  workflow_status: string;
  account_status: string;
  rejection_message?: string | null;
  feature_permissions?: CustomerPortalFeaturePermission[];
  subscription?: CustomerPortalSubscription | null;
  subscriptions?: CustomerPortalSubscription[];
  payments?: CustomerPortalPayment[];
}

export interface CustomerPortalOnboarding
  extends Pick<
    CustomerPortalAccount,
    | "customer_profile_id"
    | "full_name"
    | "email"
    | "is_verified"
    | "workflow_status"
    | "account_status"
    | "rejection_message"
    | "feature_permissions"
  > {
  username: string;
  phone?: string | null;
  organization?: string | null;
  registration_date?: string | null;
  next_action: string;
}

export interface CustomerPortalFeaturePermission {
  feature_key: string;
  label: string;
  assignment_status: "assigned" | "disabled" | "unassigned";
  availability_status: "available" | "unavailable";
}

export interface CustomerPortalSubscription {
  subscription_id: string;
  plan_name: string;
  status: string;
  price: string | number;
  currency: string;
  billing_interval: string;
  max_camera_count: number | null;
  max_device_count: number | null;
  feature_keys: string[];
  effective_feature_keys: string[];
  start_at: string | null;
  end_at: string | null;
  renewal_at: string | null;
  license_status?: string | null;
  entitlement_version?: number | null;
}

export interface CustomerPortalPayment {
  payment_id: string;
  subscription_id: string;
  status: string;
  amount: string | number;
  currency: string;
  external_reference: string;
  customer_note: string | null;
  submitted_at: string;
  decided_at: string | null;
}

export interface DesktopDevice {
  device_id: string;
  display_name: string;
  platform: string;
  app_version: string;
  status: string;
  created_at: string;
  last_seen_at: string;
  revoked_at: string | null;
  revocation_reason: string | null;
}

export interface CustomerDesktopDevices {
  items: DesktopDevice[];
  effective_device_limit: number | null;
  active_device_count: number;
}

export const persistAuthState = (user: AuthState) => {
  try {
    const previousUser = JSON.parse(localStorage.getItem("user") || "null") as
      | { user_id?: string }
      | null;
    if (previousUser?.user_id && previousUser.user_id !== user.user_id) {
      clearCustomerScopedState();
    }
  } catch (error) {
    console.warn("Could not compare the previously stored user identity", error);
    clearCustomerScopedState();
  }
  const persistedUser = { ...user };
  delete persistedUser.enabled_features;
  localStorage.setItem("user", JSON.stringify(persistedUser));
};

export const authService = {
  register: (data: RegisterData) =>
    api.post("/auth/register", {
      full_name: data.full_name,
      username: data.username,
      email: data.email,
      password: data.password,
      phone: data.phone,
      organization: data.organization,
    }),

  login: (data: LoginData) => api.post("/auth/login", data),
  getMe: () => api.get<AuthState>("/auth/me"),

  verifyEmail: (token: string) =>
    api.get("/auth/verify", { params: { token } }),

  verifyOtp: (email: string, code: string) =>
    api.post("/auth/verify-otp", { email, code }),

  resendVerification: (email: string) =>
    api.post("/auth/resend-verification", { email }),

  logout: () => {
    clearAuthState();
  },
};

export const desktopDeviceService = {
  listMine: () => api.get<CustomerDesktopDevices>("/devices/me"),
  revokeMine: (deviceId: string, reason: string) =>
    api.delete(`/devices/me/${encodeURIComponent(deviceId)}`, {
      data: { reason },
    }),
};

/**
 * خدمات المستخدمين والأدوار
 */
export const userService = {
  // ... الدوال السابقة ...
  getProfile: () => api.get("/users/profile"),
  getAvatar: () =>
    api.get<Blob>("/users/profile/avatar", { responseType: "blob" }),
  updateProfile: (data: IUserProfile) => api.put("/users/profile", data),
  updatePassword: (data: Record<string, unknown>) =>
    api.post("/users/profile/password", data),
  uploadAvatar: (formData: FormData) =>
    api.post("/users/profile/avatar", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    }),
  changeEmail: (newEmail: string) =>
    api.post("/users/profile/change-email", { new_email: newEmail }),
  getActivity: () => api.get("/users/profile/activity"),
  getSessions: () => api.get("/users/profile/sessions"),
  logoutAllSessions: () => api.post("/users/profile/logout-all"),
};

/**
 * خدمات إدارة الكاميرات والرفع والمناطق المحظورة
 */
export const cameraService = {
  getAll: () => api.get("/cameras/"),

  // دالة شاملة لرفع الفيديو أو ربط البث الحي عبر FormData (صفحة 206)
  create: (formData: FormData) => api.post("/cameras/", formData),

  start: (id: string) => api.post(`/cameras/${id}/start`),

  stop: (id: string) => api.post(`/cameras/${id}/stop`),

  getZones: (id: string) => api.get<ZoneData[]>(`/cameras/${id}/zones`),
  deleteZone: (cameraId: string, zoneId: string) =>
    api.delete(`/cameras/${cameraId}/zones/${zoneId}`),

  delete: (id: string) => api.delete(`/cameras/${id}`),

  // تم استبدال any بـ ZoneCreateData لحل الخطأ الثاني
  addZone: (id: string, data: ZoneCreateData) =>
    api.post<ZoneData>(`/cameras/${id}/zones`, data),
  confirmTripwireOccupancy: (
    cameraId: string,
    zoneId: string,
    current_occupancy: number,
    allowed_group_size?: number,
    zone_name?: string,
  ) =>
    api.post<ZoneData>(
      `/cameras/${cameraId}/zones/${zoneId}/tripwire/confirm`,
      { current_occupancy, allowed_group_size, zone_name },
    ),
};

export const settingsService = {
  get: () => api.get("/settings/"),
  update: (data: ISystemSettings) => api.put("/settings/", data),
  reset: () => api.post("/settings/reset"),
};

/**
 * خدمات التقارير والإحصائيات (صفحة 128)
 
export const reportService = {
  getAnalytics: (filters: {
    start_date: string;
    end_date: string;
    camera_id: string;
  }) =>
    api.get("/analytics/daily", {
      params: filters,
    }),

  generateReport: (type: string) =>
    api.post("/reports/", { report_type: type }),

  getAllReports: () => api.get("/reports/"),
};*/

export const reportService = {
  getDashboard: (filters: {
    start_date: string;
    end_date: string;
    camera_id?: string;
  }) =>
    api.get("/reports/dashboard", {
      params: filters,
    }),

  generateReport: (payload: {
    start_date: string;
    end_date: string;
    camera_id?: string;
    title?: string;
    report_type?: string;
  }) => api.post("/reports/generate", payload),

  getAllReports: (params?: {
    limit?: number;
    offset?: number;
    query?: string;
    camera_id?: string;
    start_date?: string;
    end_date?: string;
  }) => api.get("/reports/", { params }),

  getReport: (report_id: string) => api.get(`/reports/${report_id}`),

  exportCsv: (report_id: string) =>
    api.get("/reports/export/csv", {
      params: { report_id },
      responseType: "blob",
    }),
  exportExcel: (report_id: string) =>
    api.get("/reports/export/excel", {
      params: { report_id },
      responseType: "blob",
    }),
  exportPdf: (report_id: string) =>
    api.get("/reports/export/pdf", {
      params: { report_id },
      responseType: "blob",
    }),

  deleteReport: (report_id: string) => api.delete(`/reports/${report_id}`),
};

export const aiService = {
  listEvents: (params?: {
    camera_id?: string;
    event_id_prefix?: string;
    limit?: number;
    offset?: number;
  }) => api.get(`/ai/events`, { params }),
  getEvent: (event_id: string) => api.get(`/ai/events/${event_id}`),
  downloadScreenshot: (event_id: string) =>
    api.get(`/ai/events/${event_id}/screenshot`, { responseType: "blob" }),
  markEventRead: (event_id: string) => api.patch(`/ai/events/${event_id}/read`),
  markAllEventsRead: () => api.post("/ai/events/read-all"),
};

export default api;
