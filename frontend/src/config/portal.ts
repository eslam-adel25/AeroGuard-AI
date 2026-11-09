import releaseConfig from "../../portal-config.json";

export type PortalRoute =
  | "register"
  | "login"
  | "account"
  | "desktopAuthorize"
  | "install"
  | "download";

const routePaths: Record<PortalRoute, string> = {
  register: "/register",
  login: "/login",
  account: "/portal",
  desktopAuthorize: "/desktop/authorize",
  install: "/install",
  download: "/download",
};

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

export const getPortalUrl = (route: PortalRoute) => {
  const developmentOrigin =
    import.meta.env.DEV &&
    import.meta.env.VITE_AEROGUARD_DEV_PORTAL_ORIGIN?.trim();
  const origin = normalizeOrigin(
    developmentOrigin || releaseConfig.portalOrigin,
  );
  if (
    !developmentOrigin &&
    !releaseConfig.allowedPortalOrigins
      .map(normalizeOrigin)
      .includes(origin)
  ) {
    throw new Error("Portal release origin is not in the configured allowlist.");
  }
  return new URL(routePaths[route], origin).toString();
};
