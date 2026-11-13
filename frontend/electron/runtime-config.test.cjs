"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");
const {
  getCentralOrigin,
  getApiPort,
  getBackendEnvironment,
  getPersistentDataRoot,
} = require("./runtime-config.cjs");

test("development Central origin is loopback-only and ignored when packaged", () => {
  const development = {
    ENVIRONMENT: "development",
    AEROGUARD_DEV_CENTRAL_ORIGIN: "http://127.0.0.1:8000",
  };
  assert.equal(getCentralOrigin(development), "http://127.0.0.1:8000");
  assert.throws(
    () =>
      getCentralOrigin({
        ...development,
        AEROGUARD_DEV_CENTRAL_ORIGIN: "http://example.test:8000",
      }),
    /allowed only as http:\/\/127.0.0.1:8000 in development/,
  );
  assert.equal(
    getCentralOrigin(
      {
        ...development,
        AEROGUARD_CENTRAL_ORIGIN: "https://central.example.test",
      },
      { isPackaged: true, productionOrigin: "https://portal.example.test" },
    ),
    "https://central.example.test",
  );
});

test("persistent data root defaults to LOCALAPPDATA\\AeroGuard", () => {
  assert.equal(
    getPersistentDataRoot({ LOCALAPPDATA: "C:\\Users\\test\\AppData\\Local" }),
    path.join("C:\\Users\\test\\AppData\\Local", "AeroGuard")
  );
});

test("development mode keeps a separate LocalAppData\\AeroGuard-Dev root", () => {
  assert.equal(
    getPersistentDataRoot(
      {
        ENVIRONMENT: "development",
        LOCALAPPDATA: "C:\\Users\\test\\AppData\\Local",
      },
      null,
      { isPackaged: false },
    ),
    path.join("C:\\Users\\test\\AppData\\Local", "AeroGuard-Dev")
  );
  assert.equal(
    getPersistentDataRoot(
      {
        ENVIRONMENT: "development",
        LOCALAPPDATA: "C:\\Users\\test\\AppData\\Local",
      },
      null,
      { isPackaged: true },
    ),
    path.join("C:\\Users\\test\\AppData\\Local", "AeroGuard")
  );
});

test("persistent data root accepts an isolated override", () => {
  assert.equal(
    getPersistentDataRoot(
      { AEROGUARD_DATA_DIR: "C:\\Temp\\aeroguard-poc" },
      "C:\\Users\\test\\AppData\\Roaming"
    ),
    path.resolve("C:\\Temp\\aeroguard-poc")
  );
});

test("API port defaults to the Desktop port and accepts configured port", () => {
  assert.equal(getApiPort({}), 8001);
  assert.equal(getApiPort({ AEROGUARD_API_PORT: "8011" }), 8011);
});

test("Desktop API port ignores the legacy PORT environment variable", () => {
  assert.equal(
    getApiPort({ PORT: "8000" }),
    8001
  );
  assert.equal(
    getApiPort({ AEROGUARD_API_PORT: "8011", PORT: "8000" }),
    8011
  );
});

test("Desktop API port rejects the Website backend port", () => {
  assert.throws(
    () => getApiPort({ AEROGUARD_API_PORT: "8000" }),
    /must not use the Website port 8000/
  );
});

test("invalid API port is rejected", () => {
  assert.throws(
    () => getApiPort({ AEROGUARD_API_PORT: "70000" }),
    /AEROGUARD_API_PORT must be an integer/
  );
});

