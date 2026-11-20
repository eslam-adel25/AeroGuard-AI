"use strict";
const {
  app,
  BrowserWindow,
  shell,
  dialog,
  ipcMain,
  safeStorage,
  session,
  powerMonitor,
  Notification,
} = require("electron");
const path = require("node:path");
const fs = require("node:fs");
const crypto = require("node:crypto");
const http = require("node:http");
const net = require("node:net");
const { spawn, execFileSync } = require("node:child_process");
const {
  getCentralOrigin: resolveCentralOrigin,
  getApiPort,
  getBackendEnvironment,
  getPersistentDataRoot,
} = require("./runtime-config.cjs");
const {
  createDesktopAuthorizationUrl,
  getDesktopUpdateConfig,
  getPortalOrigin,
  installExternalNavigationHandlers,
} = require("./portal-config.cjs");
const { getOrCreateDeviceIdentity } = require("./device-identity.cjs");
const { createSecureStore } = require("./secure-store.cjs");
const { createPostgresRuntime } = require("./postgres-runtime.cjs");
const { createDpopProof, createPkceTransaction } = require("./dpop.cjs");
const { waitForAuthorizationCallback } = require("./oauth-callback.cjs");
const { createRevocationClient } = require("./revocation-client.cjs");
const { createUpdateManager } = require("./update-manager.cjs");

function localAuthorization(token) {
  return ["Bea", "rer"].join("") + ` ${token}`;
}
const APP_NAME = "AeroGuard";
app.setName(APP_NAME);
const DATA_ROOT = getPersistentDataRoot(process.env, app.getPath("appData"), {
  isPackaged: app.isPackaged,
});
const UPLOAD_ROOT = path.join(DATA_ROOT, "uploads");
const LOG_ROOT = path.join(DATA_ROOT, "logs");
fs.mkdirSync(UPLOAD_ROOT, { recursive: true });
fs.mkdirSync(LOG_ROOT, { recursive: true });
app.setPath("userData", DATA_ROOT);
process.env.AEROGUARD_DATA_DIR = DATA_ROOT;
const updateHealthArgument = process.argv.find((argument) =>
  argument.startsWith("--aeroguard-update-health="),
);
const updateHealthMatch = updateHealthArgument &&
  /^--aeroguard-update-health=([a-f0-9]{64}):(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$/.exec(
    updateHealthArgument,
  );
function confirmUpdateHealth(match) {
  if (!match || app.getVersion() !== match[0].split(":").pop()) return;
  const markerPath = path.join(
    DATA_ROOT,
    "updates",
    "recovery",
    `health-${match[1]}.marker`,
  );
  try {
    fs.writeFileSync(markerPath, match[1], { flag: "wx" });
  } catch (error) {
    console.error("[AeroGuard] Could not confirm update health:", error);
  }
}
const hasSingleInstanceLock = app.requestSingleInstanceLock();
if (!hasSingleInstanceLock) app.quit();
app.on("second-instance", (_event, commandLine) => {
  const argument = commandLine.find((value) =>
    value.startsWith("--aeroguard-update-health="),
  );
  const match = argument &&
    /^--aeroguard-update-health=([a-f0-9]{64}):(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$/.exec(
      argument,
    );
  confirmUpdateHealth(match);
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  }
});
const API_PORT = getApiPort(process.env);
const DEV_SERVER_URL =
  process.env.AEROGUARD_DEV_SERVER_URL ||
  "http://127.0.0.1:5175";
const API_BASE_URL = `http://127.0.0.1:${API_PORT}`;
const PORTAL_URL_OPTIONS = {
  env: process.env,
  isPackaged: app.isPackaged,
};
getPortalOrigin(PORTAL_URL_OPTIONS);

// AEROGUARD_PACKAGED_RUNTIME_START
const PACKAGED_BACKEND_RELATIVE_PATH = path.join("AeroGuardBackend", "AeroGuardBackend.exe");
let productionUiServer = null;
let productionUiUrl = null;
// AEROGUARD_PACKAGED_RUNTIME_END
const BACKEND_ROOT = path.resolve(__dirname, "..", "..", "backend");
const BACKEND_PYTHON = path.join(
  BACKEND_ROOT,
  ".venv",
  "Scripts",
  "python.exe"
);
let mainWindow = null;
let backendChild = null;
let backendSpawnError = null;
let postgresConnectionString = null;
let localPostgresRuntime = null;
let quitAfterRuntimeShutdown = false;
let runtimeShutdownPromise = null;
let desktopCredentials = null;
let desktopLocalAccessToken = null;
let desktopConnectPromise = null;
let desktopSecureStore = null;
let desktopIdentity = null;
let desktopCredentialLoadError = null;
let desktopRefreshTimer = null;
let desktopSessionGeneration = 0;
let desktopLicenseSyncError = null;
let desktopRevocationClient = null;
let desktopLicenseSyncTimer = null;
let desktopLicenseSyncInFlight = null;
let desktopUpdateTimer = null;
let desktopUpdateCheckInFlight = null;
let desktopAppQuitting = false;
function getUpdateTrustConfiguration() {
  try {
    const config = getDesktopUpdateConfig(PORTAL_URL_OPTIONS);
    if (!config.origin.startsWith("https://")) {
      console.warn("[AeroGuard] Automatic updates require a configured HTTPS Central origin.");
      return {
        updateOrigin: getPortalOrigin({ env: {}, isPackaged: true }),
        trustedArtifactOrigins: [],
        trustedKeys: Object.freeze({}),
        trustedPublisherThumbprint: null,
        channel: "stable",
      };
    }
    const trustedKeys = Object.fromEntries(
      Object.entries(config.signingKeys).map(([keyId, key]) => [
        keyId,
        crypto.createPublicKey({
          key: Buffer.from(key, "base64"),
          format: "der",
          type: "spki",
        }),
      ]),
    );
    return {
      updateOrigin: config.origin,
      trustedArtifactOrigins: config.artifactOrigins,
      trustedKeys,
      trustedPublisherThumbprint: config.publisherThumbprint,
      channel: config.channel,
    };
  } catch (error) {
    console.error("[AeroGuard] Desktop updates are disabled by invalid trust configuration:", error);
    return {
      updateOrigin: getPortalOrigin({ env: {}, isPackaged: true }),
      trustedArtifactOrigins: [],
      trustedKeys: Object.freeze({}),
      trustedPublisherThumbprint: null,
      channel: "stable",
    };
  }
}
const updateManager = createUpdateManager({
  app,
  currentVersion: app.getVersion(),
  ...getUpdateTrustConfiguration(),
  onProgress: (progress) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("aeroguard:update-progress", progress);
    }
  },
});
const LICENSE_SYNC_RETRY_MS = 5 * 60 * 1000;
const LICENSE_SYNC_JITTER_MS = 30 * 1000;
function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

