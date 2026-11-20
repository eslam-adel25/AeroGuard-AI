import { useState } from "react";
import { ArrowLeft, Download, ShieldAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { portalService } from "../services/portalService";

const DownloadPage = () => {
  const { t } = useTranslation();
  const [isDownloading, setIsDownloading] = useState(false);
  const [downloadFailed, setDownloadFailed] = useState(false);

  const startDownload = async () => {
    setIsDownloading(true);
    setDownloadFailed(false);
    try {
      const { data } = await portalService.getEarlyAccessInstaller();
      const downloadUrl = new URL(data.download_url);
      if (
        downloadUrl.protocol !== "https:" ||
        !downloadUrl.searchParams.has("X-Amz-Signature")
      ) {
        throw new Error("Invalid signed download URL");
      }
      window.location.assign(downloadUrl.href);
    } catch {
      setDownloadFailed(true);
      setIsDownloading(false);
    }
  };

  return (
    <main className="min-h-screen bg-[#07111f] px-5 py-10 text-slate-100 sm:px-8 lg:px-12">
      <div className="mx-auto max-w-3xl">
        <Link
          to="/portal"
          className="inline-flex items-center gap-2 text-sm font-semibold text-slate-300 hover:text-white"
        >
          <ArrowLeft size={16} />
          {t("customerPortal.backToPortal")}
        </Link>
        <section className="mt-8 rounded-2xl border border-white/10 bg-[#0d1d2f] p-6 sm:p-8">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-amber-300/10 text-amber-200">
            <ShieldAlert size={24} />
          </div>
          <h1 className="mt-5 text-3xl font-semibold text-white">
            {t("customerPortal.downloadTitle")}
          </h1>
          <p className="mt-4 leading-7 text-slate-300">
            {t("customerPortal.earlyAccessDescription")}
          </p>
          <div className="mt-6 space-y-3 text-sm text-slate-300">
            <p>{t("customerPortal.earlyAccessLabel")}</p>
            <p>{t("customerPortal.installerVersion", { version: "1.0.0" })}</p>
            <p>{t("customerPortal.installerPlatform")}</p>
            <p>{t("customerPortal.installerSize")}</p>
            <p className="break-all">
              {t("customerPortal.installerSha256")}
              <span className="ml-1 font-mono text-xs text-slate-400">
                E9F10D041D3C8300379D13D6792E9A3E107AD38280CF72EDA0209DD7A17590D2
              </span>
            </p>
          </div>
          <button
            type="button"
            disabled={isDownloading}
            onClick={startDownload}
            className="mt-6 inline-flex items-center gap-2 rounded-lg bg-emerald-500 px-5 py-3 text-sm font-semibold text-[#07111f] transition hover:bg-emerald-400 disabled:cursor-wait disabled:opacity-70"
          >
            <Download size={17} />
            {isDownloading
              ? t("customerPortal.downloadStarting")
              : t("customerPortal.downloadButton")}
          </button>
          {downloadFailed && (
            <p role="alert" className="mt-3 text-sm text-rose-300">
              {t("customerPortal.downloadRequestFailed")}
            </p>
          )}
          <p className="mt-5 text-sm leading-6 text-slate-400">
            {t("customerPortal.sharedReleaseNotice")}
          </p>
          <Link
            to="/install"
            className="mt-5 inline-flex text-sm font-semibold text-emerald-300 hover:text-emerald-200"
          >
            {t("customerPortal.installTitle")}
          </Link>
        </section>
      </div>
    </main>
  );
};

export default DownloadPage;
