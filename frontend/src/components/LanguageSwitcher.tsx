import { useTranslation } from "react-i18next";
import { Globe } from "lucide-react";

const LanguageSwitcher = () => {
  const { i18n, t } = useTranslation();

  const toggleLanguage = () => {
    const currentLanguage = i18n.resolvedLanguage || i18n.language;
    const nextLanguage = currentLanguage.startsWith("ar") ? "en" : "ar";
    void i18n.changeLanguage(nextLanguage);
    if (window.aeroguardDesktop?.isDesktop) {
      localStorage.setItem("ag_language", nextLanguage);
    }
  };

  return (
    <button
      type="button"
      onClick={toggleLanguage}
      className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/10 px-3 py-2 text-sm font-semibold text-white shadow-lg shadow-black/20 transition-all duration-200 hover:-translate-y-0.5 hover:bg-white/20"
      aria-label={t("common.toggleLanguage")}
    >
      <Globe size={16} className="text-ag-danger" />
      <span className="tracking-[0.24em]">
        {(i18n.resolvedLanguage || i18n.language).startsWith("ar") ? "AR" : "EN"}
      </span>
    </button>
  );
};

export default LanguageSwitcher;