const DEFAULT_UPDATE_CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;
let notifiedUpdateVersion = null;

function publishUpdateStatus(status) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("aeroguard:update-status", status);
  }
}

function notifyUpdateAvailable(status) {
  if (!Notification.isSupported() || notifiedUpdateVersion === status.availableVersion) {
    return;
  }
  notifiedUpdateVersion = status.availableVersion;
  const notification = new Notification({
    title: `AeroGuard AI ${status.availableVersion} is available`,
    body: [
      status.mandatory
        ? "Required update. Installation requires confirmation."
        : "Optional update. You can defer installation.",
      status.releaseNotes || "",
    ].filter(Boolean).join("\n"),
  });
  notification.on("click", () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.show();
      mainWindow.focus();
    }
  });
  notification.show();
}

async function requestUpdateInstallation() {
  const status = updateManager.getStatus();
  if (status.state !== "STAGED" || status.installationBlocked) {
    throw new Error("No publisher-verified staged update is ready to install.");
  }
  const mandatory = status.mandatory;
  const choice = await dialog.showMessageBox(mainWindow, {
    type: "warning",
    title: `Install AeroGuard AI ${status.availableVersion}`,
    message: mandatory
      ? "A required AeroGuard update is ready."
      : "A verified AeroGuard update is ready.",
    detail:
      "AeroGuard will close and restart. Active camera processing will stop during installation. Customer data remains in its separate local data directory.",
    buttons: mandatory
      ? ["Install and restart", "Quit AeroGuard AI"]
      : ["Install and restart", "Later"],
    defaultId: 1,
    cancelId: 1,
    noLink: true,
  });
  if (choice.response === 0) return updateManager.install();
  if (mandatory) app.quit();
  return status;
}

async function checkDesktopUpdate() {
  if (desktopUpdateCheckInFlight) return desktopUpdateCheckInFlight;
  desktopUpdateCheckInFlight = (async () => {
    try {
      const status = await updateManager.check();
      publishUpdateStatus(status);
      if (status.state !== "UPDATE_AVAILABLE") return status;
      notifyUpdateAvailable(status);
      const currentStatus = updateManager.getStatus();
      if (
        status.autoDownload &&
        !(currentStatus.state === "STAGED" &&
          currentStatus.availableVersion === status.availableVersion)
      ) {
        const staged = await updateManager.stage();
        publishUpdateStatus(staged);
        if (staged.mandatory) {
          await requestUpdateInstallation();
        }
        return staged;
      }
      return status;
    } catch (error) {
      console.error("[AeroGuard] Automatic Desktop update check failed:", error);
      const status = updateManager.getStatus();
      publishUpdateStatus(status);
      return status;
    } finally {
      desktopUpdateCheckInFlight = null;
      const interval = updateManager.getStatus().checkIntervalSeconds;
      const delayMs = Number.isInteger(interval) && interval >= 900
        ? interval * 1000
        : DEFAULT_UPDATE_CHECK_INTERVAL_MS;
      if (!desktopAppQuitting) {
        if (desktopUpdateTimer) clearTimeout(desktopUpdateTimer);
        desktopUpdateTimer = setTimeout(() => {
          desktopUpdateTimer = null;
          void checkDesktopUpdate();
        }, delayMs);
      }
    }
  })();
  return desktopUpdateCheckInFlight;
}

function startDesktopUpdateScheduler() {
  void checkDesktopUpdate();
}

function getCentralOrigin() {
  return resolveCentralOrigin(process.env, {
    isPackaged: app.isPackaged,
    productionOrigin: getPortalOrigin({ env: process.env, isPackaged: true }),
  });
}

function requestJson(value, { method = "GET", headers = {}, body, timeout = 12000 } = {}) {
  const url = new URL(value);
  const transport = url.protocol === "https:" ? require("node:https") : http;
  if (!["https:", "http:"].includes(url.protocol)) {
    throw new Error("Unsupported request protocol.");
  }
  const payload = body === undefined ? null : Buffer.from(JSON.stringify(body));
  const requestHeaders = { accept: "application/json", ...headers };
  if (payload) {
    requestHeaders["content-type"] = "application/json";
    requestHeaders["content-length"] = payload.length;
  }
  return new Promise((resolve, reject) => {
    const request = transport.request(
      url,
      { method, headers: requestHeaders, timeout },
      (response) => {
        const chunks = [];
        let length = 0;
        response.on("data", (chunk) => {
          length += chunk.length;
          if (length > 1024 * 1024) {
            request.destroy(new Error("Response exceeded the size limit."));
            return;
          }
          chunks.push(chunk);
        });
        response.on("end", () => {
          let data = {};
          try {
            data = chunks.length
              ? JSON.parse(Buffer.concat(chunks).toString("utf8"))
              : {};
          } catch (error) {
            reject(new Error("Service returned an invalid response.", { cause: error }));
            return;
          }
          if ((response.statusCode || 500) < 200 || (response.statusCode || 500) >= 300) {
            const detail = data.detail;
            const message =
              typeof detail === "string"
                ? detail
                : detail && typeof detail.message === "string"
                  ? detail.message
                  : `Service request failed with HTTP ${response.statusCode}.`;
            const error = new Error(message);
            if (detail && typeof detail.code === "string") {
              error.code = detail.code;
            }
            if (detail && typeof detail.status === "string") {
              error.status = detail.status;
            }
            if (detail && typeof detail.result === "string") {
              error.result = detail.result;
            }
            if (detail && typeof detail.nack_code === "string") {
              error.nack_code = detail.nack_code;
            }
            reject(error);
            return;
          }
          resolve(data);
        });
      },
    );
    request.on("timeout", () => request.destroy(new Error("Service request timed out.")));
    request.on("error", reject);
    if (payload) request.write(payload);
    request.end();
  });
}

function createDesktopDpopProof({ method, url, accessToken }) {
  if (!desktopIdentity) {
    throw new Error("The Desktop device identity is unavailable.");
  }
  return createDpopProof({
    privateKey: desktopIdentity.privateKey,
    publicJwk: desktopIdentity.publicJwk,
    method,
    url,
    accessToken,
  });
}

function centralUrl(pathname) {
  return `${getCentralOrigin()}/api/v1${pathname}`;
}

async function requestCentral(pathname, { method = "POST", body, accessToken } = {}) {
  const url = centralUrl(pathname);
  return requestJson(url, {
    method,
    body,
    headers: {
      DPoP: createDesktopDpopProof({ method, url, accessToken }),
      ...(accessToken ? { Authorization: `DPoP ${accessToken}` } : {}),
    },
  });
}

