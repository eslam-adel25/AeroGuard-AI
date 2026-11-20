"use strict";

const { spawn } = require("node:child_process");
const http = require("node:http");
const path = require("node:path");
const { getApiPort } = require("./runtime-config.cjs");

const websiteOrigin = "http://localhost:5174";
const websiteApiOrigin = "http://127.0.0.1:8002";
const centralApiOrigin = "http://127.0.0.1:8000";
const desktopHost = "127.0.0.1";
const desktopPort = 5175;
const desktopServerUrl = `http://${desktopHost}:${desktopPort}`;
const frontendRoot = path.resolve(__dirname, "..");

function createDevelopmentEnvironment(source = process.env) {
  return {
    ...source,
    ENVIRONMENT: source.ENVIRONMENT || "development",
    AEROGUARD_API_PORT: String(getApiPort(source)),
    AEROGUARD_DEV_CENTRAL_ORIGIN:
      source.AEROGUARD_DEV_CENTRAL_ORIGIN || centralApiOrigin,
    AEROGUARD_DEV_SERVER_URL: desktopServerUrl,
    AEROGUARD_DEV_PORTAL_ORIGIN: websiteOrigin,
  };
}

function getText(url, { method = "GET", body } = {}) {
  return new Promise((resolve, reject) => {
    const request = http.request(
      url,
      {
        method,
        timeout: 15000,
        headers:
          body === undefined ? {} : { "content-type": "application/json" },
      },
      (response) => {
        let responseBody = "";
        response.setEncoding("utf8");
        response.on("data", (chunk) => {
          responseBody += chunk;
        });
        response.on("end", () => {
          resolve({ statusCode: response.statusCode || 0, body: responseBody });
        });
      },
    );
    request.on("timeout", () => {
      const error = new Error("Development server request timed out.");
      error.code = "ETIMEDOUT";
      request.destroy(error);
    });
    request.on("error", reject);
    if (body !== undefined) request.end(body);
    else request.end();
  });
}

async function verifyViteMode(baseUrl, mode, description) {
  const page = await getText(new URL("/desktop/authorize", baseUrl));
  if (page.statusCode !== 200) {
    throw new Error(`${description} returned HTTP ${page.statusCode}.`);
  }
  const portalModule = await getText(
    new URL("/src/config/portal.ts", baseUrl),
  );
  if (portalModule.statusCode !== 200) {
    throw new Error(`${description} did not serve the portal configuration.`);
  }
  if (
    !new RegExp(
      `"VITE_AEROGUARD_APP_MODE"\\s*:\\s*"${mode}"`,
    ).test(portalModule.body)
  ) {
    throw new Error(`${description} is not running in ${mode} mode.`);
  }
}

