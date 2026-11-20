import { useEffect, type ReactNode } from "react";
import { I18nextProvider } from "react-i18next";
import i18n from ".";

interface LanguageProviderProps {
  children: ReactNode;
}

const LanguageProvider = ({ children }: LanguageProviderProps) => {
  useEffect(() => {
    const isDesktopRuntime = window.aeroguardDesktop?.isDesktop === true;
    const updateDocumentLanguage = (language: string) => {
      document.documentElement.dir = "ltr";
      document.documentElement.lang = language;
      if (!isDesktopRuntime) {
        localStorage.setItem(
          "ag_language",
          language.startsWith("ar") ? "ar" : "en",
        );
      }
    };

    i18n.on("languageChanged", updateDocumentLanguage);
    const initialLanguage = isDesktopRuntime
      ? localStorage.getItem("ag_language") || "en"
      : i18n.resolvedLanguage || i18n.language || "en";
    updateDocumentLanguage(initialLanguage);
    if (isDesktopRuntime) void i18n.changeLanguage(initialLanguage);

    return () => {
      i18n.off("languageChanged", updateDocumentLanguage);
    };
  }, []);

  return <I18nextProvider i18n={i18n}>{children}</I18nextProvider>;
};

export default LanguageProvider;
