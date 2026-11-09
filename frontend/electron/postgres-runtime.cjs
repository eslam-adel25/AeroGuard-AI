"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");

const REQUIRED_TOOLS = [
  "postgres",
  "initdb",
  "pg_ctl",
  "pg_dump",
  "pg_restore",
  "psql",
  "createdb",
  "createuser",
];
const PE_MACHINE_AMD64 = 0x8664;

function fail(code, message) {
  const error = new Error(message);
  error.code = code;
  throw error;
}

function readPeArchitecture(binaryPath, fsApi = fs) {
  const descriptor = fsApi.openSync(binaryPath, "r");
  try {
    const header = Buffer.alloc(64);
    if (fsApi.readSync(descriptor, header, 0, header.length, 0) !== header.length) {
      fail("postgres_pe_invalid", "PostgreSQL executable has an invalid PE header.");
    }
    if (header.toString("ascii", 0, 2) !== "MZ") {
      fail("postgres_pe_invalid", "PostgreSQL executable is not a Windows PE binary.");
    }
    const peOffset = header.readUInt32LE(0x3c);
    const peHeader = Buffer.alloc(6);
    if (
      peOffset < 64 ||
      fsApi.readSync(descriptor, peHeader, 0, peHeader.length, peOffset) !== peHeader.length ||
      peHeader.toString("ascii", 0, 4) !== "PE\u0000\u0000"
    ) {
      fail("postgres_pe_invalid", "PostgreSQL executable has an invalid PE header.");
    }
    return peHeader.readUInt16LE(4) === PE_MACHINE_AMD64 ? "x64" : "unsupported";
  } finally {
    fsApi.closeSync(descriptor);
  }
}

function loadPinnedManifest(manifestPath, expectedSha256, fsApi = fs) {
  if (!/^[a-f0-9]{64}$/.test(expectedSha256 || "")) {
    fail(
      "postgres_manifest_unpinned",
      "The packaged PostgreSQL manifest has no trusted SHA-256 pin."
    );
  }
  let bytes;
  try {
    bytes = fsApi.readFileSync(manifestPath);
  } catch (error) {
    fail("postgres_manifest_missing", "The approved PostgreSQL manifest is unavailable.");
  }
  const actualHash = crypto.createHash("sha256").update(bytes).digest("hex");
  if (actualHash !== expectedSha256) {
    fail("postgres_manifest_hash_mismatch", "The PostgreSQL manifest hash is invalid.");
  }
  let manifest;
  try {
    manifest = JSON.parse(bytes.toString("utf8"));
  } catch {
    fail("postgres_manifest_invalid", "The PostgreSQL manifest is not valid JSON.");
  }
  return manifest;
}

function validateManifest(manifest, expectedVersion) {
  if (
    !manifest ||
    manifest.formatVersion !== 1 ||
    manifest.architecture !== "x64" ||
    typeof expectedVersion !== "string" ||
    !/^\d+\.\d+$/.test(expectedVersion) ||
    manifest.version !== expectedVersion ||
    !manifest.tools ||
    typeof manifest.tools !== "object"
  ) {
    fail("postgres_manifest_invalid", "The PostgreSQL runtime manifest is invalid.");
  }
  for (const tool of REQUIRED_TOOLS) {
    const entry = manifest.tools[tool];
    if (
      !entry ||
      entry.file !== `${tool}.exe` ||
      !/^[a-f0-9]{64}$/.test(entry.sha256 || "")
    ) {
      fail(
        "postgres_manifest_tool_invalid",
        `The approved PostgreSQL manifest is missing a valid ${tool}.exe entry.`
      );
    }
  }
}

function verifyPostgresRuntime({
  runtimeRoot,
  manifest,
  expectedVersion,
  fsApi = fs,
  runVersion = (executable) =>
    execFileSync(executable, ["--version"], {
      encoding: "utf8",
      windowsHide: true,
      timeout: 5000,
    }),
}) {
  validateManifest(manifest, expectedVersion);
  const root = path.resolve(runtimeRoot);
  const verified = {};
  for (const tool of REQUIRED_TOOLS) {
    const entry = manifest.tools[tool];
    const executable = path.resolve(root, entry.file);
    if (path.dirname(executable) !== root) {
      fail("postgres_tool_path_invalid", "PostgreSQL tool path escaped its runtime root.");
    }
    let details;
    try {
      details = fsApi.lstatSync(executable);
    } catch {
      fail("postgres_tool_missing", `The approved PostgreSQL tool ${entry.file} is missing.`);
    }
    if (!details.isFile() || details.isSymbolicLink()) {
      fail("postgres_tool_path_invalid", `The PostgreSQL tool ${entry.file} is not a regular file.`);
    }
    const actualHash = crypto
      .createHash("sha256")
      .update(fsApi.readFileSync(executable))
      .digest("hex");
    if (actualHash !== entry.sha256) {
      fail("postgres_tool_hash_mismatch", `The PostgreSQL tool ${entry.file} failed integrity validation.`);
    }
    if (readPeArchitecture(executable, fsApi) !== "x64") {
      fail("postgres_tool_architecture_unsupported", `The PostgreSQL tool ${entry.file} is not Windows x64.`);
    }
    let versionOutput;
    try {
      versionOutput = runVersion(executable);
    } catch {
      fail("postgres_tool_version_unavailable", `The PostgreSQL tool ${entry.file} could not report its version.`);
    }
    const match = /(?:PostgreSQL\)\s*|PostgreSQL\s+)(\d+\.\d+)/i.exec(versionOutput);
    if (!match || match[1] !== expectedVersion) {
      fail("postgres_tool_version_mismatch", `The PostgreSQL tool ${entry.file} has an unexpected version.`);
    }
    verified[tool] = executable;
  }
  return Object.freeze(verified);
}

module.exports = {
  REQUIRED_TOOLS,
  loadPinnedManifest,
  readPeArchitecture,
  validateManifest,
  verifyPostgresRuntime,
};
