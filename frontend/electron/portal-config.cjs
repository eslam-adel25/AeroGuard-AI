"use strict";

const releaseConfig = require("../portal-config.json");

const PORTAL_ROUTES = Object.freeze({
  register: "/register",
  login: "/login",
  account: "/portal",
  desktopAuthorize: "/desktop/authorize",
  install: "/install",
  download: "/download",
});
const CONTACT_EXTERNAL_URLS = Object.freeze([
  "https://github.com/eslam-adel25",
  "https://www.linkedin.com/in/eslam-adel-jadalrab-808862361",
  "https://www.facebook.com/eslam20057",
]);

function normalizePortalOrigin(value) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error("Portal origin must be a valid HTTPS origin.");
  }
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
}

function getPortalOrigin({
  env = process.env,
  isPackaged = true,
  config = releaseConfig,
} = {}) {
  const developmentOrigin = env.AEROGUARD_DEV_PORTAL_ORIGIN?.trim();
  if (!isPackaged && developmentOrigin) {
    return normalizePortalOrigin(developmentOrigin);
  }

  const origin = normalizePortalOrigin(config.portalOrigin);
  if (!Array.isArray(config.allowedPortalOrigins)) {
    throw new Error("Portal release origin allowlist is missing.");
  }
  const allowedOrigins = config.allowedPortalOrigins.map(normalizePortalOrigin);
  if (!allowedOrigins.includes(origin)) {
    throw new Error("Portal release origin is not in the configured allowlist.");
  }
  return origin;
}

function getPortalUrl(route, options) {
  if (!Object.hasOwn(PORTAL_ROUTES, route)) {
    throw new Error("Portal route is not allowed.");
  }
  const pathname = PORTAL_ROUTES[route];
  return new URL(pathname, getPortalOrigin(options)).toString();
}

function isAllowedPortalUrl(value, options) {
  try {
    const url = new URL(value);
    const origin = getPortalOrigin(options);
    return (
      url.origin === origin &&
      Object.values(PORTAL_ROUTES).includes(url.pathname) &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash
    );
  } catch {
    return false;
  }
}

function isAllowedExternalUrl(value, options) {
  if (isAllowedPortalUrl(value, options)) {
    return true;
  }
  try {
    const url = new URL(value);
    return (
      url.protocol === "https:" &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash &&
      CONTACT_EXTERNAL_URLS.includes(url.href)
    );
  } catch {
    return false;
  }
}

function installExternalNavigationHandlers(
  webContents,
  { shell, portalOptions, getInternalOrigin },
) {
  const isInternalUrl = (value) => {
    try {
      const url = new URL(value);
      return (
        ["http:", "https:", "blob:"].includes(url.protocol) &&
        url.origin === getInternalOrigin()
      );
    } catch {
      return false;
    }
  };

  const openApprovedExternalUrl = (value) => {
    if (!isAllowedExternalUrl(value, portalOptions)) {
      return;
    }
    try {
      void shell.openExternal(value).catch((error) => {
        console.error("Could not open approved AeroGuard link:", error);
      });
    } catch (error) {
      console.error("Could not open approved AeroGuard link:", error);
    }
  };

  webContents.setWindowOpenHandler(({ url }) => {
    if (isInternalUrl(url)) {
      return { action: "allow" };
    }
    openApprovedExternalUrl(url);
    return { action: "deny" };
  });
  webContents.on("will-navigate", (event, url) => {
    if (isInternalUrl(url)) {
      return;
    }
    event.preventDefault();
    openApprovedExternalUrl(url);
  });
}

module.exports = {
  CONTACT_EXTERNAL_URLS,
  PORTAL_ROUTES,
  getPortalOrigin,
  getPortalUrl,
  installExternalNavigationHandlers,
  isAllowedExternalUrl,
  isAllowedPortalUrl,
  normalizePortalOrigin,
};
