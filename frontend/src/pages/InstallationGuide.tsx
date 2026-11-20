import { ArrowLeft, CircleHelp, Download, ShieldCheck } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { getWindowsInstallerConfiguration } from "../config/desktop-download";

const InstallationGuide = () => {
  const { t } = useTranslation();
  const installer = getWindowsInstallerConfiguration(
    import.meta.env.VITE_AEROGUARD_WINDOWS_INSTALLER_URL,
    import.meta.env.VITE_AEROGUARD_WINDOWS_INSTALLER_VERSION,
  );

  return (
    <main className="min-h-screen bg-[#07111f] px-5 py-10 text-slate-100 sm:px-8 lg:px-12">
      <article className="mx-auto max-w-4xl">
        <Link
          to="/portal"
          className="inline-flex items-center gap-2 text-sm font-semibold text-slate-300 hover:text-white"
        >
          <ArrowLeft size={16} />
          {t("customerPortal.backToPortal")}
        </Link>
        <header className="mt-8">
          <p className="mb-3 text-xs font-bold uppercase tracking-[0.28em] text-emerald-400">
            AeroGuard AI
          </p>
          <h1 className="text-3xl font-semibold tracking-tight text-white sm:text-4xl">
            {t("customerPortal.installTitle")}
          </h1>
          <p className="mt-4 max-w-3xl leading-7 text-slate-300">
            {t("customerPortal.installIntro")}
          </p>
        </header>

        <section className="mt-8 rounded-2xl border border-amber-300/20 bg-amber-300/5 p-5 sm:p-6">
          <div className="flex items-center gap-3">
            <Download className="text-amber-200" size={20} />
            <h2 className="font-semibold text-amber-100">
              {installer.status === "available"
                ? t("customerPortal.downloadAvailable")
                : t("customerPortal.releaseUnavailable")}
            </h2>
          </div>
          <p className="mt-3 text-sm leading-6 text-amber-100/80">
            {installer.status === "available"
              ? t("customerPortal.downloadAvailableDescription")
              : installer.status === "invalid"
                ? t("customerPortal.downloadInvalid")
                : t("customerPortal.releaseUnavailableDescription")}
          </p>
          {installer.status === "available" && installer.version && (
            <p className="mt-3 text-sm text-amber-100/80">
              {t("customerPortal.installerVersion", {
                version: installer.version,
              })}
            </p>
          )}
          {installer.status === "available" ? (
            <a
              href={installer.url}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-4 inline-flex rounded-lg border border-amber-200/30 px-4 py-2 text-sm font-semibold text-amber-50 hover:bg-amber-200/5"
            >
              {t("customerPortal.downloadButton")}
            </a>
          ) : (
            <Link
              to="/download"
              className="mt-4 inline-flex rounded-lg border border-amber-200/30 px-4 py-2 text-sm font-semibold text-amber-50 hover:bg-amber-200/5"
            >
              {t("customerPortal.checkDownload")}
            </Link>
          )}
        </section>

        <section className="mt-6 rounded-2xl border border-white/10 bg-[#0d1d2f] p-5 sm:p-7">
          <div className="flex items-center gap-3">
            <ShieldCheck className="text-emerald-400" size={20} />
            <h2 className="text-lg font-semibold text-white">
              {t("customerPortal.installStepsTitle")}
            </h2>
          </div>
          <ol className="mt-5 list-decimal space-y-4 ps-6 text-sm leading-7 text-slate-300">
            <li>{t("customerPortal.installStepOne")}</li>
            <li>{t("customerPortal.installStepTwo")}</li>
            <li>{t("customerPortal.installStepThree")}</li>
            <li>{t("customerPortal.installStepFour")}</li>
          </ol>
        </section>

        <section className="mt-6 rounded-2xl border border-white/10 bg-[#0d1d2f] p-5 sm:p-7">
          <div className="flex items-center gap-3">
            <CircleHelp className="text-emerald-400" size={20} />
            <h2 className="text-lg font-semibold text-white">
              {t("customerPortal.activationTitle")}
            </h2>
          </div>
          <p className="mt-3 text-sm leading-7 text-slate-300">
            {t("customerPortal.activationDescription")}
          </p>
          <Link
            to="/support"
            className="mt-4 inline-flex text-sm font-semibold text-emerald-300 hover:text-emerald-200"
          >
            {t("customerPortal.support")}
          </Link>
        </section>
      </article>
    </main>
  );
};

export default InstallationGuide;
