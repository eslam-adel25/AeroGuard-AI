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

function normalizePortalOrigin(value, { allowLocalWebsiteHttp = false } = {}) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error(
      "Portal origin must be a valid HTTPS origin or the local Website development origin."
    );
  }
  const hostname = url.hostname.replace(/^\[|\]$/g, "").toLowerCase();
  const isLocalWebsiteHttp =
    allowLocalWebsiteHttp &&
    url.protocol === "http:" &&
    ["localhost", "127.0.0.1", "::1"].includes(hostname) &&
    url.port === "5173";
  if (
    (url.protocol !== "https:" && !isLocalWebsiteHttp) ||
    url.username ||
    url.password ||
    url.pathname !== "/" ||
    url.search ||
    url.hash
  ) {
    throw new Error(
      "Portal origin must be a valid HTTPS origin or the local Website development origin."
    );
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
    return normalizePortalOrigin(developmentOrigin, {
      allowLocalWebsiteHttp: true,
    });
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

function getDesktopUpdateConfig(options = {}) {
  const config = options.config || releaseConfig;
  const portalOrigin = getPortalOrigin(options);
  const origin = config.updateOrigin == null
    ? portalOrigin
    : normalizePortalOrigin(config.updateOrigin);
  const artifactOrigins = config.updateArtifactOrigins || [];
  const signingKeys = config.updateSigningKeys || {};
  const publisherThumbprint = config.updatePublisherThumbprint || null;
  const channel = config.updateChannel || "stable";
  if (!Array.isArray(artifactOrigins)) {
    throw new Error("Desktop update artifact origins must be trusted HTTPS origins.");
  }
  for (const value of artifactOrigins) {
    try {
      if (normalizePortalOrigin(value) !== value) {
        throw new Error();
      }
    } catch {
      throw new Error("Desktop update artifact origins must be trusted HTTPS origins.");
    }
  }
  if (!signingKeys || typeof signingKeys !== "object" || Array.isArray(signingKeys)) {
    throw new Error("Desktop update signing keys are invalid.");
  }
  for (const [keyId, key] of Object.entries(signingKeys)) {
    if (!/^[A-Za-z0-9._-]{1,64}$/.test(keyId) ||
        typeof key !== "string" ||
        !/^[A-Za-z0-9+/]+={0,2}$/.test(key) ||
        Buffer.from(key, "base64").toString("base64") !== key) {
      throw new Error("Desktop update signing key configuration is invalid.");
    }
  }
  if (publisherThumbprint !== null &&
      (typeof publisherThumbprint !== "string" || !/^[A-F0-9]{40}$/i.test(publisherThumbprint))) {
    throw new Error("Desktop update publisher thumbprint is invalid.");
  }
  if (!["stable", "beta", "internal"].includes(channel)) {
    throw new Error("Desktop update channel is invalid.");
  }
  return {
    origin,
    artifactOrigins: [...new Set([origin, ...artifactOrigins])],
    signingKeys: { ...signingKeys },
    publisherThumbprint,
    channel,
  };
}

function getPortalUrl(route, options) {
  if (!Object.hasOwn(PORTAL_ROUTES, route)) {
    throw new Error("Portal route is not allowed.");
  }
  const pathname = PORTAL_ROUTES[route];
  return new URL(pathname, getPortalOrigin(options)).toString();
}

function createDesktopAuthorizationUrl(
  { redirectUri, transaction, deviceJwk, appVersion },
  options,
) {
  const url = new URL(getPortalUrl("desktopAuthorize", options));
  url.searchParams.set("client_id", "aeroguard-desktop");
  url.searchParams.set("redirect_uri", redirectUri);
  url.searchParams.set("state", transaction.state);
  url.searchParams.set("code_challenge", transaction.challenge);
  url.searchParams.set("code_challenge_method", transaction.method);
  url.searchParams.set("device_public_jwk", JSON.stringify(deviceJwk));
  url.searchParams.set("app_version", appVersion);
  return url.toString();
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
  createDesktopAuthorizationUrl,
  getDesktopUpdateConfig,
  getPortalOrigin,
  getPortalUrl,
  installExternalNavigationHandlers,
  isAllowedExternalUrl,
  isAllowedPortalUrl,
  normalizePortalOrigin,
};
