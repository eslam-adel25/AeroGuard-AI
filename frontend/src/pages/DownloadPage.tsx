import { ArrowLeft, Download, ShieldAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

const DownloadPage = () => {
  const { t } = useTranslation();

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
            {t("customerPortal.downloadUnavailable")}
          </p>
          <button
            type="button"
            disabled
            aria-disabled="true"
            className="mt-6 inline-flex cursor-not-allowed items-center gap-2 rounded-lg bg-slate-700 px-5 py-3 text-sm font-semibold text-slate-300 opacity-70"
          >
            <Download size={17} />
            {t("customerPortal.downloadNotReleased")}
          </button>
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
