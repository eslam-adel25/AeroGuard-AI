import releaseConfig from "../../portal-config.json";
import { getApplicationMode } from "./portal-navigation.js";

const normalizeOrigin = (value: string) => {
  const url = new URL(value);
  if (
    url.protocol !== "https:" ||
    url.username ||
    url.password ||
    url.pathname !== "/" ||
    url.search ||
    url.hash
  ) {
    throw new Error("Portal origin must be a valid HTTPS origin.");
  }
  return url.origin;
};

export const getRegistrationPortalUrl = () => {
  const configuredApplicationMode = import.meta.env.VITE_AEROGUARD_APP_MODE;
  const isDesktopMode =
    configuredApplicationMode === "desktop"
      ? true
      : getApplicationMode(
          window.aeroguardDesktop,
          configuredApplicationMode,
        ) === "desktop";
  if (!isDesktopMode) return "/register";

  const origin = normalizeOrigin(releaseConfig.portalOrigin);
  if (!releaseConfig.allowedPortalOrigins.map(normalizeOrigin).includes(origin)) {
    throw new Error("Portal release origin is not in the configured allowlist.");
  }

  return new URL("/register", origin).toString();
};
