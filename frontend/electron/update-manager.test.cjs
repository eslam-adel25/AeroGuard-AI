"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const https = require("node:https");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { Readable } = require("node:stream");
const test = require("node:test");
const {
  PRODUCT_ID,
  canonicalize,
  compareVersions,
  createUpdateManager,
  requestStream,
  validateManifest,
} = require("./update-manager.cjs");

function signedManifest(privateKey, overrides = {}, keyId = "test-2026") {
  const now = Date.now();
  const manifest = {
    schemaVersion: 1,
    productId: PRODUCT_ID,
    platform: "win32",
    architecture: "x64",
    version: "1.2.0",
    minimumSupportedVersion: "1.0.0",
    channel: "stable",
    releaseTimestamp: new Date(now - 60_000).toISOString(),
    expiresAt: new Date(now + 60 * 24 * 60 * 60 * 1000).toISOString(),
    artifactUrl: "https://updates.example.test/AeroGuard-1.2.0-Setup.exe",
    artifactSha256: "a".repeat(64),
    artifactSize: 1024,
    minimumLocalRuntimeVersion: "1.0.0",
    minimumLocalSchemaVersion: "local-1",
    releaseNotes: "Security fixes",
    mandatory: false,
    ...overrides,
  };
  const signature = crypto.sign(
    null,
    Buffer.from(canonicalize(manifest)),
    privateKey,
  ).toString("base64");
  return {
    ...manifest,
    signature: { algorithm: "Ed25519", keyId, value: signature },
  };
}

test("valid signed manifests are accepted and versions compare semantically", () => {
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey);
  const validated = validateManifest(manifest, {
    currentVersion: "1.1.9",
    trustedKeys: { "test-2026": publicKey },
    platform: "win32",
    arch: "x64",
    channel: "stable",
    trustedOrigin: "https://updates.example.test",
  });
  assert.equal(validated.version, "1.2.0");
  assert.equal(compareVersions("1.10.0", "1.9.9"), 1);
  assert.equal(compareVersions("1.2.0", "1.2.0-rc.2"), 1);
  assert.equal(compareVersions("1.2.0-rc.10", "1.2.0-rc.2"), 1);

  const rotated = crypto.generateKeyPairSync("ed25519");
  const rotationManifest = signedManifest(rotated.privateKey, {}, "test-2027");
  assert.equal(validateManifest(rotationManifest, {
    currentVersion: "1.1.9",
    trustedKeys: { "test-2026": publicKey, "test-2027": rotated.publicKey },
    platform: "win32",
    arch: "x64",
    trustedOrigin: "https://updates.example.test",
  }).signature.keyId, "test-2027");
});

test("Central policy metadata controls mandatory and automatic update behavior", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-policy-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey, {
    version: "1.1.0",
    minimumSupportedVersion: "1.1.0",
    mandatory: true,
  });
  const manager = createUpdateManager({
    app: { getPath: (name) => path.join(root, name) },
    currentVersion: "1.0.0",
    updateOrigin: "https://central.example.test",
    trustedArtifactOrigins: ["https://updates.example.test"],
    trustedKeys: { "test-2026": publicKey },
    platform: "win32",
    arch: "x64",
    fetchManifest: async () => ({
      release: manifest,
      policy: {
        distributionEnabled: true,
        mandatory: false,
        autoDownload: false,
        minimumSupportedVersion: "1.1.0",
        checkIntervalSeconds: 3600,
      },
    }),
  });
  const status = await manager.check();
  assert.equal(status.state, "UPDATE_AVAILABLE");
  assert.equal(status.mandatory, true);
  assert.equal(status.autoDownload, true);
  assert.equal(status.minimumSupportedVersion, "1.1.0");
});