function revocationSocketUrl() {
  const origin = new URL(getCentralOrigin());
  origin.protocol = "wss:";
  origin.pathname = "/api/v1/desktop/revocations/connect";
  origin.search = "";
  origin.hash = "";
  return origin.toString();
}

function startDesktopRevocationClient() {
  if (desktopRevocationClient || !desktopCredentials?.access_token || !desktopLocalAccessToken) {
    return;
  }
  desktopRevocationClient = createRevocationClient({
    getTicket: async () => ({
      ticket: (
        await requestCentral("/oauth/revocation-ticket", {
          body: {},
          accessToken: desktopCredentials.access_token,
        })
      ).ticket,
      url: revocationSocketUrl(),
    }),
    getLocalAccessToken: () => desktopLocalAccessToken,
    handoff: async (signedEvent, accessToken) => {
      try {
        return await requestJson(localUrl("/license/revocation"), {
          method: "POST",
          headers: { Authorization: localAuthorization(accessToken) },
          body: { signed_event: signedEvent },
        });
      } catch (error) {
        if (error.result === "REJECTED") {
          return { result: "REJECTED", code: error.nack_code };
        }
        throw error;
      }
    },
    acknowledge: ({ event_id, result, socket }) => {
      if (socket.readyState === 1) {
        socket.send(
          JSON.stringify({
            protocol_version: 1,
            type: "EVENT_ACK",
            event_id,
            result,
          }),
        );
      }
    },
    nack: ({ event_id, code, retryable, socket }) => {
      if (
        socket.readyState === 1 &&
        [
          "RETRYABLE_ERROR",
          "INVALID_SIGNATURE",
          "DEVICE_MISMATCH",
          "CUSTOMER_MISMATCH",
          "VERSION_ROLLBACK",
          "INVALID_EVENT",
        ].includes(code)
      ) {
        socket.send(
          JSON.stringify({
            protocol_version: 1,
            type: "EVENT_NACK",
            event_id,
            code,
            retryable,
          }),
        );
      }
    },
    onError: (error) => {
      console.error("[AeroGuard] License revocation channel error:", error.message);
    },
  });
  desktopRevocationClient.start();
}

function stopDesktopRevocationClient() {
  desktopRevocationClient?.stop();
  desktopRevocationClient = null;
}

function localUrl(pathname) {
  return `${API_BASE_URL}/api/v1${pathname}`;
}

async function createLocalSession(credentials) {
  const ticketResponse = await requestCentral("/oauth/local-ticket", {
    body: { device_id: credentials.device.device_id },
    accessToken: credentials.access_token,
  });
  const exchangeUrl = centralUrl("/oauth/local-exchange");
  const proof = createDesktopDpopProof({
    method: "POST",
    url: exchangeUrl,
  });
  const exchange = await requestJson(localUrl("/auth/desktop/exchange"), {
    method: "POST",
    body: { ticket: ticketResponse.ticket, proof },
  });
  if (typeof exchange.access_token !== "string" || !exchange.access_token) {
    throw new Error("Local runtime did not return a valid session.");
  }
  const me = await requestJson(localUrl("/auth/me"), {
    headers: { Authorization: localAuthorization(exchange.access_token) },
  });
  const user = {
    ...me,
    username: me.username || String(me.user_id),
    is_owner: false,
  };
  return { local_access_token: exchange.access_token, user };
}

async function synchronizeDesktopLicense(credentials = desktopCredentials) {
  if (!credentials?.access_token || !desktopLocalAccessToken) {
    throw new Error("Desktop account is not connected.");
  }
  let centralResponse;
  try {
    centralResponse = await requestCentral("/desktop/license", {
      body: {},
      accessToken: credentials.access_token,
    });
    if (
      typeof centralResponse.artifact !== "string" ||
      !centralResponse.artifact
    ) {
      throw new Error("Central returned an invalid license artifact.");
    }
  } catch (error) {
    if (isTransientCentralError(error) && desktopLocalAccessToken) {
      try {
        await requestJson(localUrl("/license/policy/central-unavailable"), {
          method: "POST",
          headers: { Authorization: localAuthorization(desktopLocalAccessToken) },
          body: {},
        });
      } catch (policyError) {
        console.error("[AeroGuard] Could not persist Central availability state:", policyError.message);
      }
    }
    desktopLicenseSyncError =
      typeof error.status === "string"
        ? error.status
        : typeof error.code === "string"
          ? error.code
          : "LICENSE_SYNC_FAILED";
    throw error;
  }
  try {
    const localStatus = await requestJson(localUrl("/license/synchronize"), {
      method: "POST",
      headers: {
        Authorization: localAuthorization(desktopLocalAccessToken),
      },
      body: { artifact: centralResponse.artifact },
    });
    desktopLicenseSyncError = null;
    const nextDue = localStatus.next_check_due_at
      ? Date.parse(localStatus.next_check_due_at)
      : Number.NaN;
    scheduleDesktopLicenseSync(
      Number.isFinite(nextDue) ? Math.max(0, nextDue - Date.now()) : LICENSE_SYNC_RETRY_MS,
    );
    return localStatus;
  } catch (error) {
    desktopLicenseSyncError =
      typeof error.status === "string"
        ? error.status
        : typeof error.code === "string"
          ? error.code
          : "LICENSE_SYNC_FAILED";
    scheduleDesktopLicenseSync(LICENSE_SYNC_RETRY_MS);
    throw error;
  }
}

function isTransientCentralError(error) {
  return ["ECONNREFUSED", "ETIMEDOUT", "ENOTFOUND", "EAI_AGAIN", "ECONNRESET"].includes(
    error?.code,
  ) || error?.status === "CENTRAL_UNAVAILABLE";
}

function scheduleDesktopLicenseSync(delay = 0) {
  if (desktopLicenseSyncTimer) clearTimeout(desktopLicenseSyncTimer);
  desktopLicenseSyncTimer = null;
  if (!desktopCredentials?.access_token || !desktopLocalAccessToken) return;
  const jitter = delay > LICENSE_SYNC_RETRY_MS
    ? Math.floor(Math.random() * LICENSE_SYNC_JITTER_MS)
    : 0;
  desktopLicenseSyncTimer = setTimeout(() => {
    desktopLicenseSyncTimer = null;
    if (!desktopLicenseSyncInFlight) {
      desktopLicenseSyncInFlight = runScheduledDesktopLicenseSync()
        .finally(() => {
          desktopLicenseSyncInFlight = null;
        });
    }
  }, Math.max(0, delay) + jitter);
  desktopLicenseSyncTimer.unref?.();
}

