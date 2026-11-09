"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

function base64url(value) {
  return Buffer.from(value)
    .toString("base64")
    .replace(/=/g, "")
    .replace(/\+/g, "-")
    .replace(/\//g, "_");
}

function jwkThumbprint(jwk) {
  const canonical = JSON.stringify({
    crv: jwk.crv,
    kty: jwk.kty,
    x: jwk.x,
    y: jwk.y,
  });
  return base64url(crypto.createHash("sha256").update(canonical).digest());
}

function getOrCreateDeviceIdentity({
  safeStorage,
  userDataPath,
  fsApi = fs,
  cryptoApi = crypto,
}) {
  if (!safeStorage || !safeStorage.isEncryptionAvailable()) {
    throw new Error("OS-backed encryption is unavailable.");
  }
  const keyPath = path.join(userDataPath, "desktop-device-key.bin");
  const initializedPath = path.join(userDataPath, "desktop-device-key.initialized");
  let privateKey;
  if (fsApi.existsSync(keyPath)) {
    try {
      const encrypted = fsApi.readFileSync(keyPath);
      privateKey = safeStorage.decryptString(encrypted);
    } catch (error) {
      throw new Error("Stored device key cannot be decrypted; explicit recovery is required.", {
        cause: error,
      });
    }
  } else {
    if (fsApi.existsSync(initializedPath)) {
      throw new Error("Stored device key is missing; explicit recovery is required.");
    }
    const pair = cryptoApi.generateKeyPairSync("ec", {
      namedCurve: "prime256v1",
      privateKeyEncoding: { type: "pkcs8", format: "pem" },
      publicKeyEncoding: { type: "spki", format: "pem" },
    });
    const encrypted = safeStorage.encryptString(pair.privateKey);
    fsApi.writeFileSync(keyPath, encrypted, { flag: "wx", mode: 0o600 });
    fsApi.writeFileSync(initializedPath, "initialized", { flag: "wx", mode: 0o600 });
    privateKey = pair.privateKey;
  }
  const privateKeyObject = cryptoApi.createPrivateKey(privateKey);
  const publicJwk = cryptoApi.createPublicKey(privateKeyObject).export({ format: "jwk" });
  if (
    publicJwk.kty !== "EC" ||
    publicJwk.crv !== "P-256" ||
    typeof publicJwk.x !== "string" ||
    typeof publicJwk.y !== "string" ||
    Object.hasOwn(publicJwk, "d")
  ) {
    throw new Error("Stored device key is not a valid public P-256 identity.");
  }
  const publicOnlyJwk = {
    kty: "EC",
    crv: "P-256",
    x: publicJwk.x,
    y: publicJwk.y,
  };
  return {
    privateKey,
    publicJwk: publicOnlyJwk,
    thumbprint: jwkThumbprint(publicOnlyJwk),
  };
}

module.exports = {
  getOrCreateDeviceIdentity,
  jwkThumbprint,
};
