import api, {
  type CustomerPortalAccount,
  type CustomerPortalOnboarding,
  type CustomerPortalPayment,
} from "./api";

export interface EarlyAccessInstallerDownload {
  download_url: string;
  expires_in_seconds: number;
  version: string;
  channel: string;
  platform: string;
  size_bytes: number;
  sha256: string;
}

export const portalService = {
  getOnboarding: () =>
    api.get<CustomerPortalOnboarding>("/portal/onboarding"),
  getAccount: () => api.get<CustomerPortalAccount>("/portal/account"),
  getEarlyAccessInstaller: () =>
    api.get<EarlyAccessInstallerDownload>("/portal/early-access/installer"),
  submitPayment: (
    subscriptionId: string,
    payment: {
      external_reference: string;
      amount: number;
      customer_note?: string;
    },
  ) =>
    api.post<CustomerPortalPayment>(
      `/portal/subscriptions/${subscriptionId}/payments`,
      payment,
    ),
};
