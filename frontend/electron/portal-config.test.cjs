"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const {
  CONTACT_EXTERNAL_URLS,
  createDesktopAuthorizationUrl,
  getDesktopUpdateConfig,
  getPortalOrigin,
  getPortalUrl,
  installExternalNavigationHandlers,
  isAllowedExternalUrl,
  isAllowedPortalUrl,
} = require("./portal-config.cjs");

const config = {
  portalOrigin: "https://portal.example.test",
  allowedPortalOrigins: ["https://portal.example.test"],
};
const localWebsiteOptions = {
  env: { AEROGUARD_DEV_PORTAL_ORIGIN: "http://localhost:5173" },
  isPackaged: false,
  config,
};

test("release portal URLs use the configured origin and exact route", () => {
  assert.equal(
    getPortalUrl("register", { config }),
    "https://portal.example.test/register"
  );
  assert.equal(
    isAllowedPortalUrl("https://portal.example.test/register", { config }),
    true
  );
});

test("Desktop update trust is pinned to Central and explicit HTTPS artifact origins", () => {
  const updateConfig = getDesktopUpdateConfig({
    config: {
      ...config,
      updateArtifactOrigins: ["https://downloads.example.test"],
      updateSigningKeys: { "release-key-1": "AQIDBA==" },
      updatePublisherThumbprint: "A".repeat(40),
    },
  });
  assert.equal(updateConfig.origin, config.portalOrigin);
  assert.deepEqual(updateConfig.artifactOrigins, [
    config.portalOrigin,
    "https://downloads.example.test",
  ]);
  assert.equal(updateConfig.signingKeys["release-key-1"], "AQIDBA==");
  assert.equal(updateConfig.publisherThumbprint, "A".repeat(40));
  assert.throws(
    () => getDesktopUpdateConfig({
      config: {
        ...config,
        updateArtifactOrigins: ["http://downloads.example.test"],
      },
    }),
    /HTTPS origins/,
  );
  assert.throws(
    () => getDesktopUpdateConfig({
      config: {
        ...config,
        updateSigningKeys: { "release-key-1": "not-base64!" },
      },
    }),
    /signing key configuration/,
  );
});

test("Desktop update API can use a separate pinned Central HTTPS origin", () => {
  const updateConfig = getDesktopUpdateConfig({
    config: {
      ...config,
      updateOrigin: "https://central.example.test",
      updateArtifactOrigins: ["https://downloads.example.test"],
    },
  });
  assert.equal(updateConfig.origin, "https://central.example.test");
  assert.deepEqual(updateConfig.artifactOrigins, [
    "https://central.example.test",
    "https://downloads.example.test",
  ]);
  assert.throws(
    () => getDesktopUpdateConfig({
      config: { ...config, updateOrigin: "http://central.example.test" },
    }),
    /HTTPS/,
  );
});

test("portal URL validation rejects unlisted origins, routes, and URL data", () => {
  for (const url of [
    "https://other.example.test/register",
    "https://portal.example.test/register/extra",
    "https://portal.example.test/register?next=https://other.example.test",
    "http://portal.example.test/register",
  ]) {
    assert.equal(isAllowedPortalUrl(url, { config }), false, url);
  }
  assert.throws(() => getPortalUrl("https://other.example.test", { config }));
});

test("release configuration rejects origins outside its exact allowlist", () => {
  assert.throws(
    () =>
      getPortalOrigin({
        config: {
          portalOrigin: "https://unapproved.example.test",
          allowedPortalOrigins: ["https://portal.example.test"],
        },
      }),
    /allowlist/
  );
  assert.throws(
    () =>
      getPortalOrigin({
        config: {
          portalOrigin: "http://portal.example.test",
          allowedPortalOrigins: ["http://portal.example.test"],
        },
      }),
    /HTTPS/
  );
});

test("development portal override is explicit and ignored by packaged builds", () => {
  assert.equal(
    getPortalOrigin({
      env: { AEROGUARD_DEV_PORTAL_ORIGIN: "https://dev.example.test" },
      isPackaged: false,
      config,
    }),
    "https://dev.example.test"
  );
  assert.equal(
    getPortalOrigin({
      env: { AEROGUARD_DEV_PORTAL_ORIGIN: "https://dev.example.test" },
      isPackaged: true,
      config,
    }),
    "https://portal.example.test"
  );
  assert.equal(
    getPortalUrl("desktopAuthorize", {
      env: { AEROGUARD_DEV_PORTAL_ORIGIN: "http://localhost:5173" },
      isPackaged: true,
      config,
    }),
    "https://portal.example.test/desktop/authorize"
  );
  assert.throws(
    () =>
      getPortalOrigin({
        env: { AEROGUARD_DEV_PORTAL_ORIGIN: "http://dev.example.test:5173" },
        isPackaged: false,
        config,
      }),
    /local Website/
  );
});

