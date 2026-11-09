"use strict";

const http = require("node:http");
const crypto = require("node:crypto");

function equalState(expected, actual) {
  const expectedBytes = Buffer.from(expected || "", "utf8");
  const actualBytes = Buffer.from(actual || "", "utf8");
  return (
    expectedBytes.length === actualBytes.length &&
    crypto.timingSafeEqual(expectedBytes, actualBytes)
  );
}

function waitForAuthorizationCallback({
  expectedState,
  expectedIssuer,
  openExternal,
  timeoutMs = 180_000,
  createServer = http.createServer,
}) {
  return new Promise((resolve, reject) => {
    let settled = false;
    let timeout;
    let redirectUri;
    const finish = (error, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      server.close(() => {
        if (error) reject(error);
        else resolve(value);
      });
    };
    const server = createServer((request, response) => {
      const remote = request.socket.remoteAddress;
      if (!["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(remote)) {
        response.writeHead(403).end("Loopback access required.");
        finish(new Error("OAuth callback was not received over loopback."));
        return;
      }
      let callbackUrl;
      try {
        callbackUrl = new URL(request.url || "/", "http://127.0.0.1");
      } catch {
        response.writeHead(400).end("Invalid callback.");
        finish(new Error("OAuth callback URI is invalid."));
        return;
      }
      if (
        request.method !== "GET" ||
        callbackUrl.pathname !== "/oauth/callback" ||
        callbackUrl.hash ||
        callbackUrl.username ||
        callbackUrl.password
      ) {
        response.writeHead(404).end("Not found.");
        return;
      }
      const stateValues = callbackUrl.searchParams.getAll("state");
      const issuerValues = callbackUrl.searchParams.getAll("iss");
      const codeValues = callbackUrl.searchParams.getAll("code");
      const errorValues = callbackUrl.searchParams.getAll("error");
      const allowedParameters = new Set(["state", "iss", "code", "error", "error_description"]);
      if (
        [...callbackUrl.searchParams.keys()].some((key) => !allowedParameters.has(key)) ||
        stateValues.length !== 1 ||
        issuerValues.length !== 1 ||
        codeValues.length > 1 ||
        errorValues.length > 1
      ) {
        response.writeHead(400).end("Invalid callback parameters.");
        finish(new Error("OAuth callback parameters are invalid."));
        return;
      }
      const state = stateValues[0];
      const issuer = issuerValues[0];
      const code = codeValues[0];
      const oauthError = errorValues[0];
      if (!equalState(expectedState, state)) {
        response.writeHead(400).end("Authorization state did not match.");
        finish(new Error("OAuth state validation failed."));
        return;
      }
      if (issuer !== expectedIssuer) {
        response.writeHead(400).end("Authorization issuer did not match.");
        finish(new Error("OAuth issuer validation failed."));
        return;
      }
      if (oauthError || !code || code.length < 20 || code.length > 512) {
        response.writeHead(400).end("Authorization was not completed.");
        finish(new Error("Central authorization was not completed."));
        return;
      }
      response
        .writeHead(200, {
          "content-type": "text/plain; charset=utf-8",
          "cache-control": "no-store",
          "referrer-policy": "no-referrer",
        })
        .end("AeroGuard account authorization received. You may close this window.");
      finish(null, { code, state, issuer, redirectUri });
    });

    server.once("error", (error) => finish(error));
    server.listen(0, "127.0.0.1", async () => {
      const address = server.address();
      if (!address || typeof address === "string") {
        finish(new Error("Could not start the OAuth loopback callback."));
        return;
      }
      redirectUri = `http://127.0.0.1:${address.port}/oauth/callback`;
      timeout = setTimeout(
        () => finish(new Error("OAuth authorization timed out.")),
        timeoutMs,
      );
      timeout.unref?.();
      try {
        await openExternal(redirectUri);
      } catch (error) {
        finish(new Error("Could not open Central authorization in the browser.", {
          cause: error,
        }));
      }
    });
  });
}

module.exports = {
  equalState,
  waitForAuthorizationCallback,
};