function stopDesktopLicenseScheduler() {
  if (desktopLicenseSyncTimer) clearTimeout(desktopLicenseSyncTimer);
  desktopLicenseSyncTimer = null;
}

async function runScheduledDesktopLicenseSync() {
  try {
    const status = await getDesktopLicenseStatus();
    const dueAt = status.next_check_due_at
      ? Date.parse(status.next_check_due_at)
      : Number.NaN;
    if (Number.isFinite(dueAt) && dueAt > Date.now()) {
      scheduleDesktopLicenseSync(dueAt - Date.now());
      return;
    }
    const result = await synchronizeDesktopLicense();
    const nextDue = result.next_check_due_at ? Date.parse(result.next_check_due_at) : NaN;
    scheduleDesktopLicenseSync(Number.isFinite(nextDue) ? Math.max(0, nextDue - Date.now()) : LICENSE_SYNC_RETRY_MS);
  } catch (error) {
    console.error("[AeroGuard] Scheduled license synchronization failed:", error.message);
    scheduleDesktopLicenseSync(isTransientCentralError(error) ? LICENSE_SYNC_RETRY_MS : LICENSE_SYNC_RETRY_MS * 2);
  }
}

async function getDesktopLicenseStatus() {
  if (!desktopLocalAccessToken) {
    return { status: "NOT_ACTIVATED", sync_error: desktopLicenseSyncError };
  }
  const status = await requestJson(localUrl("/license/status"), {
    headers: {
      Authorization: localAuthorization(desktopLocalAccessToken),
    },
  });
  return { ...status, sync_error: desktopLicenseSyncError };
}

async function refreshDesktopCredentials(credentials) {
  const response = await requestCentral("/oauth/refresh", {
    body: {
      grant_type: "refresh_token",
      client_id: "aeroguard-desktop",
      refresh_token: credentials.refresh_token,
    },
  });
  if (
    typeof response.access_token !== "string" ||
    typeof response.refresh_token !== "string"
  ) {
    throw new Error("Central returned invalid Desktop credentials.");
  }
  return { ...credentials, ...response };
}

function scheduleDesktopRefresh() {
  if (desktopRefreshTimer) clearTimeout(desktopRefreshTimer);
  desktopRefreshTimer = null;
  if (!desktopLocalAccessToken) return;
  desktopRefreshTimer = setTimeout(() => {
    desktopRefreshTimer = null;
    void refreshDesktopSession();
  }, 8 * 60 * 1000);
  desktopRefreshTimer.unref?.();
}

async function refreshDesktopSession() {
  if (!desktopCredentials || !desktopIdentity) return;
  const generation = desktopSessionGeneration;
  try {
    const renewedCredentials = await refreshDesktopCredentials(desktopCredentials);
    if (generation !== desktopSessionGeneration) return;
    desktopCredentials = renewedCredentials;
    desktopSecureStore.write(renewedCredentials);
    const localSession = await createLocalSession(renewedCredentials);
    if (generation !== desktopSessionGeneration) return;
    desktopCredentials = { ...renewedCredentials, ...localSession };
    desktopSecureStore.write(desktopCredentials);
    desktopLocalAccessToken = localSession.local_access_token;
    startDesktopRevocationClient();
    try {
      await synchronizeDesktopLicense(desktopCredentials);
    } catch (error) {
      console.error(
        "[AeroGuard] License synchronization failed:",
        desktopLicenseSyncError || "LICENSE_SYNC_FAILED"
      );
    }
  } catch (error) {
    if (generation !== desktopSessionGeneration) return;
    desktopLocalAccessToken = null;
    stopDesktopRevocationClient();
    stopDesktopLicenseScheduler();
    console.error("[AeroGuard] Could not renew the Central Desktop session:", error);
  }
  if (generation === desktopSessionGeneration) scheduleDesktopRefresh();
}

async function restoreDesktopSession() {
  desktopSecureStore = createSecureStore({
    safeStorage,
    userDataPath: app.getPath("userData"),
  });
  try {
    desktopCredentials = desktopSecureStore.read();
  } catch (error) {
    desktopCredentialLoadError = error;
    console.error("[AeroGuard] Could not restore protected Desktop credentials:", error);
    return;
  }
  if (!desktopCredentials) return;
  try {
    desktopIdentity = getOrCreateDeviceIdentity({
      safeStorage,
      userDataPath: app.getPath("userData"),
    });
    const renewedCredentials = await refreshDesktopCredentials(desktopCredentials);
    desktopSecureStore.write(renewedCredentials);
    desktopCredentials = renewedCredentials;
    const localSession = await createLocalSession(renewedCredentials);
    desktopCredentials = { ...renewedCredentials, ...localSession };
    desktopSecureStore.write(desktopCredentials);
    desktopLocalAccessToken = localSession.local_access_token;
    startDesktopRevocationClient();
    try {
      await synchronizeDesktopLicense(desktopCredentials);
    } catch {
      console.error(
        "[AeroGuard] License synchronization failed:",
        desktopLicenseSyncError || "LICENSE_SYNC_FAILED"
      );
    }
    scheduleDesktopRefresh();
  } catch (error) {
    desktopLocalAccessToken = null;
    stopDesktopRevocationClient();
    stopDesktopLicenseScheduler();
    console.error("[AeroGuard] Could not restore the Central Desktop session:", error);
  }
}

function createAuthorizationUrl({ redirectUri, transaction, deviceJwk }) {
  return createDesktopAuthorizationUrl(
    {
      redirectUri,
      transaction,
      deviceJwk,
      appVersion: app.getVersion(),
    },
    PORTAL_URL_OPTIONS,
  );
}

