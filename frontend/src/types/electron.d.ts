interface Window {
  aeroguardDesktop?: {
    isDesktop: true;
    connectAccount: () => Promise<{ user: import("../services/api").AuthState }>;
    disconnectAccount: () => Promise<void>;
    getLicenseStatus: () => Promise<DesktopLicenseStatus>;
    syncLicense: () => Promise<DesktopLicenseStatus>;
    getUpdateStatus: () => Promise<DesktopUpdateStatus>;
    checkForUpdate: () => Promise<DesktopUpdateStatus>;
    downloadUpdate: () => Promise<DesktopUpdateStatus>;
    installUpdate: () => Promise<DesktopUpdateStatus>;
    onUpdateProgress: (
      callback: (progress: DesktopUpdateProgress) => void,
    ) => () => void;
    onUpdateStatus: (
      callback: (status: DesktopUpdateStatus) => void,
    ) => () => void;
  };
}

interface DesktopUpdateStatus {
  state: string;
  version: string;
  availableVersion?: string;
  error?: string | null;
  installationBlocked?: boolean;
  releaseNotes?: string | null;
  mandatory?: boolean;
  autoDownload?: boolean;
  minimumSupportedVersion?: string | null;
  checkIntervalSeconds?: number;
  downloadProgress?: DesktopUpdateProgress | null;
}

interface DesktopUpdateProgress {
  receivedBytes: number;
  totalBytes: number;
  percent: number;
}

interface DesktopLicenseStatus {
  status: string;
  license_id?: string;
  customer_profile_id?: string;
  subscription_id?: string;
  subscription_status?: string;
  expires_at?: string;
  last_synchronized_at?: string | null;
  camera_quota?: number | null;
  device_quota?: number | null;
  features?: string[];
  entitlement_version?: number;
  sync_error?: string | null;
  policy_status?: string;
  operation_allowed?: boolean;
  next_check_due_at?: string | null;
  grace_deadline_at?: string | null;
  effective_deadline_at?: string | null;
  last_central_failure_at?: string | null;
  highest_observed_at?: string | null;
}
