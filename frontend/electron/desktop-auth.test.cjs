"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const {
  getOrCreateDeviceIdentity,
  jwkThumbprint,
} = require("./device-identity.cjs");
const {
  createDpopProof,
  createPkceTransaction,
  normalizedUrl,
} = require("./dpop.cjs");
const { waitForAuthorizationCallback } = require("./oauth-callback.cjs");
const { createSecureStore } = require("./secure-store.cjs");

function makeTempDirectory() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-desktop-auth-"));
}

function makeSafeStorage() {
  return {
    isEncryptionAvailable: () => true,
    encryptString: (value) =>
      Buffer.from(`encrypted:${Buffer.from(value, "utf8").toString("base64")}`, "utf8"),
    decryptString: (value) => {
      const text = value.toString("utf8");
      if (!text.startsWith("encrypted:")) throw new Error("invalid ciphertext");
      return Buffer.from(text.slice("encrypted:".length), "base64").toString("utf8");
    },
  };
}

test("device identity is generated once and only its public JWK is exposed", () => {
  const directory = makeTempDirectory();
  try {
    const safeStorage = makeSafeStorage();
    const first = getOrCreateDeviceIdentity({
      safeStorage,
      userDataPath: directory,
    });
    const second = getOrCreateDeviceIdentity({
      safeStorage,
      userDataPath: directory,
    });
    assert.equal(first.privateKey, second.privateKey);
    assert.deepEqual(Object.keys(first.publicJwk).sort(), ["crv", "kty", "x", "y"]);
    assert.equal(first.publicJwk.kty, "EC");
    assert.equal(first.publicJwk.crv, "P-256");
    assert.equal(first.thumbprint, jwkThumbprint(first.publicJwk));
    assert.equal(
      fs.readFileSync(path.join(directory, "desktop-device-key.bin"), "utf8").includes(first.privateKey),
      false,
    );
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("a missing previously initialized device key fails closed", () => {
  const directory = makeTempDirectory();
  try {
    const safeStorage = makeSafeStorage();
    getOrCreateDeviceIdentity({ safeStorage, userDataPath: directory });
    fs.unlinkSync(path.join(directory, "desktop-device-key.bin"));
    assert.throws(
      () => getOrCreateDeviceIdentity({ safeStorage, userDataPath: directory }),
      /missing; explicit recovery is required/,
    );
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("credential store encrypts, replaces, reads, and clears stored values", () => {
  const directory = makeTempDirectory();
  try {
    const safeStorage = makeSafeStorage();
    const store = createSecureStore({ safeStorage, userDataPath: directory });
    store.write({ refresh_token: "first-secret" });
    store.write({ refresh_token: "second-secret" });
    assert.deepEqual(store.read(), { refresh_token: "second-secret" });
    assert.equal(
      fs.readFileSync(path.join(directory, "desktop-auth.bin"), "utf8").includes("second-secret"),
      false,
    );
    store.clear();
    assert.equal(store.read(), null);
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

test("PKCE transaction uses S256 and DPoP proof binds method, URL, and token", () => {
  const transaction = createPkceTransaction();
  assert.match(transaction.state, /^[A-Za-z0-9_-]{43}$/);
  assert.equal(transaction.challenge.length, 43);
  assert.equal(transaction.method, "S256");
  assert.equal(
    crypto
      .createHash("sha256")
      .update(transaction.verifier, "ascii")
      .digest("base64url"),
    transaction.challenge,
  );

  const pair = crypto.generateKeyPairSync("ec", {
    namedCurve: "prime256v1",
    privateKeyEncoding: { type: "pkcs8", format: "pem" },
    publicKeyEncoding: { type: "spki", format: "pem" },
  });
  const jwk = crypto.createPublicKey(pair.publicKey).export({ format: "jwk" });
  const publicJwk = { kty: jwk.kty, crv: jwk.crv, x: jwk.x, y: jwk.y };
  const proof = createDpopProof({
    privateKey: pair.privateKey,
    publicJwk,
    method: "post",
    url: "https://central.example.test/api/v1/oauth/token?ignored=1",
    accessToken: "access-token",
    now: 1_700_000_000_000,
    jti: "proof-identifier-123",
  });
  const [protectedSegment, payloadSegment, signatureSegment] = proof.split(".");
  const header = JSON.parse(Buffer.from(protectedSegment, "base64url").toString("utf8"));
  const payload = JSON.parse(Buffer.from(payloadSegment, "base64url").toString("utf8"));
  assert.equal(header.typ, "dpop+jwt");
  assert.equal(header.alg, "ES256");
  assert.equal(payload.htm, "POST");
  assert.equal(payload.htu, "https://central.example.test/api/v1/oauth/token");
  assert.equal(payload.ath, crypto.createHash("sha256").update("access-token").digest("base64url"));
  assert.equal(
    crypto.verify(
      "sha256",
      Buffer.from(`${protectedSegment}.${payloadSegment}`, "ascii"),
      { key: pair.publicKey, dsaEncoding: "ieee-p1363" },
      Buffer.from(signatureSegment, "base64url"),
    ),
    true,
  );
  assert.equal(
    normalizedUrl("https://central.example.test/path?a=1#fragment"),
    "https://central.example.test/path",
  );
});

test("loopback callback accepts only the expected state and issuer", async () => {
  const result = await waitForAuthorizationCallback({
    expectedState: "state-012345678901234567890123456789012345",
    expectedIssuer: "https://central.example.test",
    timeoutMs: 5000,
    openExternal: (redirectUri) =>
      new Promise((resolve, reject) => {
        const callback = new URL(redirectUri);
        callback.searchParams.set("code", "one-time-authorization-code-123456");
        callback.searchParams.set(
          "state",
          "state-012345678901234567890123456789012345",
        );
        callback.searchParams.set("iss", "https://central.example.test");
        const request = http.get(callback, { headers: { connection: "close" } }, (response) => {
          response.resume();
          response.on("end", () => resolve());
        });
        request.on("error", reject);
      }),
  });
  assert.equal(result.code, "one-time-authorization-code-123456");
  assert.equal(result.issuer, "https://central.example.test");
  assert.match(result.redirectUri, /^http:\/\/127\.0\.0\.1:\d+\/oauth\/callback$/);
});

test("loopback callback rejects a mismatched state", async () => {
  await assert.rejects(
    waitForAuthorizationCallback({
      expectedState: "expected-state-012345678901234567890123456789",
      expectedIssuer: "https://central.example.test",
      timeoutMs: 5000,
      openExternal: (redirectUri) =>
        new Promise((resolve, reject) => {
          const callback = new URL(redirectUri);
          callback.searchParams.set("code", "one-time-authorization-code-123456");
          callback.searchParams.set("state", "wrong-state-012345678901234567890123456789");
          callback.searchParams.set("iss", "https://central.example.test");
          const request = http.get(callback, { headers: { connection: "close" } }, (response) => {
            response.resume();
            response.on("end", () => resolve());
          });
          request.on("error", reject);
        }),
    }),
    /state validation failed/,
  );
});