async function connectDesktopAccount() {
  const generation = ++desktopSessionGeneration;
  if (desktopCredentialLoadError) {
    throw new Error(
      "Protected Desktop credentials could not be restored. Resolve the local credential-store issue before reconnecting.",
      { cause: desktopCredentialLoadError },
    );
  }
  desktopSecureStore ||= createSecureStore({
    safeStorage,
    userDataPath: app.getPath("userData"),
  });
  desktopIdentity = getOrCreateDeviceIdentity({
    safeStorage,
    userDataPath: app.getPath("userData"),
  });
  const transaction = createPkceTransaction();
  const authorization = await waitForAuthorizationCallback({
    expectedState: transaction.state,
    expectedIssuer: getCentralOrigin(),
    openExternal: (redirectUri) =>
      shell.openExternal(
        createAuthorizationUrl({
          redirectUri,
          transaction,
          deviceJwk: desktopIdentity.publicJwk,
        }),
      ),
  });
  if (generation !== desktopSessionGeneration) {
    throw new Error("Desktop authorization was cancelled.");
  }
  const tokenResponse = await requestCentral("/oauth/token", {
    body: {
      grant_type: "authorization_code",
      client_id: "aeroguard-desktop",
      code: authorization.code,
      redirect_uri: authorization.redirectUri,
      code_verifier: transaction.verifier,
      state: transaction.state,
    },
  });
  if (
    typeof tokenResponse.access_token !== "string" ||
    typeof tokenResponse.refresh_token !== "string" ||
    !tokenResponse.device?.device_id
  ) {
    throw new Error("Central returned invalid Desktop credentials.");
  }
  if (generation !== desktopSessionGeneration) {
    throw new Error("Desktop authorization was cancelled.");
  }
  desktopCredentials = tokenResponse;
  desktopSecureStore.write(desktopCredentials);
  const localSession = await createLocalSession(desktopCredentials);
  if (generation !== desktopSessionGeneration) {
    throw new Error("Desktop authorization was cancelled.");
  }
  desktopCredentials = { ...desktopCredentials, ...localSession };
  desktopSecureStore.write(desktopCredentials);
  desktopLocalAccessToken = localSession.local_access_token;
  startDesktopRevocationClient();
  try {
    await synchronizeDesktopLicense(desktopCredentials);
  } catch {
    console.error(
      "[AeroGuard] License synchronization failed:",
      desktopLicenseSyncError || "LICENSE_SYNC_FAILED"
    );
  }
  scheduleDesktopRefresh();
  return { user: localSession.user };
}
function inspectApi() {
  return new Promise((resolve) => {
    const request = http.get(
      new URL("/health/ready", API_BASE_URL),
      { timeout: 1500 },
      (response) => {
        let body = "";
        response.setEncoding("utf8");
        response.on("data", (chunk) => {
          body += chunk;
        });
        response.on("end", () => {
          if (response.statusCode !== 200) {
            resolve({ kind: "occupied" });
            return;
          }
          try {
            const health = JSON.parse(body);
            resolve(
              health.status === "ok" &&
              health.runtime_profile === "local" &&
              health.database_name === "aeroguard_local" &&
              health.api_routes_ready === true
                ? { kind: "ready" }
                : { kind: "occupied" }
            );
          } catch {
            resolve({ kind: "occupied" });
          }
        });
      }
    );
    request.on("error", (error) => {
      resolve(
        error.code === "ECONNREFUSED"
          ? { kind: "offline" }
          : { kind: "error", error }
      );
    });
    request.setTimeout(1500, () => {
      const error = new Error("Backend health check timed out");
      error.code = "ETIMEDOUT";
      request.destroy(error);
    });
  });
}
async function ensureBackendReady({ initializeLocalSchema = false } = {}) {
  const current = await inspectApi();
  if (current.kind === "ready") {
    if (initializeLocalSchema) {
      throw new Error(
        "A Local FastAPI service already occupies the Desktop API port during first-time database setup."
      );
    }
    console.log("[AeroGuard] Reusing existing FastAPI process.");
    return;
  }
  if (current.kind === "occupied") {
    throw new Error(
      `Port ${API_PORT} is occupied by a service that is not a ready Local AeroGuard API.`
    );
  }
  if (current.kind === "error") {
    throw current.error;
  }

  const usePackagedBackend =
    app.isPackaged || process.env.AEROGUARD_USE_PACKAGED_BACKEND === "1";
  let backendCommand;
  let backendArgs;
  let backendCwd;
  let logName;

  if (usePackagedBackend) {
    backendCommand = process.env.AEROGUARD_BACKEND_EXE?.trim()
      ? path.resolve(process.env.AEROGUARD_BACKEND_EXE.trim())
      : path.join(process.resourcesPath, PACKAGED_BACKEND_RELATIVE_PATH);
    if (!fs.existsSync(backendCommand)) {
      throw new Error(
        `Packaged AeroGuard backend not found: ${backendCommand}`
      );
    }
    backendArgs = initializeLocalSchema ? ["--initialize-local-schema"] : [];
    backendCwd = path.dirname(backendCommand);
    logName = "backend-runtime.log";
  } else {
    if (!fs.existsSync(BACKEND_PYTHON)) {
      throw new Error(`Backend Python runtime not found: ${BACKEND_PYTHON}`);
    }
    backendCommand = BACKEND_PYTHON;
    backendArgs = [
      "-m",
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(API_PORT),
      "--log-level",
      "info",
    ];
    backendCwd = BACKEND_ROOT;
    logName = "backend-dev.log";
  }

  const logPath = path.join(LOG_ROOT, logName);
  let backendLogFd = fs.openSync(logPath, "a");
  const closeBackendLogFd = () => {
    if (backendLogFd === null) {
      return;
    }
    const fd = backendLogFd;
    backendLogFd = null;
    try {
      fs.closeSync(fd);
    } catch (error) {
      console.error("[AeroGuard] Could not close backend log:", error);
    }
  };

  backendSpawnError = null;
  console.log(
    usePackagedBackend
      ? "[AeroGuard] Starting packaged local backend..."
      : "[AeroGuard] Starting local FastAPI from Python..."
  );
  try {
    const backendEnvironment = getBackendEnvironment(
      {
        ...process.env,
        AEROGUARD_LOCAL_DATABASE_URL: postgresConnectionString,
      },
      BACKEND_ROOT,
      DATA_ROOT,
      API_PORT,
    );
    backendEnvironment.AEROGUARD_CENTRAL_ORIGIN = getCentralOrigin();
    if (!app.isPackaged && process.env.AEROGUARD_DEV_CENTRAL_ORIGIN) {
      backendEnvironment.AEROGUARD_DEV_CENTRAL_ORIGIN = getCentralOrigin();
    } else {
      delete backendEnvironment.AEROGUARD_DEV_CENTRAL_ORIGIN;
    }
    if (initializeLocalSchema && !usePackagedBackend) {
      const repositoryRoot = path.resolve(__dirname, "..", "..");
      execFileSync(
        backendCommand,
        [
          "-m",
          "alembic",
          "-c",
          path.join(repositoryRoot, "alembic-local.ini"),
          "upgrade",
          "head",
        ],
        {
          cwd: repositoryRoot,
          env: backendEnvironment,
          windowsHide: true,
          stdio: "ignore",
          timeout: 120000,
        },
      );
    }
    backendChild = spawn(backendCommand, backendArgs, {
      cwd: backendCwd,
      env: backendEnvironment,
      windowsHide: true,
      stdio: ["ignore", backendLogFd, backendLogFd],
    });
  } catch (error) {
    closeBackendLogFd();
    throw error;
  }
  backendChild.on("error", (error) => {
    backendSpawnError = error;
  });
  backendChild.on("close", closeBackendLogFd);

  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    if (backendSpawnError) {
      throw backendSpawnError;
    }
    if (backendChild.exitCode !== null) {
      throw new Error(
        `FastAPI exited with code ${backendChild.exitCode}. Log: ${logPath}`
      );
    }
    const status = await inspectApi();
    if (status.kind === "ready") {
      console.log("[AeroGuard] FastAPI is ready.");
      return;
    }
    if (status.kind === "occupied" || status.kind === "error") {
      throw new Error(
        "FastAPI startup verification failed. Check backend log: " + logPath
      );
    }
    await delay(500);
  }
  throw new Error(`FastAPI startup timed out. Check: ${logPath}`);
}
function stopOwnedBackend() {
  if (
    !backendChild ||
    !backendChild.pid ||
    backendChild.exitCode !== null
  ) {
    return;
  }
  const pid = backendChild.pid;
  console.log(
    `[AeroGuard] Stopping Electron-owned backend process tree: ${pid}`
  );
  try {
    if (process.platform === "win32") {
      execFileSync(
        "taskkill.exe",
        ["/PID", String(pid), "/T", "/F"],
        {
          windowsHide: true,
          stdio: "ignore",
          timeout: 10000,
        }
      );
    } else {
      backendChild.kill("SIGTERM");
    }
  } catch (error) {
    console.error(
      "[AeroGuard] Could not stop owned backend:",
      error.message
    );
  }
  backendChild = null;
}
// AEROGUARD_PACKAGED_UI_SERVER_START
function isPathPrefix(pathname, prefix) {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

function isAllowedGo2rtcMediaRequest(pathname, method, query) {
  if (!["GET", "HEAD"].includes(method)) return false;
  if (pathname !== "/go2rtc/api/stream.m3u8" &&
      pathname !== "/go2rtc/api/ws") {
    return false;
  }
  const source = query.get("src");
  return Boolean(source && /^[0-9a-f-]{36}$/i.test(source));
}

function authorizeGo2rtcMediaRequest(cameraId) {
  if (!desktopLocalAccessToken) {
    return Promise.reject(new Error("Local Desktop session is unavailable."));
  }
  return requestJson(
    localUrl(`/cameras/${encodeURIComponent(cameraId)}/media-access`),
    {
      headers: {
        Authorization: localAuthorization(desktopLocalAccessToken),
      },
    },
  );
}

function proxyHttpRequest(request, response, targetPort, stripGo2rtcPrefix = false) {
  const parsedUrl = new URL(request.url || "/", "http://127.0.0.1");
  const targetPath = stripGo2rtcPrefix
    ? `${parsedUrl.pathname.replace(/^\/go2rtc/, "") || "/"}${parsedUrl.search}`
    : `${parsedUrl.pathname}${parsedUrl.search}`;
  const headers = { ...request.headers, host: `127.0.0.1:${targetPort}` };
  if (targetPort === API_PORT) {
    applyLocalAuthorization(headers);
  }
  const proxyRequest = http.request(
    {
      hostname: "127.0.0.1",
      port: targetPort,
      method: request.method,
      path: targetPath,
      headers,
    },
    (proxyResponse) => {
      response.writeHead(proxyResponse.statusCode || 502, proxyResponse.headers);
      proxyResponse.pipe(response);
    }
  );
  proxyRequest.on("error", (error) => {
    console.error("[AeroGuard] Local service proxy failed:", error.message);
    if (!response.headersSent) {
      response.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
    }
    response.end("AeroGuard local service is unavailable.");
  });
  request.pipe(proxyRequest);
}

function applyLocalAuthorization(headers) {
  if (Array.isArray(headers)) {
    for (let index = headers.length - 2; index >= 0; index -= 2) {
      if (headers[index].toLowerCase() === "authorization") {
        headers.splice(index, 2);
      }
    }
    if (desktopLocalAccessToken) {
      headers.push("Authorization", `Bearer ${desktopLocalAccessToken}`);
    }
    return;
  }
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === "authorization") delete headers[key];
  }
  if (desktopLocalAccessToken) {
    headers.authorization = `Bearer ${desktopLocalAccessToken}`;
  }
}

