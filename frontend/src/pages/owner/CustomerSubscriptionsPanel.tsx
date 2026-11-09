import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Loader2 } from "lucide-react";
import {
  ownerService,
  type CustomerSubscription,
  type SubscriptionPayment,
  type SubscriptionPlan,
} from "../../services/ownerService";

interface Props {
  customerProfileId: string;
}

interface PlanForm {
  name: string;
  description: string;
  currency: string;
  billing_interval: "monthly" | "quarterly" | "yearly";
  price: string;
  pricing_basis: "fixed" | "per_camera";
  max_camera_count: string;
  max_device_count: string;
  feature_keys: string;
}

const initialForm: PlanForm = {
  name: "",
  description: "",
  currency: "USD",
  billing_interval: "monthly",
  price: "",
  pricing_basis: "fixed",
  max_camera_count: "",
  max_device_count: "",
  feature_keys: "dashboard,cameras,analytics,alerts,profile,settings",
};

const CustomerSubscriptionsPanel = ({ customerProfileId }: Props) => {
  const { t, i18n } = useTranslation();
  const [plans, setPlans] = useState<SubscriptionPlan[]>([]);
  const [subscriptions, setSubscriptions] = useState<CustomerSubscription[]>([]);
  const [payments, setPayments] = useState<SubscriptionPayment[]>([]);
  const [selectedPlanId, setSelectedPlanId] = useState("");
  const [form, setForm] = useState(initialForm);
  const [editingPlanId, setEditingPlanId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [devices, setDevices] = useState<Awaited<
    ReturnType<typeof ownerService.listCustomerDevices>
  >["data"] | null>(null);
  const [deviceAudit, setDeviceAudit] = useState<
    Awaited<ReturnType<typeof ownerService.listDeviceAudit>>["data"]
  >([]);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [devicesError, setDevicesError] = useState(false);
  const [revokingDeviceId, setRevokingDeviceId] = useState<string | null>(null);

  const loadDevices = useCallback(async () => {
    setDevicesLoading(true);
    setDevicesError(false);
    try {
      const [deviceResponse, auditResponse] = await Promise.all([
        ownerService.listCustomerDevices(customerProfileId),
        ownerService.listDeviceAudit(customerProfileId),
      ]);
      setDevices(deviceResponse.data);
      setDeviceAudit(auditResponse.data);
    } catch (loadError) {
      console.error("Could not load customer Desktop devices", loadError);
      setDevicesError(true);
    } finally {
      setDevicesLoading(false);
    }
  }, [customerProfileId]);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [planResponse, subscriptionResponse] = await Promise.all([
        ownerService.listPlans(),
        ownerService.listSubscriptions(customerProfileId),
      ]);
      const paymentResults = await Promise.all(
        subscriptionResponse.data.map((subscription) =>
          ownerService.listPayments(subscription.subscription_id),
        ),
      );
      setPlans(planResponse.data);
      setSubscriptions(subscriptionResponse.data);
      setPayments(paymentResults.flatMap((result) => result.data));
      setSelectedPlanId((current) =>
        planResponse.data.some((plan) => plan.plan_id === current)
          ? current
          : planResponse.data.find((plan) => plan.is_enabled)?.plan_id ?? "",
      );
    } catch (loadError) {
      console.error("Could not load subscription information", loadError);
      setError(t("owner.subscriptions.loadFailed"));
    } finally {
      setLoading(false);
    }
  }, [customerProfileId, t]);

  useEffect(() => {
    void load();
    void loadDevices();
  }, [load, loadDevices]);

  const run = async (operation: () => Promise<unknown>): Promise<boolean> => {
    setSaving(true);
    setError("");
    try {
      await operation();
      await Promise.all([load(), loadDevices()]);
      return true;
    } catch (actionError) {
      console.error("Subscription action failed", actionError);
      setError(t("owner.subscriptions.actionFailed"));
      return false;
    } finally {
      setSaving(false);
    }
  };

  const revokeDevice = async (deviceId: string) => {
    if (!window.confirm(t("owner.devices.revokeConfirm"))) return;
    setRevokingDeviceId(deviceId);
    setDevicesError(false);
    try {
      await ownerService.revokeDevice(deviceId, "Revoked by platform Owner");
      await loadDevices();
    } catch (revokeError) {
      console.error("Could not revoke customer Desktop device", revokeError);
      setDevicesError(true);
    } finally {
      setRevokingDeviceId(null);
    }
  };

  const createPlan = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cameraCount =
      form.max_camera_count.trim() === "" ? null : Number(form.max_camera_count);
    const deviceCount =
      form.max_device_count.trim() === "" ? null : Number(form.max_device_count);
    if (
      !form.name.trim() ||
      !Number.isFinite(Number(form.price)) ||
      Number(form.price) < 0 ||
      (cameraCount !== null &&
        (!Number.isInteger(cameraCount) || cameraCount < 0)) ||
      (deviceCount !== null &&
        (!Number.isInteger(deviceCount) || deviceCount < 0)) ||
      (form.pricing_basis === "per_camera" && cameraCount === null)
    ) {
      setError(t("owner.subscriptions.invalidPlan"));
      return;
    }
    const payload = {
        name: form.name.trim(),
        description: form.description.trim() || null,
        currency: form.currency.trim().toUpperCase(),
        billing_interval: form.billing_interval,
        price: form.price,
        pricing_basis: form.pricing_basis,
        included_camera_count: cameraCount,
        max_camera_count: cameraCount,
        max_device_count: deviceCount,
        feature_keys: [...new Set(
          form.feature_keys.split(",").map((key) => key.trim()).filter(Boolean),
        )],
        is_enabled: plans.find((plan) => plan.plan_id === editingPlanId)?.is_enabled ?? true,
    };
    const saved = await run(() =>
      editingPlanId
        ? ownerService.updatePlan(editingPlanId, payload)
        : ownerService.createPlan(payload),
    );
    if (saved) {
      setForm(initialForm);
      setEditingPlanId(null);
    }
  };

  const latestSubscription = subscriptions.find((item) =>
    ["pending_payment", "active", "past_due", "suspended"].includes(item.status),
  );
  return (
    <section className="mt-6 rounded-2xl border border-white/10 bg-[#111419] p-5">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold">{t("owner.subscriptions.title")}</h2>
          <p className="mt-1 text-sm text-gray-400">
            {t("owner.subscriptions.description")}
          </p>
        </div>
        {loading && <Loader2 className="animate-spin text-[#adc6ff]" size={18} />}
      </header>
      {error && <p className="mt-4 text-sm text-rose-300" role="alert">{error}</p>}

      <div className="mt-5 grid gap-6 lg:grid-cols-2">
        <div>
          <h3 className="font-medium">{t("owner.subscriptions.assign")}</h3>
          <div className="mt-3 flex flex-wrap gap-2">
            <select
              aria-label={t("owner.subscriptions.plan")}
              value={selectedPlanId}
              onChange={(event) => setSelectedPlanId(event.target.value)}
              className="min-w-52 rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm"
            >
              <option value="">{t("owner.subscriptions.selectPlan")}</option>
              {plans.filter((plan) => plan.is_enabled).map((plan) => (
                <option key={plan.plan_id} value={plan.plan_id}>
                  {plan.name} · {plan.price} {plan.currency}/{plan.billing_interval}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={saving || !selectedPlanId || Boolean(latestSubscription)}
              onClick={() =>
                void run(() =>
                  ownerService.assignSubscription(customerProfileId, selectedPlanId),
                )
              }
              className="rounded-lg bg-emerald-500 px-4 py-2 text-sm font-semibold text-[#07120d] disabled:opacity-40"
            >
              {t("owner.subscriptions.assign")}
            </button>
          </div>
          {latestSubscription && (
            <p className="mt-2 text-xs text-gray-400">
              {t("owner.subscriptions.currentExists")}
            </p>
          )}
        </div>

        <form onSubmit={(event) => void createPlan(event)}>
          <h3 className="font-medium">
            {t(editingPlanId ? "owner.subscriptions.updatePlan" : "owner.subscriptions.createPlan")}
          </h3>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <input required aria-label={t("owner.subscriptions.name")} placeholder={t("owner.subscriptions.name")} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm" />
            <input required aria-label={t("owner.subscriptions.currency")} placeholder={t("owner.subscriptions.currency")} maxLength={3} value={form.currency} onChange={(event) => setForm({ ...form, currency: event.target.value })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm" />
            <input required aria-label={t("owner.subscriptions.price")} placeholder={t("owner.subscriptions.price")} type="number" min="0" step="0.01" value={form.price} onChange={(event) => setForm({ ...form, price: event.target.value })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm" />
            <select aria-label={t("owner.subscriptions.interval")} value={form.billing_interval} onChange={(event) => setForm({ ...form, billing_interval: event.target.value as PlanForm["billing_interval"] })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm">
              <option value="monthly">{t("owner.subscriptions.monthly")}</option>
              <option value="quarterly">{t("owner.subscriptions.quarterly")}</option>
              <option value="yearly">{t("owner.subscriptions.yearly")}</option>
            </select>
            <select aria-label={t("owner.subscriptions.pricingBasis")} value={form.pricing_basis} onChange={(event) => setForm({ ...form, pricing_basis: event.target.value as PlanForm["pricing_basis"] })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm">
              <option value="fixed">{t("owner.subscriptions.fixed")}</option>
              <option value="per_camera">{t("owner.subscriptions.perCamera")}</option>
            </select>
            <input aria-label={t("owner.subscriptions.maxCameras")} placeholder={t("owner.subscriptions.maxCameras")} type="number" min="0" value={form.max_camera_count} onChange={(event) => setForm({ ...form, max_camera_count: event.target.value })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm" />
            <input aria-label={t("owner.subscriptions.maxDevices")} placeholder={t("owner.subscriptions.maxDevices")} type="number" min="0" value={form.max_device_count} onChange={(event) => setForm({ ...form, max_device_count: event.target.value })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm" />
            <input aria-label={t("owner.subscriptions.features")} placeholder={t("owner.subscriptions.features")} value={form.feature_keys} onChange={(event) => setForm({ ...form, feature_keys: event.target.value })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm sm:col-span-2" />
            <input aria-label={t("owner.subscriptions.descriptionOptional")} placeholder={t("owner.subscriptions.descriptionOptional")} value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} className="rounded-lg border border-white/10 bg-[#0b0e12] px-3 py-2 text-sm sm:col-span-2" />
          </div>
          <button type="submit" disabled={saving} className="mt-3 rounded-lg border border-white/15 px-4 py-2 text-sm font-medium disabled:opacity-40">
            {t(editingPlanId ? "owner.subscriptions.updatePlan" : "owner.subscriptions.createPlan")}
          </button>
          {editingPlanId && (
            <button type="button" onClick={() => { setEditingPlanId(null); setForm(initialForm); }} className="ml-2 mt-3 rounded-lg px-4 py-2 text-sm text-gray-300">
              {t("common.cancel")}
            </button>
          )}
        </form>
      </div>

      {plans.length > 0 && (
        <div className="mt-6">
          <h3 className="font-medium">{t("owner.subscriptions.plans")}</h3>
          <ul className="mt-2 divide-y divide-white/10">
            {plans.map((plan) => (
              <li key={plan.plan_id} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
                <span>{plan.name} · {plan.price} {plan.currency} · {plan.max_camera_count ?? "∞"} {t("owner.subscriptions.cameras")} · {plan.max_device_count ?? "∞"} {t("owner.subscriptions.devices")}</span>
                <span className="flex gap-3">
                  <button type="button" disabled={saving} onClick={() => {
                    setEditingPlanId(plan.plan_id);
                    setForm({
                      name: plan.name,
                      description: plan.description ?? "",
                      currency: plan.currency,
                      billing_interval: plan.billing_interval,
                      price: String(plan.price),
                      pricing_basis: plan.pricing_basis,
                      max_camera_count: plan.max_camera_count === null ? "" : String(plan.max_camera_count),
                      max_device_count: plan.max_device_count === null ? "" : String(plan.max_device_count),
                      feature_keys: plan.feature_keys.join(","),
                    });
                  }} className="text-[#adc6ff] disabled:opacity-40">
                    {t("owner.subscriptions.edit")}
                  </button>
                  <button type="button" disabled={saving} onClick={() => void run(() => ownerService.updatePlan(plan.plan_id, { is_enabled: !plan.is_enabled }))} className="text-[#adc6ff] disabled:opacity-40">
                    {plan.is_enabled ? t("owner.subscriptions.disable") : t("owner.subscriptions.enable")}
                  </button>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-6">
        <h3 className="font-medium">{t("owner.subscriptions.history")}</h3>
        {subscriptions.length === 0 ? (
          <p className="mt-2 text-sm text-gray-400">{t("owner.subscriptions.none")}</p>
        ) : (
          <div className="mt-2 space-y-3">
            {subscriptions.map((subscription) => {
              const subscriptionPayments = payments.filter(
                (payment) => payment.subscription_id === subscription.subscription_id,
              );
              return (
                <article key={subscription.subscription_id} className="rounded-xl border border-white/10 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="text-sm">
                      <p className="font-semibold">{subscription.status} · {subscription.price_snapshot} {subscription.currency_snapshot}/{subscription.billing_interval_snapshot}</p>
                      <p className="mt-1 text-xs text-gray-400">
                        {t("owner.subscriptions.quotas", {
                          cameras: subscription.max_camera_count ?? "∞",
                          devices: subscription.max_device_count ?? "∞",
                        })}
                      </p>
                      <p className="mt-1 text-xs text-gray-500">
                        {t("owner.subscriptions.renews")}: {subscription.renewal_at ? new Date(subscription.renewal_at).toLocaleDateString(i18n.language) : "—"}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {["active", "past_due", "suspended"].includes(subscription.status) && (
                        <button type="button" disabled={saving} onClick={() => void run(() => ownerService.renewSubscription(subscription.subscription_id))} className="rounded border border-white/15 px-2 py-1 text-xs">{t("owner.subscriptions.renew")}</button>
                      )}
                      {subscription.status === "active" && (
                        <>
                          <button type="button" disabled={saving} onClick={() => void run(() => ownerService.updateSubscriptionStatus(subscription.subscription_id, "suspended"))} className="rounded border border-white/15 px-2 py-1 text-xs">{t("owner.subscriptions.suspend")}</button>
                        </>
                      )}
                      {["active", "past_due", "suspended", "pending_payment"].includes(subscription.status) && (
                        <button type="button" disabled={saving} onClick={() => void run(() => ownerService.updateSubscriptionStatus(subscription.subscription_id, "cancelled"))} className="rounded border border-rose-300/30 px-2 py-1 text-xs text-rose-200">{t("owner.subscriptions.cancel")}</button>
                      )}
                      {subscription.status === "active" && (
                        <button type="button" disabled={saving} onClick={() => void run(() => ownerService.updateSubscriptionStatus(subscription.subscription_id, "past_due"))} className="rounded border border-amber-300/30 px-2 py-1 text-xs text-amber-200">{t("owner.subscriptions.markPastDue")}</button>
                      )}
                    </div>
                  </div>
                  {subscriptionPayments.map((payment) => (
                    <div key={payment.payment_id} className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-3 text-xs">
                      <span>{payment.status} · {payment.amount} {payment.currency} · {payment.external_reference}</span>
                      {payment.status === "submitted" && (
                        <span className="flex gap-2">
                          <button type="button" disabled={saving} onClick={() => void run(() => ownerService.approvePayment(payment.payment_id))} className="text-emerald-300">{t("owner.subscriptions.approve")}</button>
                          <button type="button" disabled={saving} onClick={() => void run(() => ownerService.rejectPayment(payment.payment_id))} className="text-rose-300">{t("owner.subscriptions.reject")}</button>
                        </span>
                      )}
                      {payment.decision_note && <span className="text-gray-400">{payment.decision_note}</span>}
                    </div>
                  ))}
                </article>
              );
            })}
          </div>
        )}
      </div>
      {saving && <p className="sr-only" role="status">{t("common.processing")}</p>}
      <section className="mt-7 border-t border-white/10 pt-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-medium">{t("owner.devices.title")}</h3>
            {devices && (
              <p className="mt-1 text-xs text-gray-400">
                {t("owner.devices.quota", {
                  active: devices.active_device_count,
                  limit: devices.effective_device_limit ?? "∞",
                })}
              </p>
            )}
          </div>
          {devicesLoading && (
            <Loader2 className="animate-spin text-[#adc6ff]" size={17} />
          )}
        </header>
        {devicesError ? (
          <div role="alert" className="mt-3 text-sm text-rose-300">
            <p>{t("owner.devices.loadFailed")}</p>
            <button
              type="button"
              onClick={() => void loadDevices()}
              className="mt-2 text-[#adc6ff]"
            >
              {t("owner.devices.retry")}
            </button>
          </div>
        ) : devices?.items.length ? (
          <ul className="mt-3 divide-y divide-white/10">
            {devices.items.map((device) => (
              <li
                key={device.device_id}
                className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm"
              >
                <div>
                  <p className="font-medium">
                    {device.display_name} · {device.status}
                  </p>
                  <p className="mt-1 text-xs text-gray-400">
                    {device.platform} · {device.app_version} · {device.user_id}
                  </p>
                  <p className="mt-1 text-xs text-gray-500">
                    {t("owner.devices.lastSeen", {
                      date: new Date(device.last_seen_at).toLocaleString(
                        i18n.language,
                      ),
                    })}
                  </p>
                </div>
                {device.status === "active" && (
                  <button
                    type="button"
                    disabled={saving || revokingDeviceId === device.device_id}
                    onClick={() => void revokeDevice(device.device_id)}
                    className="rounded border border-rose-300/30 px-3 py-1.5 text-xs text-rose-200 disabled:opacity-50"
                  >
                    {revokingDeviceId === device.device_id
                      ? t("owner.devices.revoking")
                      : t("owner.devices.revoke")}
                  </button>
                )}
              </li>
            ))}
          </ul>
        ) : !devicesLoading ? (
          <p className="mt-3 text-sm text-gray-400">{t("owner.devices.none")}</p>
        ) : null}
        <h4 className="mt-5 text-sm font-medium">{t("owner.devices.audit")}</h4>
        {deviceAudit.length ? (
          <ul className="mt-2 space-y-2 text-xs text-gray-400">
            {deviceAudit.slice(0, 20).map((event) => (
              <li key={event.id} className="flex flex-wrap justify-between gap-2">
                <span>{event.event_type}</span>
                <time dateTime={event.created_at}>
                  {new Date(event.created_at).toLocaleString(i18n.language)}
                </time>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-xs text-gray-500">{t("owner.devices.noAudit")}</p>
        )}
      </section>
    </section>
  );
};

export default CustomerSubscriptionsPanel;