test("manifest tampering and unsupported targets are rejected", () => {
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey);
  assert.throws(
    () => validateManifest({ ...manifest, artifactSha256: "b".repeat(64) }, {
      currentVersion: "1.1.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
    }),
    /signature verification failed/,
  );
  assert.throws(
    () => validateManifest({ ...manifest, version: "1.0.0" }, {
      currentVersion: "0.9.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
    }),
    /signature verification failed/,
  );
  assert.throws(
    () => validateManifest(signedManifest(privateKey, { productId: "other.product" }), {
      currentVersion: "1.1.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
    }),
    /different product/,
  );
  assert.throws(
    () => validateManifest(signedManifest(privateKey, { architecture: "arm64" }), {
      currentVersion: "1.1.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
    }),
    /different product or platform/,
  );
  assert.throws(
    () => validateManifest(signedManifest(privateKey, { version: "1.0.0" }), {
      currentVersion: "1.1.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
    }),
    /Downgrade/,
  );
  assert.throws(
    () => validateManifest(signedManifest(privateKey, {
      artifactUrl: "https://untrusted.example.test/update.exe",
    }), {
      currentVersion: "1.1.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
      trustedOrigin: "https://updates.example.test",
    }),
    /origin is not trusted/,
  );
  assert.throws(
    () => validateManifest(manifest, {
      currentVersion: "1.1.0", trustedKeys: { "retired-key": publicKey },
      platform: "win32", arch: "x64",
    }),
    /signing key is not trusted/,
  );
  assert.throws(
    () => validateManifest(signedManifest(privateKey, { schemaVersion: 2 }), {
      currentVersion: "1.1.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
    }),
    /Unsupported update manifest schema/,
  );
  assert.throws(
    () => validateManifest(signedManifest(privateKey, {
      expiresAt: new Date(Date.now() - 1000).toISOString(),
    }), {
      currentVersion: "1.1.0", trustedKeys: { "test-2026": publicKey },
      platform: "win32", arch: "x64",
      trustedOrigin: "https://updates.example.test",
    }),
    /expired/,
  );
});

test("update manager keeps production updates blocked without configured trust", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-"));
  const appData = path.join(root, "appData");
  const manager = createUpdateManager({
    app: { getPath: (name) => name === "temp" ? root : appData },
    currentVersion: "1.0.0",
    env: {
      AEROGUARD_UPDATE_ORIGIN: "https://attacker.example.test",
      AEROGUARD_UPDATE_PUBLIC_KEY_BASE64: "untrusted-key-material",
    },
  });
  const status = await manager.check();
  assert.equal(status.state, "FAILED");
  assert.equal(status.error, "PRODUCTION_UPDATE_TRUST_NOT_CONFIGURED");
  fs.rmSync(root, { recursive: true, force: true });
});

test("download verifies exact bytes and Authenticode before staging outside customer data", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-stage-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const artifact = Buffer.from("signed installer fixture");
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey, {
    artifactSha256: crypto.createHash("sha256").update(artifact).digest("hex"),
    artifactSize: artifact.length,
  });
  const customerData = path.join(root, "customer-data");
  fs.mkdirSync(customerData);
  fs.writeFileSync(path.join(customerData, "customer.db"), "preserve");
  const manager = createUpdateManager({
    app: { getPath: (name) => name === "temp" ? path.join(root, "temp") : path.join(root, "appData") },
    currentVersion: "1.1.0",
    env: {
      UNTRUSTED_UPDATE_ORIGIN: "https://untrusted.example.test",
    },
    updateOrigin: "https://updates.example.test",
    trustedKeys: { "test-2026": publicKey },
    trustedPublisherThumbprint: "A".repeat(40),
    platform: "win32",
    arch: "x64",
    fetchManifest: async () => manifest,
    fetchArtifact: async (url, options) => {
      assert.equal(url, manifest.artifactUrl);
      assert.equal(options.maxBytes, artifact.length);
      return Readable.from([artifact]);
    },
    checkAvailableSpace: async () => true,
    verifyAuthenticode: async (filePath, thumbprint) => {
      assert.equal(thumbprint, "A".repeat(40));
      assert.deepEqual(fs.readFileSync(filePath), artifact);
    },
  });

  assert.equal((await manager.check()).state, "UPDATE_AVAILABLE");
  assert.equal(manager.getStatus().manifest, undefined);
  assert.equal(manager.getStatus().stagedPath, undefined);
  const staged = await manager.stage();
  assert.equal(staged.state, "STAGED");
  assert.equal(staged.availableVersion, "1.2.0");
  assert.equal("stagedPath" in staged, false);
  assert.equal("manifest" in staged, false);
  assert.equal((await manager.check()).state, "STAGED");
  assert.equal(fs.readFileSync(path.join(customerData, "customer.db"), "utf8"), "preserve");
});