function proxyWebSocket(request, socket, head, targetPort, stripGo2rtcPrefix = false) {
  const parsedUrl = new URL(request.url || "/", "http://127.0.0.1");
  const targetPath = stripGo2rtcPrefix
    ? `${parsedUrl.pathname.replace(/^\/go2rtc/, "") || "/"}${parsedUrl.search}`
    : `${parsedUrl.pathname}${parsedUrl.search}`;
  const upstream = net.connect(targetPort, "127.0.0.1");
  upstream.setTimeout(0);
  socket.setTimeout(0);

  upstream.once("connect", () => {
    const headers = request.rawHeaders.slice();
    let hostHeaderFound = false;
    for (let index = 0; index < headers.length; index += 2) {
      if (headers[index].toLowerCase() === "host") {
        headers[index + 1] = `127.0.0.1:${targetPort}`;
        hostHeaderFound = true;
      }
    }
    if (!hostHeaderFound) {
      headers.push("Host", `127.0.0.1:${targetPort}`);
    }
    if (targetPort === API_PORT) {
      applyLocalAuthorization(headers);
    }
    let rawRequest = `${request.method} ${targetPath} HTTP/${request.httpVersion}\r\n`;
    for (let index = 0; index < headers.length; index += 2) {
      rawRequest += `${headers[index]}: ${headers[index + 1]}\r\n`;
    }
    rawRequest += "\r\n";
    upstream.write(rawRequest);
    if (head && head.length) {
      upstream.write(head);
    }
    socket.pipe(upstream);
    upstream.pipe(socket);
  });

  upstream.on("error", (error) => {
    console.error("[AeroGuard] WebSocket proxy failed:", error.message);
    socket.destroy();
  });
  socket.on("error", () => upstream.destroy());
  socket.on("close", () => upstream.destroy());
}

