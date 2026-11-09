"use strict";

const path = require("node:path");

function getPersistentDataRoot(env = process.env, appDataPath) {
  const configuredRoot = env.AEROGUARD_DATA_DIR?.trim();
  if (configuredRoot) {
    return path.resolve(configuredRoot);
  }

  const localAppData =
    env.LOCALAPPDATA ||
    (appDataPath
      ? path.resolve(appDataPath, "..", "Local")
      : null);
  if (!localAppData) {
    throw new Error("LOCALAPPDATA is not available.");
  }

  return path.join(localAppData, "AeroGuard");
}

function getApiPort(env = process.env) {
  const configuredPort = env.AEROGUARD_API_PORT || env.PORT || "8000";
  const port = Number(configuredPort);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error("AEROGUARD_API_PORT must be an integer from 1 to 65535.");
  }
  return port;
}

function databaseTarget(connectionString, key, required = true) {
  const value = connectionString?.trim();
  if (!value) {
    if (required) {
      throw new Error(
        `${key} must be configured for the Local Desktop runtime.`
      );
    }
    return null;
  }

  try {
    const url = new URL(value);
    const backend = url.protocol.slice(0, -1).split("+", 1)[0].toLowerCase();
    if (!["postgres", "postgresql", "sqlite"].includes(backend)) {
      throw new Error();
    }
    const database =
      backend === "sqlite"
        ? decodeURIComponent(url.pathname)
        : decodeURIComponent(url.pathname.replace(/^\/+/, ""));
    if (backend !== "sqlite" && !database) {
      throw new Error();
    }
    if (backend === "sqlite") {
      return `${backend}:${database}`;
    }
    const host = (url.hostname || "localhost").toLowerCase();
    const port = url.port || (["postgres", "postgresql"].includes(backend) ? "5432" : "");
    return `${backend}:${host}:${port}:${database}`;
  } catch {
    if (required) {
      throw new Error(`${key} must be a valid database URL.`);
    }
    return null;
  }
}

function validateLocalPostgresUrl(connectionString) {
  let url;
  try {
    url = new URL(connectionString);
  } catch {
    throw new Error(
      "AEROGUARD_LOCAL_DATABASE_URL must target a loopback PostgreSQL instance."
    );
  }
  const backend = url.protocol.slice(0, -1).split("+", 1)[0].toLowerCase();
  const hostname = url.hostname.toLowerCase().replace(/^\[|\]$/g, "");
  if (
    !["postgres", "postgresql"].includes(backend) ||
    !["localhost", "127.0.0.1", "::1"].includes(hostname)
  ) {
    throw new Error(
      "AEROGUARD_LOCAL_DATABASE_URL must target a loopback PostgreSQL instance."
    );
  }
}

function getBackendEnvironment(
  env,
  backendRoot,
  dataRoot,
  apiPort
) {
  const localDatabaseUrl = env.AEROGUARD_LOCAL_DATABASE_URL?.trim();
  const localTarget = databaseTarget(
    localDatabaseUrl,
    "AEROGUARD_LOCAL_DATABASE_URL"
  );
  const protectedDatabaseTargets = [
    databaseTarget(env.DATABASE_URL, "DATABASE_URL", false),
    databaseTarget(
      env.AEROGUARD_CENTRAL_DATABASE_URL,
      "AEROGUARD_CENTRAL_DATABASE_URL",
      false
    ),
  ];
  if (protectedDatabaseTargets.some((target) => target === localTarget)) {
    throw new Error(
      "AEROGUARD_LOCAL_DATABASE_URL must not target a legacy or Central database."
    );
  }
  validateLocalPostgresUrl(localDatabaseUrl);

  const backendEnvironment = { ...env };
  delete backendEnvironment.DATABASE_URL;
  delete backendEnvironment.AEROGUARD_ALLOW_LEGACY_PROFILE;
  for (const key of Object.keys(backendEnvironment)) {
    if (
      key !== "AEROGUARD_CENTRAL_ORIGIN" &&
      /(?:^|_)CENTRAL(?:_|$)/i.test(key)
    ) {
      delete backendEnvironment[key];
    }
  }

  return {
    ...backendEnvironment,
    AEROGUARD_RUNTIME_PROFILE: "local",
    AEROGUARD_LOCAL_DATABASE_URL: localDatabaseUrl,
    AEROGUARD_DATA_DIR: dataRoot,
    AEROGUARD_API_PORT: String(apiPort),
    PYTHONPATH: backendRoot,
    PYTHONUNBUFFERED: "1",
  };
}

module.exports = {
  getApiPort,
  getBackendEnvironment,
  getPersistentDataRoot,
  validateLocalPostgresUrl,
};
