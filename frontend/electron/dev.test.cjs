"use strict";

const assert = require("node:assert/strict");
const http = require("node:http");
const test = require("node:test");
const {
  createDevelopmentEnvironment,
  verifyWebsiteBackend,
  verifyViteMode,
} = require("./dev.cjs");

test("Electron development config separates local Website and Desktop Vite origins", () => {
  const inherited = { KEEP_EXISTING: "present" };
  const environment = createDevelopmentEnvironment(inherited);

  assert.equal(environment.AEROGUARD_DEV_PORTAL_ORIGIN, "http://localhost:5173");
  assert.equal(
    environment.AEROGUARD_DEV_SERVER_URL,
    "http://127.0.0.1:5174"
  );
  assert.equal(environment.AEROGUARD_API_PORT, "8001");
  assert.equal(environment.ENVIRONMENT, "development");
  assert.equal(
    environment.AEROGUARD_DEV_CENTRAL_ORIGIN,
    "http://127.0.0.1:8000",
  );
  assert.equal(environment.KEEP_EXISTING, "present");
  assert.equal(inherited.AEROGUARD_DEV_PORTAL_ORIGIN, undefined);
});

test("Desktop API port is not inherited from the Website PORT setting", () => {
  assert.equal(
    createDevelopmentEnvironment({ PORT: "8000" }).AEROGUARD_API_PORT,
    "8001"
  );
  assert.equal(
    createDevelopmentEnvironment({ AEROGUARD_API_PORT: "8011" })
      .AEROGUARD_API_PORT,
    "8011"
  );
});

async function withWebsiteBackend(overrides = {}, callback) {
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
  const server = http.createServer((request, response) => {
    if (request.url === "/health/ready") {
      response
        .writeHead(200, { "content-type": "application/json" })
        .end(
          JSON.stringify({
            status: "ok",
            runtime_profile: "legacy",
            database_name: "aeroguard_db",
            api_routes_ready: true,
            central_identity_issuer: "http://127.0.0.1:8000",
            ...overrides.health,
          }),
        );
      return;
    }
    if (request.url === "/openapi.json") {
      response
        .writeHead(200, { "content-type": "application/json" })
        .end(
          JSON.stringify({
            info: { "x-aeroguard-runtime-profile": "legacy" },
            paths: Object.fromEntries(requiredPaths.map((path) => [path, {}])),
            ...overrides.openapi,
          }),
        );
      return;
    }
    if (request.url === "/api/v1/auth/login" && request.method === "POST") {
      response.writeHead(422).end("{}");
      return;
    }
    if (request.url === "/api/v1/portal/account") {
      response.writeHead(401).end("{}");
      return;
    }
    response.writeHead(404).end("{}");
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  try {
    await callback(`http://127.0.0.1:${address.port}`);
  } finally {
    await new Promise((resolve, reject) =>
      server.close((error) => (error ? reject(error) : resolve())),
    );
  }
}

test("Desktop startup validates Website backend profile, DB, routes, and API responses", async () => {
  await withWebsiteBackend({}, (origin) => verifyWebsiteBackend(origin));
  await withWebsiteBackend(
    { health: { database_name: "aeroguard_local" } },
    (origin) =>
      assert.rejects(
        verifyWebsiteBackend(origin),
        /not a ready Legacy Website Backend connected to aeroguard_db/,
      ),
  );
  await withWebsiteBackend(
    { health: { central_identity_issuer: "https://central.example.test" } },
    (origin) =>
      assert.rejects(
        verifyWebsiteBackend(origin),
        /expected local Central issuer/,
      ),
  );
});

async function withViteMode(mode, callback) {
  const server = http.createServer((request, response) => {
    if (request.url === "/desktop/authorize") {
      response.writeHead(200, { "content-type": "text/html" }).end("<div id=app></div>");
      return;
    }
    if (request.url === "/src/config/portal.ts") {
      response
        .writeHead(200, { "content-type": "text/javascript" })
        .end(`import.meta.env = {"VITE_AEROGUARD_APP_MODE": "${mode}"}`);
      return;
    }
    response.writeHead(404).end();
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  try {
    await callback(`http://127.0.0.1:${address.port}`);
  } finally {
    await new Promise((resolve, reject) =>
      server.close((error) => (error ? reject(error) : resolve()))
    );
  }
}

test("local Website server validation requires Website Vite mode", async () => {
  await withViteMode("website", (origin) =>
    verifyViteMode(origin, "website", "Local Website server")
  );
  await withViteMode("desktop", (origin) =>
    assert.rejects(
      verifyViteMode(origin, "website", "Local Website server"),
      /not running in website mode/
    )
  );
});