async function startProductionUiServer() {
  const distRoot = path.resolve(app.getAppPath(), "dist");
  const indexPath = path.join(distRoot, "index.html");
  if (!fs.existsSync(indexPath)) {
    throw new Error(`Built frontend was not found: ${indexPath}. Run npm run build first.`);
  }

  const mimeTypes = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".map": "application/json; charset=utf-8",
  };

  productionUiServer = http.createServer((request, response) => {
    let pathname;
    try {
      pathname = new URL(request.url || "/", "http://127.0.0.1").pathname;
    } catch {
      response.writeHead(400).end("Invalid request URL.");
      return;
    }

    if (isPathPrefix(pathname, "/api") || isPathPrefix(pathname, "/uploads")) {
      proxyHttpRequest(request, response, API_PORT);
      return;
    }
    const parsedRequestUrl = new URL(request.url || "/", "http://127.0.0.1");
    if (
      isPathPrefix(pathname, "/go2rtc") &&
      isAllowedGo2rtcMediaRequest(
        pathname,
        request.method,
        parsedRequestUrl.searchParams,
      )
    ) {
      authorizeGo2rtcMediaRequest(parsedRequestUrl.searchParams.get("src"))
        .then(() => proxyHttpRequest(request, response, 1984, true))
        .catch(() => response.writeHead(403).end("Camera media access denied."));
      return;
    }
    if (isPathPrefix(pathname, "/go2rtc")) {
      response.writeHead(404).end();
      return;
    }
    if (isPathPrefix(pathname, "/ws")) {
      proxyHttpRequest(request, response, API_PORT);
      return;
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      response.writeHead(405, { Allow: "GET, HEAD" }).end();
      return;
    }

    let decodedPath;
    try {
      decodedPath = decodeURIComponent(pathname);
    } catch {
      response.writeHead(400).end("Invalid path.");
      return;
    }
    const relativePath = decodedPath === "/" ? "index.html" : decodedPath.replace(/^\/+/, "");
    const candidate = path.resolve(distRoot, relativePath);
    if (candidate !== distRoot && !candidate.startsWith(distRoot + path.sep)) {
      response.writeHead(403).end("Forbidden.");
      return;
    }

    fs.stat(candidate, (statError, stats) => {
      const filePath = !statError && stats.isFile() ? candidate : indexPath;
      fs.stat(filePath, (fileError, fileStats) => {
        if (fileError || !fileStats.isFile()) {
          response.writeHead(404).end("Not found.");
          return;
        }
        const extension = path.extname(filePath).toLowerCase();
        response.writeHead(200, {
          "content-type": mimeTypes[extension] || "application/octet-stream",
          "content-length": fileStats.size,
          "cache-control": path.basename(filePath) === "index.html"
            ? "no-cache"
            : "public, max-age=31536000, immutable",
          "x-content-type-options": "nosniff",
        });
        if (request.method === "HEAD") {
          response.end();
          return;
        }
        const stream = fs.createReadStream(filePath);
        stream.on("error", () => {
          if (!response.headersSent) response.writeHead(500);
          response.end();
        });
        stream.pipe(response);
      });
    });
  });

  productionUiServer.on("upgrade", (request, socket, head) => {
    let pathname;
    try {
      pathname = new URL(request.url || "/", "http://127.0.0.1").pathname;
    } catch {
      socket.destroy();
      return;
    }
    if (isPathPrefix(pathname, "/ws")) {
      proxyWebSocket(request, socket, head, API_PORT);
      return;
    }
    const parsedRequestUrl = new URL(request.url || "/", "http://127.0.0.1");
    if (
      isPathPrefix(pathname, "/go2rtc") &&
      isAllowedGo2rtcMediaRequest(
        pathname,
        request.method,
        parsedRequestUrl.searchParams,
      )
    ) {
      authorizeGo2rtcMediaRequest(parsedRequestUrl.searchParams.get("src"))
        .then(() => proxyWebSocket(request, socket, head, 1984, true))
        .catch(() => socket.destroy());
      return;
    }
    if (isPathPrefix(pathname, "/go2rtc")) {
      socket.destroy();
      return;
    }
    socket.destroy();
  });

  await new Promise((resolve, reject) => {
    productionUiServer.once("error", reject);
    productionUiServer.listen(0, "127.0.0.1", () => {
      productionUiServer.removeListener("error", reject);
      const address = productionUiServer.address();
      if (!address || typeof address === "string") {
        reject(new Error("Could not determine local UI server address."));
        return;
      }
      productionUiUrl = `http://127.0.0.1:${address.port}`;
      console.log("[AeroGuard] Packaged UI server ready:", productionUiUrl);
      resolve();
    });
  });
}
// AEROGUARD_PACKAGED_UI_SERVER_END

