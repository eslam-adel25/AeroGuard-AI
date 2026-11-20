"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");

test("Desktop Vite uses its Local API port without Website proxy fallbacks", async () => {
  const { loadConfigFromFile } = await import("vite");
  const frontendRoot = path.resolve(__dirname, "..");
  const configPath = path.join(frontendRoot, "vite.config.ts");
  const originalEnvironment = {
    AEROGUARD_API_PORT: process.env.AEROGUARD_API_PORT,
    PORT: process.env.PORT,
    VITE_API_PROXY_TARGET: process.env.VITE_API_PROXY_TARGET,
  };

  delete process.env.AEROGUARD_API_PORT;
  process.env.PORT = "8000";
  process.env.VITE_API_PROXY_TARGET = "http://127.0.0.1:8000";
  try {
    const desktop = await loadConfigFromFile(
      { command: "serve", mode: "desktop" },
      configPath,
      frontendRoot,
      "silent",
    );
    const website = await loadConfigFromFile(
      { command: "serve", mode: "development" },
      configPath,
      frontendRoot,
      "silent",
    );

    assert.equal(desktop.config.server.proxy["/api"].target, "http://127.0.0.1:8001");
    assert.equal(website.config.server.proxy["/api"].target, "http://127.0.0.1:8000");

    process.env.AEROGUARD_API_PORT = "8000";
    await assert.rejects(
      loadConfigFromFile(
        { command: "serve", mode: "desktop" },
        configPath,
        frontendRoot,
        "silent",
      ),
      /must not target the Central port 8000/,
    );
  } finally {
    for (const [name, value] of Object.entries(originalEnvironment)) {
      if (value === undefined) {
        delete process.env[name];
      } else {
        process.env[name] = value;
      }
    }
  }
});
