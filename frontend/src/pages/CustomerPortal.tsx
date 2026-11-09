import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ArrowRight,
  BookOpen,
  CircleHelp,
  Download,
  Loader2,
  Monitor,
  ShieldCheck,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import {
  portalService,
  desktopDeviceService,
  type CustomerPortalAccount as PortalAccount,
  type CustomerDesktopDevices,
} from "../services/api";

const CustomerPortal = () => {
  const { t, i18n } = useTranslation();
  const [account, setAccount] = useState<PortalAccount | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [paymentReference, setPaymentReference] = useState("");
  const [paymentAmount, setPaymentAmount] = useState("");
  const [paymentNote, setPaymentNote] = useState("");
  const [paymentMessage, setPaymentMessage] = useState("");
  const [submittingPayment, setSubmittingPayment] = useState(false);
  const [desktopDevices, setDesktopDevices] =
    useState<CustomerDesktopDevices | null>(null);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [deviceError, setDeviceError] = useState(false);
  const [revokingDeviceId, setRevokingDeviceId] = useState<string | null>(null);

  const loadDesktopDevices = useCallback(async () => {
    setDevicesLoading(true);
    setDeviceError(false);
    try {
      const { data } = await desktopDeviceService.listMine();
      setDesktopDevices(data);
    } catch (error) {
      console.error("Could not load this customer's Desktop devices", error);
      setDeviceError(true);
    } finally {
      setDevicesLoading(false);
    }
  }, []);

  const loadAccount = useCallback(() => {
    setLoading(true);
    setFailed(false);
    void portalService
      .getAccount()
      .then(({ data }) => {
        setAccount(data);
        if (
          data.account_status === "ACTIVE" &&
          data.workflow_status === "PLATFORM_CUSTOMER"
        ) {
          void loadDesktopDevices();
        } else {
          setDesktopDevices(null);
        }
      })
      .catch((error: unknown) => {
        console.error("Could not load customer portal account", error);
        setFailed(true);
      })
      .finally(() => setLoading(false));
  }, [loadDesktopDevices]);

  const pendingSubscription = account?.subscriptions?.find(
    (subscription) => subscription.status === "pending_payment",
  );

  const submitPayment = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!pendingSubscription || !paymentReference.trim()) return;
    setSubmittingPayment(true);
    setPaymentMessage("");
    try {
      await portalService.submitPayment(pendingSubscription.subscription_id, {
        external_reference: paymentReference.trim(),
        amount: Number(paymentAmount),
        customer_note: paymentNote.trim() || undefined,
      });
      setPaymentReference("");
      setPaymentAmount("");
      setPaymentNote("");
      setPaymentMessage(t("customerPortal.paymentSubmitted"));
      loadAccount();
    } catch (error) {
      console.error("Could not submit external payment confirmation", error);
      setPaymentMessage(t("customerPortal.paymentFailed"));
    } finally {
      setSubmittingPayment(false);
    }
  };

  const revokeDesktopDevice = async (deviceId: string) => {
    if (!window.confirm(t("customerPortal.revokeDeviceConfirm"))) return;
    setRevokingDeviceId(deviceId);
    setDeviceError(false);
    try {
      await desktopDeviceService.revokeMine(deviceId, "Revoked by customer");
      await loadDesktopDevices();
    } catch (error) {
      console.error("Could not revoke this Desktop device", error);
      setDeviceError(true);
    } finally {
      setRevokingDeviceId(null);
    }
  };

  useEffect(() => {
    document.title = t("customerPortal.title");
    loadAccount();
  }, [i18n.language, loadAccount, t]);

  const workflowLabel = (workflow: string) => {
    const labels: Record<string, string> = {
      AWAITING_EMAIL_VERIFICATION: t("customerPortal.awaitingVerification"),
      UNREAD: t("customerPortal.awaitingReview"),
      UNDER_REVIEW: t("customerPortal.underReview"),
      PLATFORM_CUSTOMER: t("customerPortal.platformCustomer"),
      REJECTED: t("customerPortal.rejected"),
    };
    return labels[workflow] ?? workflow;
  };

  const accountLabel = (status: string) => {
    const labels: Record<string, string> = {
      PENDING: t("customerPortal.pending"),
      ACTIVE: t("customerPortal.active"),
      INACTIVE: t("customerPortal.inactive"),
    };
    return labels[status] ?? status;
  };

  return (
    <main className="min-h-screen bg-[#07111f] px-5 py-10 text-slate-100 sm:px-8 lg:px-12">
      <div className="mx-auto max-w-5xl">
        <header className="mb-8 flex flex-wrap items-end justify-between gap-5">
          <div>
            <p className="mb-3 text-xs font-bold uppercase tracking-[0.28em] text-emerald-400">
              AeroGuard AI
            </p>
            <h1 className="text-3xl font-semibold tracking-tight text-white sm:text-4xl">
              {t("customerPortal.title")}
            </h1>
            <p className="mt-3 max-w-2xl leading-7 text-slate-300">
              {t("customerPortal.intro")}
            </p>
          </div>
          {account?.account_status === "ACTIVE" && (
            <Link
              to="/"
              className="inline-flex items-center gap-2 rounded-lg border border-white/10 px-4 py-3 text-sm font-semibold text-slate-200 transition hover:bg-white/5"
            >
              {t("customerPortal.openPlatform")}
              <ArrowRight size={16} />
            </Link>
          )}
        </header>

        <section
          aria-labelledby="portal-account-heading"
          className="rounded-2xl border border-white/10 bg-[#0d1d2f] p-6 sm:p-8"
        >
          <div className="flex items-center gap-3">
            <ShieldCheck className="text-emerald-400" size={22} />
            <h2 id="portal-account-heading" className="text-xl font-semibold">
              {t("customerPortal.accountDetails")}
            </h2>
          </div>
          {loading ? (
            <p className="mt-6 text-sm text-slate-300" role="status">
              {t("customerPortal.loading")}
            </p>
          ) : failed ? (
            <div className="mt-6" role="alert">
              <p className="text-sm text-rose-300">
                {t("customerPortal.loadFailed")}
              </p>
              <button
                type="button"
                onClick={loadAccount}
                className="mt-4 rounded-lg border border-white/15 px-4 py-2 text-sm font-semibold text-white hover:bg-white/5"
              >
                {t("customerPortal.retry")}
              </button>
            </div>
          ) : account ? (
            <>
              <dl className="mt-6 grid gap-5 sm:grid-cols-2">
                <div>
                  <dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    {t("customerPortal.accountName")}
                  </dt>
                  <dd className="mt-1 break-words text-white">{account.full_name}</dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    {t("customerPortal.email")}
                  </dt>
                  <dd className="mt-1 break-all text-white">{account.email}</dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    {t("customerPortal.customerId")}
                  </dt>
                  <dd className="mt-1 break-all font-mono text-sm text-white">
                    {account.customer_profile_id}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    {t("customerPortal.emailVerification")}
                  </dt>
                  <dd className="mt-1 text-white">
                    {account.is_verified
                      ? t("customerPortal.verified")
                      : t("customerPortal.notVerified")}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    {t("customerPortal.registrationStatus")}
                  </dt>
                  <dd className="mt-1 text-white">
                    {workflowLabel(account.workflow_status)}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold uppercase tracking-wide text-slate-400">
                    {t("customerPortal.accountStatus")}
                  </dt>
                  <dd className="mt-1 text-white">
                    {accountLabel(account.account_status)}
                  </dd>
                </div>
              </dl>
              {account.workflow_status === "REJECTED" ? (
                <div
                  className="mt-6 rounded-xl border border-rose-300/20 bg-rose-300/5 p-4 text-sm leading-6 text-rose-100"
                  role="status"
                >
                  <p>{t("customerPortal.rejectedNotice")}</p>
                  {account.rejection_message && (
                    <p className="mt-3 whitespace-pre-wrap font-medium">
                      {account.rejection_message}
                    </p>
                  )}
                </div>
              ) : account.account_status === "PENDING" ? (
                <p className="mt-6 rounded-xl border border-amber-300/20 bg-amber-300/5 p-4 text-sm leading-6 text-amber-100">
                  {t("customerPortal.pendingNotice")}
                </p>
              ) : null}
              {account.account_status === "INACTIVE" && (
                <p className="mt-6 rounded-xl border border-amber-300/20 bg-amber-300/5 p-4 text-sm leading-6 text-amber-100">
                  {t("customerPortal.inactiveNotice")}
                </p>
              )}
            </>
          ) : null}
        </section>

        {account && (account.subscriptions?.length || account.payments?.length) ? (
          <section className="mt-6 rounded-2xl border border-white/10 bg-[#0d1d2f] p-6 sm:p-8">
            <h2 className="text-xl font-semibold">{t("customerPortal.subscriptions")}</h2>
            <div className="mt-5 space-y-3">
              {(account.subscriptions ?? []).map((subscription) => (
                <article key={subscription.subscription_id} className="rounded-xl border border-white/10 p-4">
                  <div className="flex flex-wrap justify-between gap-3">
                    <div>
                      <p className="font-semibold text-white">{subscription.plan_name}</p>
                      <p className="mt-1 text-sm text-slate-300">
                        {subscription.status} · {subscription.price} {subscription.currency}/{subscription.billing_interval}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        {t("customerPortal.quotas", {
                          cameras: subscription.max_camera_count ?? "∞",
                          devices: subscription.max_device_count ?? "∞",
                        })}
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        {t("customerPortal.entitledFeatures")}: {subscription.effective_feature_keys.join(", ") || "—"}
                      </p>
                      {subscription.license_status && (
                        <p className="mt-1 text-xs text-slate-400">
                          {t("customerPortal.licenseStatus")}: {subscription.license_status}
                          {subscription.entitlement_version !== null &&
                            subscription.entitlement_version !== undefined &&
                            ` · v${subscription.entitlement_version}`}
                        </p>
                      )}
                    </div>
                    <p className="text-sm text-slate-300">
                      {t("customerPortal.renewalDate")}: {subscription.renewal_at
                        ? new Date(subscription.renewal_at).toLocaleDateString(i18n.language)
                        : "—"}
                    </p>
                  </div>
                </article>
              ))}
            </div>
            {pendingSubscription && (
              <form onSubmit={(event) => void submitPayment(event)} className="mt-5 grid gap-3 sm:grid-cols-2">
                <h3 className="text-base font-semibold sm:col-span-2">{t("customerPortal.submitPayment")}</h3>
                <input required value={paymentReference} onChange={(event) => setPaymentReference(event.target.value)} placeholder={t("customerPortal.paymentReference")} aria-label={t("customerPortal.paymentReference")} className="rounded-lg border border-white/10 bg-[#07111f] px-3 py-2 text-sm text-white" />
                <input required type="number" min="0.01" step="0.01" value={paymentAmount} onChange={(event) => setPaymentAmount(event.target.value)} placeholder={`${t("customerPortal.paymentAmount")} (${pendingSubscription.currency})`} aria-label={t("customerPortal.paymentAmount")} className="rounded-lg border border-white/10 bg-[#07111f] px-3 py-2 text-sm text-white" />
                <input value={paymentNote} onChange={(event) => setPaymentNote(event.target.value)} placeholder={t("customerPortal.paymentNote")} aria-label={t("customerPortal.paymentNote")} className="rounded-lg border border-white/10 bg-[#07111f] px-3 py-2 text-sm text-white sm:col-span-2" />
                <button type="submit" disabled={submittingPayment} className="w-fit rounded-lg bg-emerald-500 px-4 py-2 text-sm font-semibold text-[#07120d] disabled:opacity-50">
                  {submittingPayment ? t("customerPortal.submitting") : t("customerPortal.submitPayment")}
                </button>
                {paymentMessage && <p role="status" className="self-center text-sm text-slate-300">{paymentMessage}</p>}
              </form>
            )}
            {(account.payments ?? []).length > 0 && (
              <div className="mt-6">
                <h3 className="font-semibold">{t("customerPortal.paymentHistory")}</h3>
                <ul className="mt-2 space-y-2 text-sm text-slate-300">
                  {(account.payments ?? []).map((payment) => (
                    <li key={payment.payment_id} className="flex flex-wrap justify-between gap-2 border-t border-white/10 pt-2">
                      <span>{payment.status} · {payment.amount} {payment.currency} · {payment.external_reference}</span>
                      {payment.decision_note && <span>{payment.decision_note}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        ) : null}

        {account?.account_status === "ACTIVE" &&
          account.workflow_status === "PLATFORM_CUSTOMER" && (
            <section className="mt-6 rounded-2xl border border-white/10 bg-[#0d1d2f] p-6 sm:p-8">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <Monitor className="text-emerald-400" size={21} />
                  <h2 className="text-xl font-semibold">
                    {t("customerPortal.desktopDevices")}
                  </h2>
                </div>
                {desktopDevices && (
                  <p className="text-sm text-slate-300">
                    {t("customerPortal.deviceQuota", {
                      active: desktopDevices.active_device_count,
                      limit: desktopDevices.effective_device_limit ?? "∞",
                    })}
                  </p>
                )}
              </div>
              {devicesLoading ? (
                <Loader2 className="mt-5 animate-spin text-emerald-400" size={18} />
              ) : deviceError ? (
                <div className="mt-5" role="alert">
                  <p className="text-sm text-rose-300">
                    {t("customerPortal.devicesLoadFailed")}
                  </p>
                  <button
                    type="button"
                    onClick={() => void loadDesktopDevices()}
                    className="mt-3 rounded-lg border border-white/15 px-3 py-2 text-sm text-white"
                  >
                    {t("customerPortal.retry")}
                  </button>
                </div>
              ) : desktopDevices?.items.length ? (
                <ul className="mt-5 divide-y divide-white/10">
                  {desktopDevices.items.map((device) => (
                    <li
                      key={device.device_id}
                      className="flex flex-wrap items-center justify-between gap-4 py-4"
                    >
                      <div>
                        <p className="font-medium text-white">{device.display_name}</p>
                        <p className="mt-1 text-xs text-slate-400">
                          {device.platform} · {device.status} · {device.app_version}
                        </p>
                        <p className="mt-1 text-xs text-slate-500">
                          {t("customerPortal.deviceLastSeen", {
                            date: new Date(device.last_seen_at).toLocaleString(
                              i18n.language,
                            ),
                          })}
                        </p>
                      </div>
                      {device.status === "active" && (
                        <button
                          type="button"
                          disabled={revokingDeviceId === device.device_id}
                          onClick={() => void revokeDesktopDevice(device.device_id)}
                          className="rounded-lg border border-rose-300/30 px-3 py-2 text-sm text-rose-200 disabled:opacity-50"
                        >
                          {revokingDeviceId === device.device_id
                            ? t("customerPortal.revokingDevice")
                            : t("customerPortal.revokeDevice")}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-5 text-sm text-slate-400">
                  {t("customerPortal.noDesktopDevices")}
                </p>
              )}
            </section>
          )}

        <section className="mt-6 grid gap-4 md:grid-cols-3">
          <Link
            to="/install"
            className="rounded-2xl border border-white/10 bg-[#0d1d2f] p-5 transition hover:border-emerald-300/40"
          >
            <BookOpen className="text-emerald-400" size={20} />
            <h2 className="mt-4 font-semibold text-white">
              {t("customerPortal.installGuide")}
            </h2>
            <p className="mt-2 text-sm leading-6 text-slate-300">
              {t("customerPortal.installGuideDescription")}
            </p>
          </Link>
          <Link
            to="/download"
            className="rounded-2xl border border-white/10 bg-[#0d1d2f] p-5 transition hover:border-emerald-300/40"
          >
            <Download className="text-emerald-400" size={20} />
            <h2 className="mt-4 font-semibold text-white">
              {t("customerPortal.desktopDownload")}
            </h2>
            <p className="mt-2 text-sm leading-6 text-slate-300">
              {t("customerPortal.downloadDescription")}
            </p>
          </Link>
          <Link
            to="/support"
            className="rounded-2xl border border-white/10 bg-[#0d1d2f] p-5 transition hover:border-emerald-300/40"
          >
            <CircleHelp className="text-emerald-400" size={20} />
            <h2 className="mt-4 font-semibold text-white">
              {t("customerPortal.support")}
            </h2>
            <p className="mt-2 text-sm leading-6 text-slate-300">
              {t("customerPortal.supportDescription")}
            </p>
          </Link>
        </section>
      </div>
    </main>
  );
};

export default CustomerPortal;