test("update operations cannot run concurrently and origin ignores process environment", async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-concurrent-"));
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey);
  let releaseManifest;
  let markManifestEntered;
  const manifestEntered = new Promise((resolve) => { markManifestEntered = resolve; });
  const manager = createUpdateManager({
    app: { getPath: (name) => path.join(root, name) },
    currentVersion: "1.1.0",
    env: { AEROGUARD_UPDATE_ORIGIN: "https://attacker.example.test" },
    updateOrigin: "https://updates.example.test",
    trustedKeys: { "test-2026": publicKey },
    platform: "win32",
    arch: "x64",
    fetchManifest: async (origin) => {
      assert.equal(origin, "https://updates.example.test");
      markManifestEntered();
      return new Promise((resolve) => { releaseManifest = () => resolve(manifest); });
    },
  });
  const firstCheck = manager.check();
  await manifestEntered;
  await assert.rejects(manager.check(), /already running/);
  releaseManifest();
  assert.equal((await firstCheck).state, "UPDATE_AVAILABLE");
  fs.rmSync(root, { recursive: true, force: true });
});

test("size/hash and publisher failures discard partial artifacts", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-fail-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const bytes = Buffer.from("not the signed bytes");
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey, {
    artifactSha256: "b".repeat(64),
    artifactSize: bytes.length,
  });
  const manager = createUpdateManager({
    app: { getPath: (name) => name === "temp" ? path.join(root, "temp") : path.join(root, "appData") },
    currentVersion: "1.1.0",
    env: {},
    updateOrigin: "https://updates.example.test",
    trustedKeys: { "test-2026": publicKey },
    platform: "win32",
    arch: "x64",
    fetchManifest: async () => manifest,
    fetchArtifact: async () => Readable.from([bytes]),
    checkAvailableSpace: async () => true,
    verifyAuthenticode: async () => assert.fail("Must not verify a mismatched hash"),
  });
  await manager.check();
  await assert.rejects(manager.stage(), /does not match the signed artifact/);
  const staging = path.join(root, "temp", "AeroGuard", "updates");
  assert.deepEqual(fs.existsSync(staging) ? fs.readdirSync(staging) : [], []);
  assert.equal(manager.getStatus().state, "FAILED");
});

test("publisher failure and insufficient disk space do not stage an artifact", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-publisher-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const artifact = Buffer.from("installer");
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey, {
    artifactSha256: crypto.createHash("sha256").update(artifact).digest("hex"),
    artifactSize: artifact.length,
  });
  const createManager = ({ enoughSpace, verifyAuthenticode }) => createUpdateManager({
    app: { getPath: (name) => path.join(root, name) },
    currentVersion: "1.1.0",
    env: {},
    updateOrigin: "https://updates.example.test",
    trustedKeys: { "test-2026": publicKey },
    platform: "win32",
    arch: "x64",
    fetchManifest: async () => manifest,
    fetchArtifact: async () => Readable.from([artifact]),
    checkAvailableSpace: async () => enoughSpace,
    verifyAuthenticode,
  });
  const noSpace = createManager({ enoughSpace: false, verifyAuthenticode: async () => {} });
  await noSpace.check();
  await assert.rejects(noSpace.stage(), /Insufficient disk space/);
  assert.equal(noSpace.getStatus().state, "FAILED");

  const badPublisher = createManager({
    enoughSpace: true,
    verifyAuthenticode: async () => { throw new Error("publisher rejected"); },
  });
  await badPublisher.check();
  await assert.rejects(badPublisher.stage(), /publisher rejected/);
  assert.deepEqual(fs.readdirSync(path.join(root, "temp", "AeroGuard", "updates")), []);
});

test("short downloads are rejected and temporary files are removed", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-short-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const artifact = Buffer.from("short");
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey, {
    artifactSha256: crypto.createHash("sha256").update(artifact).digest("hex"),
    artifactSize: artifact.length + 2,
  });
  const manager = createUpdateManager({
    app: { getPath: (name) => path.join(root, name) },
    currentVersion: "1.1.0",
    env: {},
    updateOrigin: "https://updates.example.test",
    trustedKeys: { "test-2026": publicKey },
    platform: "win32",
    arch: "x64",
    fetchManifest: async () => manifest,
    fetchArtifact: async () => Readable.from([artifact]),
    checkAvailableSpace: async () => true,
    verifyAuthenticode: async () => assert.fail("Must not verify incomplete download"),
  });
  await manager.check();
  await assert.rejects(manager.stage(), /size does not match/);
  assert.deepEqual(fs.readdirSync(path.join(root, "temp", "AeroGuard", "updates")), []);
});