test("development portal URLs use the local Website and exact Desktop authorization route", () => {
  assert.equal(getPortalOrigin(localWebsiteOptions), "http://localhost:5173");
  assert.equal(
    getPortalUrl("desktopAuthorize", localWebsiteOptions),
    "http://localhost:5173/desktop/authorize"
  );
  assert.equal(
    isAllowedPortalUrl(
      "http://localhost:5173/desktop/authorize",
      localWebsiteOptions
    ),
    true
  );

  const authorizationUrl = new URL(
    createDesktopAuthorizationUrl(
      {
        redirectUri: "http://127.0.0.1:49152/oauth/callback",
        transaction: {
          state: "state-012345678901234567890123456789012345",
          challenge: "a".repeat(43),
          method: "S256",
        },
        deviceJwk: { kty: "EC", crv: "P-256", x: "x", y: "y" },
        appVersion: "1.2.3",
      },
      localWebsiteOptions
    )
  );
  assert.equal(
    `${authorizationUrl.origin}${authorizationUrl.pathname}`,
    "http://localhost:5173/desktop/authorize"
  );
  assert.equal(authorizationUrl.searchParams.get("client_id"), "aeroguard-desktop");
  assert.equal(
    authorizationUrl.searchParams.get("redirect_uri"),
    "http://127.0.0.1:49152/oauth/callback"
  );
  assert.equal(authorizationUrl.searchParams.get("code_challenge_method"), "S256");
});

test("development HTTP portal override only permits loopback Website port 5173", () => {
  for (const origin of [
    "http://other.example.test:5173",
    "http://localhost:5174",
    "http://localhost",
    "http://user@localhost:5173",
    "http://localhost:5173/path",
  ]) {
    assert.throws(
      () =>
        getPortalOrigin({
          env: { AEROGUARD_DEV_PORTAL_ORIGIN: origin },
          isPackaged: false,
          config,
        }),
      /local Website/
    );
  }
});

test("only the exact existing Contact social URLs are approved", () => {
  for (const url of CONTACT_EXTERNAL_URLS) {
    assert.equal(isAllowedExternalUrl(url, { config }), true, url);
  }
  for (const url of [
    "https://github.com/other-user",
    "https://www.linkedin.com/company/other-company",
    "https://www.facebook.com/other-page",
    "https://evil.example.test/",
    "http://github.com/eslam-adel25",
    "javascript:alert(1)",
    "https://github.com/eslam-adel25?redirect=https://evil.example.test",
    "https://user@github.com/eslam-adel25",
    "not a URL",
  ]) {
    assert.equal(isAllowedExternalUrl(url, { config }), false, url);
  }
  assert.equal(
    isAllowedExternalUrl("https://portal.example.test/register", { config }),
    true
  );
  assert.equal(
    isAllowedExternalUrl("https://portal.example.test/unknown", { config }),
    false
  );
});

test("Electron navigation handlers externalize only approved links and retain internal popups", async () => {
  let windowOpenHandler;
  let willNavigateHandler;
  const externalUrls = [];
  const webContents = {
    setWindowOpenHandler(handler) {
      windowOpenHandler = handler;
    },
    on(eventName, handler) {
      assert.equal(eventName, "will-navigate");
      willNavigateHandler = handler;
    },
  };
  const shell = {
    openExternal(url) {
      externalUrls.push(url);
      return Promise.resolve();
    },
  };
  installExternalNavigationHandlers(webContents, {
    shell,
    portalOptions: { config },
    getInternalOrigin: () => "http://127.0.0.1:5173",
  });

  assert.deepEqual(
    windowOpenHandler({ url: "http://127.0.0.1:5173/uploads/capture.jpg" }),
    { action: "allow" }
  );
  assert.deepEqual(
    windowOpenHandler({ url: "blob:http://127.0.0.1:5173/capture" }),
    { action: "allow" }
  );
  assert.deepEqual(
    windowOpenHandler({ url: CONTACT_EXTERNAL_URLS[0] }),
    { action: "deny" }
  );
  assert.deepEqual(
    windowOpenHandler({ url: "https://evil.example.test/" }),
    { action: "deny" }
  );
  assert.deepEqual(
    windowOpenHandler({ url: "https://portal.example.test/register" }),
    { action: "deny" }
  );
  await Promise.resolve();
  assert.deepEqual(externalUrls, [
    CONTACT_EXTERNAL_URLS[0],
    "https://portal.example.test/register",
  ]);

  let prevented = false;
  willNavigateHandler(
    { preventDefault: () => { prevented = true; } },
    "http://127.0.0.1:5173/portal"
  );
  assert.equal(prevented, false);

  prevented = false;
  willNavigateHandler(
    { preventDefault: () => { prevented = true; } },
    CONTACT_EXTERNAL_URLS[1]
  );
  assert.equal(prevented, true);
  await Promise.resolve();
  assert.deepEqual(externalUrls, [
    CONTACT_EXTERNAL_URLS[0],
    "https://portal.example.test/register",
    CONTACT_EXTERNAL_URLS[1],
  ]);
});
