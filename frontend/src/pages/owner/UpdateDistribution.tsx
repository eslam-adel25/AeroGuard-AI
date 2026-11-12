import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { ownerService, type OwnerDesktopRelease, type OwnerUpdatePolicy } from "../../services/ownerService";

const UpdateDistribution = () => {
  const { t, i18n } = useTranslation();
  const [policy, setPolicy] = useState<OwnerUpdatePolicy | null>(null);
  const [releases, setReleases] = useState<OwnerDesktopRelease[]>([]);
  const [minimumVersion, setMinimumVersion] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [policyResponse, releasesResponse] = await Promise.all([
        ownerService.getUpdatePolicy(),
        ownerService.listDesktopReleases(),
      ]);
      setPolicy(policyResponse.data);
      setMinimumVersion(policyResponse.data.minimumSupportedVersion || "");
      setReleases(releasesResponse.data);
    } catch (requestError) {
      console.error("Could not load Desktop release controls", requestError);
      setError(t("owner.updates.loadFailed"));
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  const savePolicy = async () => {
    if (!policy) return;
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const { data } = await ownerService.updateUpdatePolicy({
        distribution_enabled: policy.distributionEnabled,
        mandatory: policy.mandatory,
        auto_download: policy.autoDownload,
        minimum_supported_version: minimumVersion.trim() || null,
        check_interval_seconds: policy.checkIntervalSeconds,
      });
      setPolicy(data);
      setMinimumVersion(data.minimumSupportedVersion || "");
      setMessage(t("owner.updates.saved"));
    } catch (requestError) {
      console.error("Could not save Desktop update policy", requestError);
      setError(t("owner.updates.saveFailed"));
    } finally {
      setSaving(false);
    }
  };

  const retractRelease = async (release: OwnerDesktopRelease) => {
    const reason = window.prompt(
      t("owner.updates.retractPrompt", { version: release.version }),
      t("owner.updates.defaultRetractReason"),
    );
    if (!reason?.trim()) return;
    setError("");
    setMessage("");
    try {
      await ownerService.retractDesktopRelease(release.releaseId, reason.trim());
      await load();
      setMessage(t("owner.updates.retracted", { version: release.version }));
    } catch (requestError) {
      console.error("Could not retract Desktop release", requestError);
      setError(t("owner.updates.retractFailed"));
    }
  };

  return (
    <section className="mx-auto max-w-6xl space-y-6">
      <header>
        <p className="text-sm font-medium text-[#adc6ff]">{t("owner.workflow")}</p>
        <h1 className="mt-2 text-3xl font-semibold">{t("owner.updates.title")}</h1>
        <p className="mt-2 text-sm text-gray-400">{t("owner.updates.description")}</p>
      </header>

      {error && <p role="alert" className="rounded-xl border border-rose-400/20 bg-rose-400/5 p-4 text-sm text-rose-200">{error}</p>}
      {message && <p role="status" className="rounded-xl border border-emerald-400/20 bg-emerald-400/5 p-4 text-sm text-emerald-200">{message}</p>}
      {loading ? (
        <p className="rounded-2xl border border-white/10 bg-[#111419] p-8 text-sm text-gray-400">{t("common.loading")}</p>
      ) : (
        <>
          {policy && (
            <section className="space-y-5 rounded-2xl border border-white/10 bg-[#111419] p-6">
              <h2 className="text-lg font-semibold">{t("owner.updates.policyTitle")}</h2>
              <label className="flex items-center gap-3 text-sm text-gray-200">
                <input
                  type="checkbox"
                  checked={policy.distributionEnabled}
                  onChange={(event) => setPolicy({ ...policy, distributionEnabled: event.target.checked })}
                />
                {t("owner.updates.distributionEnabled")}
              </label>
              <label className="flex items-center gap-3 text-sm text-gray-200">
                <input
                  type="checkbox"
                  checked={policy.mandatory}
                  onChange={(event) => setPolicy({ ...policy, mandatory: event.target.checked })}
                />
                {t("owner.updates.mandatory")}
              </label>
              <label className="flex items-center gap-3 text-sm text-gray-200">
                <input
                  type="checkbox"
                  checked={policy.autoDownload}
                  onChange={(event) => setPolicy({ ...policy, autoDownload: event.target.checked })}
                />
                {t("owner.updates.autoDownload")}
              </label>
              <label className="grid max-w-md gap-2 text-sm text-gray-300">
                {t("owner.updates.minimumVersion")}
                <input
                  value={minimumVersion}
                  onChange={(event) => setMinimumVersion(event.target.value)}
                  placeholder="1.0.0"
                  className="rounded-lg border border-white/10 bg-[#0c0e12] px-3 py-2 text-white"
                />
              </label>
              <label className="grid max-w-md gap-2 text-sm text-gray-300">
                {t("owner.updates.checkInterval")}
                <input
                  type="number"
                  min={900}
                  max={604800}
                  step={900}
                  value={policy.checkIntervalSeconds}
                  onChange={(event) => setPolicy({
                    ...policy,
                    checkIntervalSeconds: Number(event.target.value),
                  })}
                  className="rounded-lg border border-white/10 bg-[#0c0e12] px-3 py-2 text-white"
                />
              </label>
              {policy.mandatory && !policy.autoDownload && (
                <p className="text-sm text-amber-300">{t("owner.updates.mandatoryRequiresDownload")}</p>
              )}
              <button
                type="button"
                onClick={() => void savePolicy()}
                disabled={saving || (policy.mandatory && !policy.autoDownload)}
                className="rounded-xl bg-[#adc6ff] px-4 py-2 text-sm font-semibold text-[#111722] disabled:opacity-50"
              >
                {saving ? t("common.loading") : t("owner.updates.savePolicy")}
              </button>
            </section>
          )}

          <section className="overflow-hidden rounded-2xl border border-white/10 bg-[#111419]">
            <div className="border-b border-white/10 px-6 py-4">
              <h2 className="text-lg font-semibold">{t("owner.updates.historyTitle")}</h2>
            </div>
            {releases.length === 0 ? (
              <p className="p-6 text-sm text-gray-400">{t("owner.updates.noReleases")}</p>
            ) : (
              <div className="divide-y divide-white/[0.06]">
                {releases.map((release) => (
                  <article key={release.releaseId} className="flex flex-wrap items-center justify-between gap-4 px-6 py-4">
                    <div>
                      <p className="font-medium">v{release.version} · {release.channel}</p>
                      <p className="mt-1 text-xs text-gray-400">
                        {release.platform}/{release.architecture} · {t(`owner.updates.status.${release.status}`)} ·{" "}
                        {new Date(release.createdAt).toLocaleString(i18n.language)}
                      </p>
                      {release.withdrawalReason && (
                        <p className="mt-1 text-xs text-amber-300">{release.withdrawalReason}</p>
                      )}
                    </div>
                    {release.status === "published" && (
                      <button
                        type="button"
                        onClick={() => void retractRelease(release)}
                        className="rounded-lg border border-rose-300/30 px-3 py-2 text-xs font-semibold text-rose-200"
                      >
                        {t("owner.updates.retract")}
                      </button>
                    )}
                  </article>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </section>
  );
};

export default UpdateDistribution;