test("backend environment selects Local and omits Central database configuration", () => {
  const inherited = {
    DATABASE_URL: "postgresql://legacy.example/aeroguard",
    AEROGUARD_CENTRAL_DATABASE_URL: "postgresql://central.example/aeroguard",
    AEROGUARD_CENTRAL_SIGNING_KEY_DIR: "C:\\central\\keys",
    CENTRAL_CLIENT_SECRET: "must-not-reach-local-runtime",
    AEROGUARD_CENTRAL_ORIGIN: "https://central.example",
    AEROGUARD_DEV_CENTRAL_ORIGIN: "http://127.0.0.1:8000",
    AEROGUARD_LOCAL_DATABASE_URL: "postgresql://127.0.0.1/aeroguard",
    KEEP_EXISTING: "present",
  };
  const env = getBackendEnvironment(
    inherited,
    "C:\\AeroGuard\\backend",
    "C:\\Temp\\aeroguard-poc",
    8011
  );

  assert.equal(env.DATABASE_URL, undefined);
  assert.equal(env.AEROGUARD_CENTRAL_DATABASE_URL, undefined);
  assert.equal(env.AEROGUARD_CENTRAL_SIGNING_KEY_DIR, undefined);
  assert.equal(env.CENTRAL_CLIENT_SECRET, undefined);
  assert.equal(env.AEROGUARD_CENTRAL_ORIGIN, "https://central.example");
  assert.equal(
    env.AEROGUARD_DEV_CENTRAL_ORIGIN,
    "http://127.0.0.1:8000",
  );
  assert.equal(
    env.AEROGUARD_LOCAL_DATABASE_URL,
    "postgresql://127.0.0.1/aeroguard"
  );
  assert.equal(env.AEROGUARD_RUNTIME_PROFILE, "local");
  assert.equal(env.KEEP_EXISTING, "present");
  assert.equal(env.AEROGUARD_DATA_DIR, "C:\\Temp\\aeroguard-poc");
  assert.equal(env.AEROGUARD_API_PORT, "8011");
  assert.equal(env.PYTHONPATH, "C:\\AeroGuard\\backend");
  assert.equal(env.PYTHONUNBUFFERED, "1");
});

test("backend environment requires an explicit Local database URL", () => {
  assert.throws(
    () =>
      getBackendEnvironment(
        { DATABASE_URL: "postgresql://legacy.example/aeroguard" },
        "C:\\AeroGuard\\backend",
        "C:\\Temp\\aeroguard",
        8011
      ),
    /AEROGUARD_LOCAL_DATABASE_URL must be configured/
  );
});

test("backend environment rejects invalid or incomplete Local database URLs", () => {
  assert.throws(
    () =>
      getBackendEnvironment(
        { AEROGUARD_LOCAL_DATABASE_URL: "not-a-database-url" },
        "C:\\AeroGuard\\backend",
        "C:\\Temp\\aeroguard",
        8011
      ),
    /AEROGUARD_LOCAL_DATABASE_URL must be a valid database URL/
  );
  assert.throws(
      () =>
        getBackendEnvironment(
          { AEROGUARD_LOCAL_DATABASE_URL: "postgresql://localhost" },
          "C:\\AeroGuard\\backend",
          "C:\\Temp\\aeroguard",
          8011
        ),
      /AEROGUARD_LOCAL_DATABASE_URL must be a valid database URL/
  );
});

test("backend environment rejects a Local URL targeting legacy or Central", () => {
  const legacy = "postgresql://legacy.example/aeroguard";
  assert.throws(
    () =>
      getBackendEnvironment(
        {
          DATABASE_URL: legacy,
          AEROGUARD_LOCAL_DATABASE_URL:
            "postgresql://different-user:secret@legacy.example:5432/aeroguard",
        },
        "C:\\AeroGuard\\backend",
        "C:\\Temp\\aeroguard",
        8011
      ),
    /must not target a legacy or Central database/
  );
  assert.throws(
    () =>
      getBackendEnvironment(
        {
          AEROGUARD_CENTRAL_DATABASE_URL:
            "postgresql://central.example/aeroguard",
          AEROGUARD_LOCAL_DATABASE_URL:
            "postgresql://central.example:5432/aeroguard",
        },
        "C:\\AeroGuard\\backend",
        "C:\\Temp\\aeroguard",
        8011
      ),
    /must not target a legacy or Central database/
  );
});

test("backend environment rejects remote Local PostgreSQL URLs", () => {
  for (const url of [
    "postgresql://database.example/aeroguard",
    "sqlite:///C:/Users/test/aeroguard.db",
  ]) {
    assert.throws(
      () =>
        getBackendEnvironment(
          { AEROGUARD_LOCAL_DATABASE_URL: url },
          "C:\\AeroGuard\\backend",
          "C:\\Temp\\aeroguard",
          8011
        ),
      /must target a loopback PostgreSQL instance/
    );
  }
});

test("backend environment accepts IPv4 and IPv6 PostgreSQL loopback URLs", () => {
  for (const host of ["127.0.0.1", "localhost", "[::1]"]) {
    const env = getBackendEnvironment(
      { AEROGUARD_LOCAL_DATABASE_URL: `postgresql://user:secret@${host}/aeroguard` },
      "C:\\AeroGuard\\backend",
      "C:\\Temp\\aeroguard",
      8011
    );
    assert.equal(env.AEROGUARD_LOCAL_DATABASE_URL.includes("secret"), true);
  }
});
