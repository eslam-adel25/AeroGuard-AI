import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { LogOut, Shield } from "lucide-react";
import { useTranslation } from "react-i18next";
import LanguageSwitcher from "./LanguageSwitcher";

interface WebsiteHeaderProps {
  variant?: "website" | "owner";
  isDesktopMode?: boolean;
  isAuthenticated?: boolean;
  isOwner?: boolean;
  isResolvingAuth?: boolean;
  showCustomerPortalLink?: boolean;
  onLogout?: () => void;
  leftContent?: ReactNode;
  rightContent?: ReactNode;
}

const WebsiteHeader = ({
  variant = "website",
  isDesktopMode = false,
  isAuthenticated = false,
  isOwner = false,
  isResolvingAuth = false,
  showCustomerPortalLink = false,
  onLogout,
  leftContent,
  rightContent,
}: WebsiteHeaderProps) => {
  const { t } = useTranslation();

  if (variant === "owner") {
    return (
      <header className="flex items-center justify-between border-b border-white/10 px-5 py-4 md:px-8">
        {leftContent}
        <div className="flex items-center gap-4">
          {rightContent}
          <button
            type="button"
            onClick={onLogout}
            className="inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-gray-200 transition hover:bg-white/5 hover:text-white"
          >
            <LogOut size={16} aria-hidden="true" />
            {t("sidebar.logout")}
          </button>
          <LanguageSwitcher />
        </div>
      </header>
    );
  }

  if (isDesktopMode) return null;

  return (
    <header className="w-full border-b border-white/10 bg-[#0c0e12] text-white">
      <div className="mx-auto flex min-h-[4.25rem] max-w-screen-2xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
        <Link
          to="/"
          className="flex items-center gap-2"
          aria-label={t("app.title")}
        >
          <span className="rounded-lg bg-[#adc6ff] p-1.5">
            <Shield
              className="text-[#0c0e12]"
              size={20}
              fill="currentColor"
              aria-hidden="true"
            />
          </span>
          <span className="text-xl font-bold tracking-tight">AeroGuard AI</span>
        </Link>

        <div className="flex flex-wrap items-center justify-end gap-3">
          {!isResolvingAuth && !isOwner && !isAuthenticated && (
            <nav className="flex items-center gap-3" aria-label={t("app.title")}>
              <Link
                to="/login"
                className="rounded-lg px-3 py-2 text-sm font-medium text-gray-200 transition hover:bg-white/5 hover:text-white"
              >
                {t("common.login")}
              </Link>
              <Link
                to="/register"
                className="rounded-lg bg-[#adc6ff] px-3 py-2 text-sm font-semibold text-[#0c0e12] transition hover:bg-[#c3d5ff]"
              >
                {t("common.createAccount")}
              </Link>
            </nav>
          )}

          {!isResolvingAuth && isAuthenticated && isOwner && (
            <nav
              className="flex items-center gap-3"
              aria-label={t("owner.navigation.label")}
            >
              <Link
                to="/owner"
                className="rounded-lg px-3 py-2 text-sm font-medium text-gray-200 transition hover:bg-white/5 hover:text-white"
              >
                {t("owner.header")}
              </Link>
            </nav>
          )}

          {!isResolvingAuth && isAuthenticated && !isOwner && (
            <nav
              className="flex items-center gap-3"
              aria-label={t("customerPortal.title")}
            >
              {showCustomerPortalLink && (
                <Link
                  to="/portal"
                  className="rounded-lg px-3 py-2 text-sm font-medium text-gray-200 transition hover:bg-white/5 hover:text-white"
                >
                  {t("customerPortal.title")}
                </Link>
              )}
              <Link
                to="/download"
                className="rounded-lg px-3 py-2 text-sm font-medium text-gray-200 transition hover:bg-white/5 hover:text-white"
              >
                {t("customerPortal.desktopDownload")}
              </Link>
              <Link
                to="/install"
                className="rounded-lg px-3 py-2 text-sm font-medium text-gray-200 transition hover:bg-white/5 hover:text-white"
              >
                {t("customerPortal.installGuide")}
              </Link>
            </nav>
          )}

          {!isResolvingAuth && isAuthenticated && (
            <button
              type="button"
              onClick={onLogout}
              className="inline-flex items-center gap-2 rounded-lg border border-white/10 px-3 py-2 text-sm font-medium text-gray-200 transition hover:bg-white/5 hover:text-white"
            >
              <LogOut size={16} aria-hidden="true" />
              {t("sidebar.logout")}
            </button>
          )}
          <LanguageSwitcher />
        </div>
      </div>
    </header>
  );
};

export default WebsiteHeader;