test("installation uses an interactive rollback helper and preserves customer data", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-install-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const installRoot = path.join(root, "install");
  const customerData = path.join(root, "customer-data");
  fs.mkdirSync(installRoot);
  fs.mkdirSync(customerData);
  fs.writeFileSync(path.join(installRoot, "AeroGuard.exe"), "existing app");
  fs.writeFileSync(path.join(customerData, "customer.db"), "preserve");
  const artifact = Buffer.from("signed installer fixture");
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey, {
    artifactSha256: crypto.createHash("sha256").update(artifact).digest("hex"),
    artifactSize: artifact.length,
  });
  let quitCalled = false;
  const manager = createUpdateManager({
    app: {
      getPath: (name) => ({
        temp: path.join(root, "temp"),
        appData: path.join(root, "appData"),
        userData: customerData,
        exe: path.join(installRoot, "AeroGuard.exe"),
      })[name],
      quit: () => { quitCalled = true; },
    },
    currentVersion: "1.1.0",
    env: {},
    updateOrigin: "https://updates.example.test",
    trustedKeys: { "test-2026": publicKey },
    trustedPublisherThumbprint: "A".repeat(40),
    platform: "win32",
    arch: "x64",
    fetchManifest: async () => manifest,
    fetchArtifact: async () => Readable.from([artifact]),
    checkAvailableSpace: async () => true,
    verifyAuthenticode: async () => {},
    launchInstaller: async ({ scriptPath, installerPath }) => {
      const script = fs.readFileSync(scriptPath, "utf8");
      assert.equal(path.basename(installerPath), "AeroGuard-1.2.0-Setup.exe");
      assert.match(script, /Copy-Item -LiteralPath \$installRoot/);
      assert.match(script, /Start-Process -FilePath \$installerPath -Wait -PassThru/);
      assert.match(script, /StartsWith\(\$installPrefix/);
      assert.match(script, /Restore-Previous/);
      assert.doesNotMatch(script, /\/S(?:\s|')/);
    },
  });
  await manager.check();
  await manager.stage();
  assert.equal(manager.getStatus().installationBlocked, false);
  assert.equal((await manager.install()).state, "INSTALLING");
  assert.equal(quitCalled, true);
  assert.equal(fs.readFileSync(path.join(customerData, "customer.db"), "utf8"), "preserve");
});

test("installation is blocked until a publisher-verified update is staged", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-install-blocked-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const manager = createUpdateManager({
    app: { getPath: (name) => name === "temp" ? root : path.join(root, "appData") },
    currentVersion: "1.0.0",
    env: {},
  });
  await assert.rejects(manager.install(), /publisher-verified staged update/);
  assert.equal(manager.getStatus().installationBlocked, true);
});

test("a retracted release cannot be installed after staging", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-update-retracted-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const artifact = Buffer.from("signed installer fixture");
  const { publicKey, privateKey } = crypto.generateKeyPairSync("ed25519");
  const manifest = signedManifest(privateKey, {
    artifactSha256: crypto.createHash("sha256").update(artifact).digest("hex"),
    artifactSize: artifact.length,
  });
  const policy = {
    distributionEnabled: true,
    mandatory: false,
    autoDownload: true,
    minimumSupportedVersion: null,
    checkIntervalSeconds: 21600,
  };
  let release = manifest;
  const manager = createUpdateManager({
    app: { getPath: (name) => path.join(root, name) },
    currentVersion: "1.1.0",
    updateOrigin: "https://central.example.test",
    trustedArtifactOrigins: ["https://updates.example.test"],
    trustedKeys: { "test-2026": publicKey },
    trustedPublisherThumbprint: "A".repeat(40),
    platform: "win32",
    arch: "x64",
    fetchManifest: async () => ({ release, policy }),
    fetchArtifact: async () => Readable.from([artifact]),
    checkAvailableSpace: async () => true,
    verifyAuthenticode: async () => {},
  });
  await manager.check();
  await manager.stage();
  release = null;
  await assert.rejects(manager.install(), /no longer the active Central release/);
  assert.equal(manager.getStatus().error, "UPDATE_RELEASE_WITHDRAWN");
  assert.equal(manager.getStatus().state, "FAILED");
});

test("HTTPS redirects are rejected rather than followed", async () => {
  const originalGet = https.get;
  https.get = (_url, _options, callback) => {
    const request = new EventEmitter();
    request.destroy = () => request.emit("close");
    queueMicrotask(() => {
      const response = new Readable({ read() {} });
      response.statusCode = 302;
      response.resume = () => {};
      callback(response);
    });
    return request;
  };
  try {
    await assert.rejects(
      requestStream("https://updates.example.test/installer.exe", { maxBytes: 100 }),
      /HTTP 302/,
    );
  } finally {
    https.get = originalGet;
  }
});
