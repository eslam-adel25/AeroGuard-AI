"use strict";

const crypto = require("node:crypto");

function base64url(value) {
  return Buffer.from(value)
    .toString("base64")
    .replace(/=/g, "")
    .replace(/\+/g, "-")
    .replace(/\//g, "_");
}

function normalizedUrl(value) {
  const url = new URL(value);
  url.search = "";
  url.hash = "";
  return url.toString();
}

function createDpopProof({
  privateKey,
  publicJwk,
  method,
  url,
  accessToken,
  now = Date.now(),
  jti = crypto.randomUUID(),
}) {
  const header = {
    typ: "dpop+jwt",
    alg: "ES256",
    jwk: publicJwk,
  };
  const payload = {
    jti,
    htm: method.toUpperCase(),
    htu: normalizedUrl(url),
    iat: Math.floor(now / 1000),
  };
  if (accessToken) {
    payload.ath = base64url(
      crypto.createHash("sha256").update(accessToken, "ascii").digest(),
    );
  }
  const protectedSegment = base64url(JSON.stringify(header));
  const payloadSegment = base64url(JSON.stringify(payload));
  const signingInput = `${protectedSegment}.${payloadSegment}`;
  const signature = crypto.sign("sha256", Buffer.from(signingInput, "ascii"), {
    key: privateKey,
    dsaEncoding: "ieee-p1363",
  });
  return `${signingInput}.${base64url(signature)}`;
}

function createPkceTransaction() {
  const state = base64url(crypto.randomBytes(32));
  const verifier = base64url(crypto.randomBytes(48));
  const challenge = base64url(
    crypto.createHash("sha256").update(verifier, "ascii").digest(),
  );
  return { state, verifier, challenge, method: "S256" };
}

module.exports = {
  createDpopProof,
  createPkceTransaction,
  normalizedUrl,
};
