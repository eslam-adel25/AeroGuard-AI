"use strict";

const fs = require("node:fs");
const path = require("node:path");

function createSecureStore({
  safeStorage,
  userDataPath,
  fileName = "desktop-auth.bin",
  fsApi = fs,
}) {
  if (path.basename(fileName) !== fileName) {
    throw new Error("Secure storage file name must not contain a path.");
  }
  const storePath = path.join(userDataPath, fileName);

  function read() {
    if (!safeStorage || !safeStorage.isEncryptionAvailable()) {
      throw new Error("OS-backed encryption is unavailable.");
    }
    if (!fsApi.existsSync(storePath)) return null;
    try {
      const encrypted = fsApi.readFileSync(storePath);
      const parsed = JSON.parse(safeStorage.decryptString(encrypted));
      if (!parsed || typeof parsed !== "object") {
        throw new Error("Stored credentials have an invalid format.");
      }
      return parsed;
    } catch (error) {
      throw new Error("Stored Desktop credentials cannot be decrypted.", {
        cause: error,
      });
    }
  }

  function write(value) {
    if (!safeStorage || !safeStorage.isEncryptionAvailable()) {
      throw new Error("OS-backed encryption is unavailable.");
    }
    const encrypted = safeStorage.encryptString(JSON.stringify(value));
    const temporaryPath = `${storePath}.${process.pid}.tmp`;
    try {
      fsApi.writeFileSync(temporaryPath, encrypted, { flag: "wx", mode: 0o600 });
      fsApi.renameSync(temporaryPath, storePath);
    } catch (error) {
      try {
        fsApi.unlinkSync(temporaryPath);
      } catch {
        // Preserve the original storage error.
      }
      throw new Error("Could not persist protected Desktop credentials.", {
        cause: error,
      });
    }
  }

  function clear() {
    if (fsApi.existsSync(storePath)) fsApi.unlinkSync(storePath);
  }

  return { read, write, clear };
}

module.exports = { createSecureStore };