async function waitForWebsite() {
  const deadline = Date.now() + 30000;
  let lastError;
  while (Date.now() < deadline) {
    try {
      await verifyViteMode(websiteOrigin, "website", "Local Website server");
      await verifyWebsiteBackend();
      console.log(`[AeroGuard] Using local Website at ${websiteOrigin}.`);
      return;
    } catch (error) {
      if (!["ECONNREFUSED", "ETIMEDOUT"].includes(error.code)) {
        throw error;
      }
      lastError = error;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  }
  throw new Error(
    `Local Website server is unavailable at ${websiteOrigin}. ` +
      "Start the Website with `npm run dev -- --host 127.0.0.1 --port 5174` " +
      `before starting Desktop. ${lastError?.message || ""}`.trim(),
  );
}

async function verifyWebsiteBackend(baseUrl = websiteApiOrigin) {
  const healthResponse = await getText(
    new URL("/health/ready", baseUrl),
  );
  if (healthResponse.statusCode !== 200) {
    throw new Error(
      `Website Backend readiness returned HTTP ${healthResponse.statusCode}.`,
    );
  }
  let health;
  try {
    health = JSON.parse(healthResponse.body);
  } catch {
    throw new Error("Website Backend readiness returned invalid JSON.");
  }
  if (
    health.status !== "ok" ||
    health.runtime_profile !== "legacy" ||
    health.database_name !== "aeroguard_db" ||
    health.api_routes_ready !== true ||
    health.central_identity_issuer !== centralApiOrigin
  ) {
    throw new Error(
      "Port 8002 is not a ready Legacy Website Backend connected to aeroguard_db with the expected local Central issuer.",
    );
  }

  const openApiResponse = await getText(
    new URL("/openapi.json", baseUrl),
  );
  if (openApiResponse.statusCode !== 200) {
    throw new Error(
      `Website Backend OpenAPI returned HTTP ${openApiResponse.statusCode}.`,
    );
  }
  let openApi;
  try {
    openApi = JSON.parse(openApiResponse.body);
  } catch {
    throw new Error("Website Backend OpenAPI returned invalid JSON.");
  }
  const requiredPaths = [
    "/api/v1/auth/login",
    "/api/v1/portal/account",
    "/api/v1/oauth/authorize",
    "/api/v1/oauth/token",
    "/api/v1/oauth/local-ticket",
    "/api/v1/oauth/local-exchange",
    "/api/v1/desktop/license",
    "/api/v1/.well-known/jwks.json",
  ];
  if (
    openApi.info?.["x-aeroguard-runtime-profile"] !== "legacy" ||
    requiredPaths.some((pathname) => !openApi.paths?.[pathname])
  ) {
    throw new Error(
      "Website Backend does not expose all required Legacy and Desktop authorization routes.",
    );
  }

  const loginResponse = await getText(
    new URL("/api/v1/auth/login", baseUrl),
    { method: "POST", body: "{}" },
  );
  if (loginResponse.statusCode !== 422) {
    throw new Error(
      `Website login validation returned HTTP ${loginResponse.statusCode}, expected 422 for an empty test request.`,
    );
  }
  const portalResponse = await getText(
    new URL("/api/v1/portal/account", baseUrl),
  );
  if (portalResponse.statusCode !== 401) {
    throw new Error(
      `Website portal authorization returned HTTP ${portalResponse.statusCode}, expected 401 without credentials.`,
    );
  }
}

async function waitForDesktopVite(vite) {
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    if (vite.exitCode !== null || vite.signalCode !== null) {
      throw new Error("Desktop Vite exited before its development server was ready.");
    }
    try {
      await verifyViteMode(desktopServerUrl, "desktop", "Desktop Vite server");
      return;
    } catch (error) {
      if (!["ECONNREFUSED", "ETIMEDOUT"].includes(error.code)) {
        throw error;
      }
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
  }
  throw new Error("Desktop Vite did not become ready within 30 seconds.");
}

async function start() {
  await waitForWebsite();

  const environment = createDevelopmentEnvironment();
  const vite = spawn(
    process.execPath,
    [
      path.join(frontendRoot, "node_modules", "vite", "bin", "vite.js"),
      "--host",
      desktopHost,
      "--port",
      String(desktopPort),
      "--strictPort",
      "--mode",
      "desktop",
    ],
    { cwd: frontendRoot, env: environment, stdio: "inherit" },
  );
  let electron;
  let shuttingDown = false;

  function shutdown(exitCode = 0) {
    if (shuttingDown) return;
    shuttingDown = true;
    vite.kill();
    if (electron && electron.exitCode === null) electron.kill();
    process.exitCode = exitCode;
  }

  process.on("SIGINT", () => shutdown(130));
  process.on("SIGTERM", () => shutdown(143));
  vite.on("error", (error) => {
    console.error("Could not start the Desktop Vite server:", error);
    shutdown(1);
  });
  vite.on("exit", (code) => {
    if (!shuttingDown) shutdown(code ?? 1);
  });

  try {
    await waitForDesktopVite(vite);
    if (shuttingDown) return;
    electron = spawn(require("electron"), ["."], {
      cwd: frontendRoot,
      env: environment,
      stdio: "inherit",
    });
    electron.on("error", (error) => {
      console.error("Could not start the Electron application:", error);
      shutdown(1);
    });
    electron.on("exit", (code) => shutdown(code ?? 1));
  } catch (error) {
    console.error(error.message);
    shutdown(1);
  }
}

if (require.main === module) {
  void start().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

module.exports = {
  createDevelopmentEnvironment,
  verifyWebsiteBackend,
  verifyViteMode,
  waitForWebsite,
};