function createMainWindow() {
  const window = new BrowserWindow({
    width: 1600,
    height: 1000,
    minWidth: 1100,
    minHeight: 700,
    show: false,
    backgroundColor: "#0b1220",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWindow = window;
  window.once("ready-to-show", () => {
    window.show();
  });
  window.webContents.once("did-finish-load", () => {
    confirmUpdateHealth(updateHealthMatch);
  });
  installExternalNavigationHandlers(window.webContents, {
    shell,
    portalOptions: PORTAL_URL_OPTIONS,
    getInternalOrigin: () =>
      productionUiUrl
        ? new URL(productionUiUrl).origin
        : new URL(DEV_SERVER_URL).origin,
  });
  window.on("closed", () => {
    if (mainWindow === window) {
      mainWindow = null;
    }
  });
  const uiUrl = app.isPackaged ? productionUiUrl : DEV_SERVER_URL;
  window.loadURL(uiUrl).catch((error) => {
    console.error("Could not load AeroGuard UI:", error);
    app.quit();
  });
}

function internalUiOrigin() {
  return productionUiUrl
    ? new URL(productionUiUrl).origin
    : new URL(DEV_SERVER_URL).origin;
}

function registerDesktopIpc() {
  const isTrustedSender = (event) => {
    if (
      !mainWindow ||
      event.sender !== mainWindow.webContents ||
      event.senderFrame !== mainWindow.webContents.mainFrame
    ) {
      return false;
    }
    try {
      return new URL(event.senderFrame.url).origin === internalUiOrigin();
    } catch {
      return false;
    }
  };
  const runUpdateOperation = async (event, operation) => {
    if (!isTrustedSender(event)) throw new Error("Untrusted Desktop IPC sender.");
    try {
      return await operation();
    } catch (error) {
      console.error("[AeroGuard] Desktop update operation failed:", error);
      throw error;
    }
  };
  ipcMain.handle("aeroguard:connect-account", async (event) => {
    if (!isTrustedSender(event)) throw new Error("Untrusted Desktop IPC sender.");
    if (!desktopConnectPromise) {
      desktopConnectPromise = connectDesktopAccount();
    }
    try {
      return await desktopConnectPromise;
    } finally {
      desktopConnectPromise = null;
    }
  });
  ipcMain.handle("aeroguard:disconnect-account", async (event) => {
    if (!isTrustedSender(event)) throw new Error("Untrusted Desktop IPC sender.");
    desktopSessionGeneration += 1;
    stopDesktopRevocationClient();
    if (desktopRefreshTimer) clearTimeout(desktopRefreshTimer);
    desktopRefreshTimer = null;
    const errors = [];
    if (desktopLocalAccessToken) {
      try {
        await requestJson(localUrl("/auth/logout"), {
          method: "POST",
          headers: {
            Authorization: localAuthorization(desktopLocalAccessToken),
          },
          body: {},
        });
      } catch (error) {
        errors.push(error);
      }
    }
    if (desktopCredentials?.refresh_token && desktopIdentity) {
      try {
        await requestCentral("/oauth/revoke", {
          body: {
            grant_type: "refresh_token",
            client_id: "aeroguard-desktop",
            refresh_token: desktopCredentials.refresh_token,
          },
        });
      } catch (error) {
        errors.push(error);
      }
    }
    desktopLocalAccessToken = null;
    desktopCredentials = null;
    desktopLicenseSyncError = null;
    if (desktopLicenseSyncTimer) clearTimeout(desktopLicenseSyncTimer);
    desktopLicenseSyncTimer = null;
    if (desktopRefreshTimer) clearTimeout(desktopRefreshTimer);
    desktopRefreshTimer = null;
    if (desktopSecureStore) {
      try {
        desktopSecureStore.clear();
      } catch (error) {
        errors.push(error);
      }
    }
    if (errors.length) {
      throw new Error(
        "Local sign-out completed, but one or more remote credentials could not be revoked.",
        { cause: new AggregateError(errors) },
      );
    }
  });
  ipcMain.handle("aeroguard:license-status", async (event) => {
    if (!isTrustedSender(event)) throw new Error("Untrusted Desktop IPC sender.");
    return getDesktopLicenseStatus();
  });
  ipcMain.handle("aeroguard:sync-license", async (event) => {
    if (!isTrustedSender(event)) throw new Error("Untrusted Desktop IPC sender.");
    return synchronizeDesktopLicense();
  });
  ipcMain.handle("aeroguard:update-status", (event) =>
    runUpdateOperation(event, () => updateManager.getStatus()));
  ipcMain.handle("aeroguard:update-check", (event) =>
    runUpdateOperation(event, () => updateManager.check()));
  ipcMain.handle("aeroguard:update-download", (event) =>
    runUpdateOperation(event, () => updateManager.stage()));
  ipcMain.handle("aeroguard:update-install", (event) =>
    runUpdateOperation(event, requestUpdateInstallation));
  const uiUrl = new URL(internalUiOrigin());
  if (!["127.0.0.1", "localhost", "::1"].includes(uiUrl.hostname)) {
    throw new Error("Desktop authentication requires a loopback UI origin.");
  }
  const uiOriginPattern = `${uiUrl.protocol}//${uiUrl.host}/*`;
  const uiWebSocketPattern = `${uiUrl.protocol === "https:" ? "wss:" : "ws:"}//${uiUrl.host}/*`;
  session.defaultSession.webRequest.onBeforeSendHeaders(
    {
      urls: [
        `http://127.0.0.1:${API_PORT}/*`,
        `ws://127.0.0.1:${API_PORT}/*`,
        uiOriginPattern,
        uiWebSocketPattern,
      ],
    },
    (details, callback) => {
      const requestHeaders = { ...details.requestHeaders };
      let url;
      try {
        url = new URL(details.url);
      } catch {
        callback({ requestHeaders });
        return;
      }
      const onLocalApi =
        ["http:", "ws:"].includes(url.protocol) &&
        url.hostname === "127.0.0.1" &&
        url.port === String(API_PORT);
      const onUiApi =
        url.host === uiUrl.host &&
        (url.protocol === uiUrl.protocol ||
          url.protocol === (uiUrl.protocol === "https:" ? "wss:" : "ws:")) &&
        ["/api", "/uploads", "/ws"].some((prefix) =>
          isPathPrefix(url.pathname, prefix),
        );
      if (mainWindow && details.webContentsId === mainWindow.webContents.id && (onLocalApi || onUiApi)) {
        applyLocalAuthorization(requestHeaders);
      }
      callback({ requestHeaders });
    },
  );
}

app.on("before-quit", (event) => {
  if (quitAfterRuntimeShutdown) return;
  event.preventDefault();
  if (runtimeShutdownPromise) return;
  desktopAppQuitting = true;
  if (desktopUpdateTimer) clearTimeout(desktopUpdateTimer);
  desktopUpdateTimer = null;
  void updateManager.cancel();
  stopDesktopRevocationClient();
  stopDesktopLicenseScheduler();
  if (desktopRefreshTimer) clearTimeout(desktopRefreshTimer);
  desktopRefreshTimer = null;
  if (productionUiServer) {
    productionUiServer.close();
    productionUiServer = null;
  }
  stopOwnedBackend();
  runtimeShutdownPromise = (async () => {
    try {
      if (localPostgresRuntime) localPostgresRuntime.stop();
    } catch (error) {
      console.error("[AeroGuard] Could not stop bundled PostgreSQL safely:", error);
      dialog.showErrorBox(
        "AeroGuard shutdown issue",
        "The bundled PostgreSQL server did not stop cleanly. Customer data was not removed."
      );
    } finally {
      quitAfterRuntimeShutdown = true;
      app.quit();
    }
  })();
});
powerMonitor.on("resume", () => {
  void checkDesktopUpdate();
  if (desktopCredentials?.access_token && desktopLocalAccessToken) {
    scheduleDesktopLicenseSync(0);
  }
});
app.whenReady().then(async () => {
  if (!hasSingleInstanceLock) return;
  try {
    const postgresRuntimeRoot = app.isPackaged
      ? path.join(process.resourcesPath, "PostgreSQL")
      : path.resolve(__dirname, "..", "installer-resources", "PostgreSQL");
    localPostgresRuntime = createPostgresRuntime({
      runtimeRoot: postgresRuntimeRoot,
      dataRoot: path.join(DATA_ROOT, "postgres-data"),
      installRoot: app.isPackaged ? path.dirname(process.execPath) : null,
      enforceDataDirectoryIsolation: app.isPackaged,
      credentialStore: createSecureStore({
        safeStorage,
        userDataPath: DATA_ROOT,
        fileName: "postgres-credentials.bin",
      }),
    });
    const postgres = await localPostgresRuntime.start();
    postgresConnectionString = postgres.connectionString;
    await ensureBackendReady({
      initializeLocalSchema: !postgres.schemaInitialized,
    });
    if (!postgres.schemaInitialized) {
      localPostgresRuntime.markSchemaInitialized();
    }
    await restoreDesktopSession();
    if (app.isPackaged) {
      await startProductionUiServer();
    }
    registerDesktopIpc();
    createMainWindow();
    startDesktopUpdateScheduler();
  } catch (error) {
    console.error("[AeroGuard] Startup failed:", error);
    dialog.showErrorBox(
      "AeroGuard startup failed",
      error.message
    );
    app.quit();
  }
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createMainWindow();
    }
  });
});
app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
