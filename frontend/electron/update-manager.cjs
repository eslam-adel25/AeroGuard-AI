"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const fsp = fs.promises;
const https = require("node:https");
const path = require("node:path");
const { pipeline } = require("node:stream/promises");
const { Transform } = require("node:stream");
const { spawn } = require("node:child_process");
const { once } = require("node:events");

const UPDATE_SCHEMA_VERSION = 1;
const PRODUCT_ID = "com.aeroguard.ai.desktop";
const MAX_MANIFEST_BYTES = 1024 * 1024;
const MAX_ARTIFACT_BYTES = 1024 * 1024 * 1024;
const STATES = Object.freeze([
  "IDLE", "CHECKING", "UP_TO_DATE", "UPDATE_AVAILABLE", "DOWNLOADING", "VERIFYING",
  "STAGED", "INSTALLING", "RESTARTING", "HEALTH_CHECK", "COMPLETED",
  "ROLLING_BACK", "ROLLED_BACK", "FAILED",
]);

function canonicalize(value) {
  if (Array.isArray(value)) return `[${value.map(canonicalize).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value).sort().map((key) =>
      `${JSON.stringify(key)}:${canonicalize(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function parseVersion(value) {
  const match = typeof value === "string" &&
    /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$/.exec(value);
  if (!match) {
    throw new Error("Application versions must use semantic versioning.");
  }
  const prerelease = match[4]
    ? match[4].split(".").map((part) => {
      if (/^\d+$/.test(part) && part.length > 1 && part[0] === "0") {
        throw new Error("Numeric semantic version prerelease identifiers cannot have leading zeroes.");
      }
      return /^\d+$/.test(part) ? Number(part) : part;
    })
    : null;
  return { core: match.slice(1, 4).map(Number), prerelease };
}

function compareVersions(left, right) {
  const a = parseVersion(left);
  const b = parseVersion(right);
  for (let index = 0; index < 3; index += 1) {
    if (a.core[index] !== b.core[index]) return a.core[index] > b.core[index] ? 1 : -1;
  }
  if (a.prerelease === null || b.prerelease === null) {
    return a.prerelease === b.prerelease ? 0 : a.prerelease === null ? 1 : -1;
  }
  const length = Math.max(a.prerelease.length, b.prerelease.length);
  for (let index = 0; index < length; index += 1) {
    const av = a.prerelease[index];
    const bv = b.prerelease[index];
    if (av === undefined || bv === undefined) {
      return av === bv ? 0 : av === undefined ? -1 : 1;
    }
    if (av === bv) continue;
    if (typeof av === "number" && typeof bv === "string") return -1;
    if (typeof av === "string" && typeof bv === "number") return 1;
    return av > bv ? 1 : -1;
  }
  return 0;
}

function assertHttpsOrigin(value) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error("Update origin must be a valid HTTPS origin.");
  }
  if (url.protocol !== "https:" || url.username || url.password ||
      url.pathname !== "/" || url.search || url.hash) {
    throw new Error("Update origin must be a valid HTTPS origin.");
  }
  return url.origin;
}

function validateManifest(manifest, {
  currentVersion,
  platform = process.platform,
  arch = process.arch,
  productId = PRODUCT_ID,
  channel = "stable",
  trustedOrigin,
  trustedArtifactOrigins = [],
  trustedKeys,
  now = Date.now(),
} = {}) {
  if (!manifest || typeof manifest !== "object" || Array.isArray(manifest)) {
    throw new Error("Update manifest must be an object.");
  }
  const signature = manifest.signature;
  if (!signature || typeof signature !== "object" ||
      signature.algorithm !== "Ed25519" ||
      typeof signature.value !== "string" ||
      typeof signature.keyId !== "string") {
    throw new Error("Update manifest signature metadata is invalid.");
  }
  const key = Object.hasOwn(trustedKeys || {}, signature.keyId)
    ? trustedKeys[signature.keyId]
    : null;
  if (!key) throw new Error("Update manifest signing key is not trusted.");
  const signedManifest = { ...manifest };
  delete signedManifest.signature;
  let signatureBytes;
  try {
    signatureBytes = Buffer.from(signature.value, "base64");
  } catch {
    throw new Error("Update manifest signature encoding is invalid.");
  }
  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(signature.value) ||
      signatureBytes.toString("base64") !== signature.value ||
      signatureBytes.length !== 64 || !crypto.verify(
    null,
    Buffer.from(canonicalize(signedManifest)),
    key,
    signatureBytes,
  )) {
    throw new Error("Update manifest signature verification failed.");
  }
  if (Object.keys(signature).some((field) =>
    !["algorithm", "value", "keyId"].includes(field))) {
    throw new Error("Update manifest signature contains unsupported fields.");
  }

  const allowedFields = new Set([
    "schemaVersion", "productId", "platform", "architecture", "version",
    "minimumSupportedVersion", "channel", "releaseTimestamp", "expiresAt",
    "artifactUrl", "artifactSha256", "artifactSize",
    "minimumLocalRuntimeVersion", "minimumLocalSchemaVersion", "releaseNotes",
    "mandatory", "signature",
  ]);
  if (Object.keys(manifest).some((field) => !allowedFields.has(field))) {
    throw new Error("Update manifest contains unsupported fields.");
  }
  if (manifest.schemaVersion !== UPDATE_SCHEMA_VERSION) {
    throw new Error("Unsupported update manifest schema.");
  }
  if (!["stable", "beta", "internal"].includes(manifest.channel)) {
    throw new Error("Update manifest channel is unsupported.");
  }
  if (manifest.productId !== productId || manifest.platform !== platform ||
      manifest.architecture !== arch || manifest.channel !== channel) {
    throw new Error("Update manifest targets a different product or platform.");
  }
  if (typeof currentVersion !== "string" ||
      compareVersions(manifest.version, currentVersion) <= 0) {
    throw new Error("Downgrade or same-version updates are not permitted.");
  }
  if (typeof manifest.minimumSupportedVersion !== "string" ||
      compareVersions(manifest.version, manifest.minimumSupportedVersion) < 0) {
    throw new Error("The release is below the supported update floor.");
  }
  if (typeof manifest.minimumLocalRuntimeVersion !== "string" ||
      typeof manifest.minimumLocalSchemaVersion !== "string" ||
      !manifest.minimumLocalSchemaVersion.trim()) {
    throw new Error("Update manifest must declare Local runtime and schema compatibility.");
  }
  if (!Number.isSafeInteger(manifest.artifactSize) ||
      manifest.artifactSize < 1 || manifest.artifactSize > MAX_ARTIFACT_BYTES) {
    throw new Error("Update artifact size is invalid.");
  }
  if (!/^[a-f0-9]{64}$/i.test(manifest.artifactSha256)) {
    throw new Error("Update artifact hash is invalid.");
  }
  if (typeof manifest.artifactUrl !== "string") {
    throw new Error("Update artifact URL is invalid.");
  }
  const artifactUrl = new URL(manifest.artifactUrl);
  if (artifactUrl.protocol !== "https:" || artifactUrl.username ||
      artifactUrl.password || artifactUrl.hash) {
    throw new Error("Update artifacts must use HTTPS without credentials.");
  }
  const allowedArtifactOrigins = new Set([
    ...(trustedOrigin ? [trustedOrigin] : []),
    ...trustedArtifactOrigins,
  ]);
  if (allowedArtifactOrigins.size && !allowedArtifactOrigins.has(artifactUrl.origin)) {
    throw new Error("Update artifact origin is not trusted.");
  }
  if (!allowedArtifactOrigins.size) {
    throw new Error("Update artifact origin is not configured as trusted.");
  }
  const isoTimestamp = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$/;
  if (typeof manifest.releaseTimestamp !== "string" ||
      !isoTimestamp.test(manifest.releaseTimestamp) ||
      Number.isNaN(Date.parse(manifest.releaseTimestamp)) ||
      Date.parse(manifest.releaseTimestamp) > now) {
    throw new Error("Update release timestamp is invalid.");
  }
  if (typeof manifest.expiresAt !== "string" ||
      !isoTimestamp.test(manifest.expiresAt) ||
      Number.isNaN(Date.parse(manifest.expiresAt)) ||
      Date.parse(manifest.expiresAt) <= now ||
      Date.parse(manifest.expiresAt) <= Date.parse(manifest.releaseTimestamp)) {
    throw new Error("Update manifest has expired.");
  }
  if (manifest.releaseNotes !== undefined &&
      (typeof manifest.releaseNotes !== "string" ||
       Buffer.byteLength(manifest.releaseNotes, "utf8") > 4096)) {
    throw new Error("Update release notes are invalid.");
  }
  if (manifest.mandatory !== undefined && typeof manifest.mandatory !== "boolean") {
    throw new Error("Update mandatory policy is invalid.");
  }
  return { ...manifest, artifactUrl: artifactUrl.toString() };
}

function validatePolicy(policy) {
  if (!policy || typeof policy !== "object" || Array.isArray(policy) ||
      Object.keys(policy).length !== 5 ||
      Object.keys(policy).some((key) => ![
        "distributionEnabled",
        "mandatory",
        "autoDownload",
        "minimumSupportedVersion",
        "checkIntervalSeconds",
      ].includes(key)) ||
      typeof policy.distributionEnabled !== "boolean" ||
      typeof policy.mandatory !== "boolean" ||
      typeof policy.autoDownload !== "boolean" ||
      !Number.isInteger(policy.checkIntervalSeconds) ||
      policy.checkIntervalSeconds < 900 ||
      policy.checkIntervalSeconds > 604800) {
    throw new Error("Central update policy is invalid.");
  }
  if (policy.minimumSupportedVersion !== null) {
    parseVersion(policy.minimumSupportedVersion);
  }
  return policy;
}

function requestStream(url, { maxBytes, timeoutMs = 30000, signal } = {}) {
  const parsed = new URL(url);
  if (parsed.protocol !== "https:") {
    throw new Error("Update downloads require HTTPS.");
  }
  return new Promise((resolve, reject) => {
    const request = https.get(parsed, { timeout: timeoutMs, headers: {
      accept: "application/octet-stream",
    }}, (response) => {
      if (response.statusCode < 200 || response.statusCode >= 300) {
        response.resume();
        reject(new Error(`Update download failed with HTTP ${response.statusCode}.`));
        return;
      }
      const declaredLength = Number(response.headers["content-length"]);
      if (Number.isFinite(declaredLength) && declaredLength > maxBytes) {
        response.destroy();
        reject(new Error("Update response exceeds the declared size limit."));
        return;
      }
      let bytes = 0;
      response.on("data", (chunk) => {
        bytes += chunk.length;
        if (bytes > maxBytes) {
          response.destroy(new Error("Update artifact exceeds the declared size limit."));
        }
      });
      response.on("error", reject);
      resolve(response);
    });
    const abort = () => request.destroy(new Error("Update operation was cancelled."));
    signal?.addEventListener("abort", abort, { once: true });
    request.on("timeout", () => request.destroy(new Error("Update download timed out.")));
    request.on("error", reject);
    request.once("close", () => signal?.removeEventListener("abort", abort));
    if (signal?.aborted) abort();
  });
}

async function hashFile(filePath) {
  const hash = crypto.createHash("sha256");
  let size = 0;
  for await (const chunk of fs.createReadStream(filePath)) {
    size += chunk.length;
    hash.update(chunk);
  }
  return { size, sha256: hash.digest("hex") };
}

async function defaultVerifyAuthenticode(filePath, expectedPublisher) {
  if (process.platform !== "win32" || !/^[A-F0-9]{40}$/i.test(expectedPublisher)) {
    throw new Error("Authenticode verification is only available on Windows.");
  }
  const script = [
    "$s = Get-AuthenticodeSignature -LiteralPath $args[0]",
    "if ($s.Status -ne 'Valid' -or $null -eq $s.SignerCertificate) { exit 2 }",
    "if ($s.SignerCertificate.Thumbprint -ne $args[1]) { exit 3 }",
  ].join("; ");
  await new Promise((resolve, reject) => {
    const child = spawn("powershell.exe", [
      "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
      "-Command", script, filePath, expectedPublisher.toUpperCase(),
    ], { windowsHide: true, stdio: "ignore" });
    child.once("error", reject);
    child.once("close", (code) => code === 0
      ? resolve()
      : reject(new Error("Windows Authenticode publisher verification failed.")));
  });
}

function powershellArgument(value) {
  return Buffer.from(value, "utf8").toString("base64");
}

function rollbackInstallerScript({
  installRoot,
  backupRoot,
  installerPath,
  executablePath,
  markerPath,
  healthToken,
  expectedVersion,
}) {
  const encoded = {
    installRoot,
    backupRoot,
    installerPath,
    executablePath,
    markerPath,
    healthToken,
    expectedVersion,
  };
  const variableLines = Object.entries(encoded).map(([name, value]) =>
    `$${name} = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('${powershellArgument(value)}'))`,
  );
  return [
    "$ErrorActionPreference = 'Stop'",
    ...variableLines,
    "$installRoot = [IO.Path]::GetFullPath($installRoot)",
    "$backupRoot = [IO.Path]::GetFullPath($backupRoot)",
    "$executablePath = [IO.Path]::GetFullPath($executablePath)",
    "$systemRoot = [IO.Path]::GetFullPath($env:SystemRoot).TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar",
    "$installPrefix = $installRoot.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar",
    "if ([IO.Path]::GetPathRoot($installRoot) -eq $installRoot -or $installRoot.TrimEnd([IO.Path]::DirectorySeparatorChar).Equals($systemRoot.TrimEnd([IO.Path]::DirectorySeparatorChar), [StringComparison]::OrdinalIgnoreCase) -or $installRoot.StartsWith($systemRoot, [StringComparison]::OrdinalIgnoreCase)) { throw 'Unsafe installation path' }",
    "if (-not $executablePath.StartsWith($installPrefix, [StringComparison]::OrdinalIgnoreCase)) { throw 'Executable is outside installation path' }",
    "$partialBackupRoot = $backupRoot + '.partial'",
    "function Restore-Previous {",
    "  if (Test-Path -LiteralPath $backupRoot) {",
    "    if (Test-Path -LiteralPath $installRoot) { Remove-Item -LiteralPath $installRoot -Recurse -Force }",
    "    Move-Item -LiteralPath $backupRoot -Destination $installRoot",
    "  }",
    "  if (Test-Path -LiteralPath $executablePath) { Start-Process -FilePath $executablePath }",
    "}",
    "try {",
    "  Copy-Item -LiteralPath $installRoot -Destination $partialBackupRoot -Recurse",
    "  Move-Item -LiteralPath $partialBackupRoot -Destination $backupRoot",
    "  $installer = Start-Process -FilePath $installerPath -Wait -PassThru",
    "  if ($installer.ExitCode -ne 0) { Restore-Previous; exit 11 }",
    "  $process = Start-Process -FilePath $executablePath -ArgumentList @('--aeroguard-update-health=' + $healthToken + ':' + $expectedVersion) -PassThru",
    "  $deadline = [DateTime]::UtcNow.AddSeconds(120)",
    "  while ([DateTime]::UtcNow -lt $deadline -and -not (Test-Path -LiteralPath $markerPath)) {",
    "    if ($process.HasExited) { break }",
    "    Start-Sleep -Seconds 1",
    "  }",
    "  if ((Test-Path -LiteralPath $markerPath) -and (Get-Content -LiteralPath $markerPath -Raw) -eq $healthToken) {",
    "    Remove-Item -LiteralPath $markerPath -Force",
    "    Remove-Item -LiteralPath $backupRoot -Recurse -Force",
    "    exit 0",
    "  }",
    "  if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force }",
    "  Restore-Previous",
    "  exit 12",
    "} catch {",
    "  Restore-Previous",
    "  exit 13",
    "} finally {",
    "  if (Test-Path -LiteralPath $partialBackupRoot) { Remove-Item -LiteralPath $partialBackupRoot -Recurse -Force -ErrorAction SilentlyContinue }",
    "  Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue",
    "}",
  ].join("\r\n");
}

async function directorySize(directory) {
  let total = 0;
  for (const entry of await fsp.readdir(directory, { withFileTypes: true })) {
    const entryPath = path.join(directory, entry.name);
    if (entry.isFile()) {
      total += (await fsp.stat(entryPath)).size;
    } else if (entry.isDirectory()) {
      total += await directorySize(entryPath);
    }
  }
  return total;
}

function createUpdateManager({
  app,
  currentVersion,
  env = process.env,
  updateOrigin = null,
  trustedKeys = Object.freeze({}),
  trustedArtifactOrigins = Object.freeze([]),
  trustedPublisherThumbprint = null,
  channel = "stable",
  platform = process.platform,
  arch = process.arch,
  verifyAuthenticode = defaultVerifyAuthenticode,
  fetchManifest = null,
  fetchArtifact = requestStream,
  launchInstaller = null,
  onProgress = () => {},
  checkAvailableSpace = async (directory, requiredBytes) => {
    const stats = await fsp.statfs(directory);
    return stats.bavail * stats.bsize >= requiredBytes + 50 * 1024 * 1024;
  },
  now = () => Date.now(),
} = {}) {
  if (!app || typeof app.getPath !== "function") {
    throw new Error("An Electron app instance is required.");
  }
  const origin = updateOrigin ? assertHttpsOrigin(updateOrigin) : null;
  if (!["stable", "beta", "internal"].includes(channel)) {
    throw new Error("Configured update channel is unsupported.");
  }
  const stagingRoot = path.join(app.getPath("temp"), "AeroGuard", "updates");
  const statePath = path.join(app.getPath("appData"), "AeroGuard", "update-state.json");
  let state = { state: "IDLE", version: currentVersion, error: null };
  let downloadProgress = null;
  let availableManifest = null;
  let stagedInstallerPath = null;
  let updatePolicy = null;
  let operation = null;
  let abortController = null;

  async function saveState(next) {
    state = { ...state, ...next };
    await fsp.mkdir(path.dirname(statePath), { recursive: true });
    const persistedState = {
      state: state.state,
      version: state.version,
      availableVersion: state.availableVersion || null,
      error: state.error || null,
      updatedAt: new Date(now()).toISOString(),
    };
    await fsp.writeFile(statePath, JSON.stringify(persistedState), "utf8");
    return getStatus();
  }

  function getStatus() {
    return {
      state: state.state,
      version: currentVersion,
      availableVersion: state.availableVersion || null,
      releaseNotes: availableManifest?.releaseNotes || null,
      mandatory: Boolean(availableManifest?.mandatory || updatePolicy?.mandatory),
      autoDownload: Boolean(
        availableManifest?.mandatory ||
        updatePolicy?.mandatory ||
        updatePolicy?.autoDownload !== false
      ),
      minimumSupportedVersion: updatePolicy?.minimumSupportedVersion || null,
      checkIntervalSeconds: updatePolicy?.checkIntervalSeconds || 21600,
      error: state.error || null,
      installationBlocked: !(
        state.state === "STAGED" &&
        stagedInstallerPath &&
        trustedPublisherThumbprint
      ),
      downloadProgress: downloadProgress && { ...downloadProgress },
    };
  }

  function updateErrorCode(error) {
    if (/signature|signing key/i.test(error.message)) return "UPDATE_SIGNATURE_REJECTED";
    if (/publisher|authenticode/i.test(error.message)) return "UPDATE_PUBLISHER_REJECTED";
    if (/insufficient disk/i.test(error.message)) return "UPDATE_INSUFFICIENT_SPACE";
    if (/hash|artifact|size|download/i.test(error.message)) return "UPDATE_ARTIFACT_REJECTED";
    if (/timed out|cancelled/i.test(error.message)) return "UPDATE_DOWNLOAD_INTERRUPTED";
    if (/origin|HTTPS|URL/i.test(error.message)) return "UPDATE_ORIGIN_REJECTED";
    return "UPDATE_CHECK_FAILED";
  }

  async function check() {
    if (operation) throw new Error("An update operation is already running.");
    if (!origin || Object.keys(trustedKeys).length === 0) {
      return saveState({ state: "FAILED", error: "PRODUCTION_UPDATE_TRUST_NOT_CONFIGURED" });
    }
    const previousStage = state.state === "STAGED"
      ? { manifest: availableManifest, path: stagedInstallerPath }
      : null;
    operation = (async () => {
      await saveState({ state: "CHECKING", error: null });
      abortController = new AbortController();
      let manifest;
      if (fetchManifest) {
        manifest = await fetchManifest(origin, channel);
      } else {
        const query = new URLSearchParams({
          platform,
          architecture: arch,
          channel,
        });
        const response = await requestStream(`${origin}/api/v1/updates/latest?${query}`, {
          maxBytes: MAX_MANIFEST_BYTES,
          signal: abortController.signal,
        });
        const chunks = [];
        let length = 0;
        for await (const chunk of response) {
          length += chunk.length;
          if (length > MAX_MANIFEST_BYTES) {
            throw new Error("Update manifest exceeds the size limit.");
          }
          chunks.push(chunk);
        }
        manifest = JSON.parse(Buffer.concat(chunks).toString("utf8"));
      }
      if (manifest && Object.hasOwn(manifest, "release")) {
        updatePolicy = validatePolicy(manifest.policy);
        manifest = manifest.release;
      } else {
        updatePolicy = {
          distributionEnabled: true,
          mandatory: false,
          autoDownload: true,
          minimumSupportedVersion: null,
          checkIntervalSeconds: 21600,
        };
      }
      if (!updatePolicy.distributionEnabled) manifest = null;
      if (!manifest) {
        availableManifest = null;
        return saveState({
          state: "UP_TO_DATE",
          version: currentVersion,
          availableVersion: null,
          error: null,
        });
      }
      const validated = validateManifest(manifest, {
        currentVersion, trustedKeys, platform, arch, channel,
        trustedArtifactOrigins,
        trustedOrigin: trustedArtifactOrigins.length ? null : origin,
        now: now(),
      });
      if (
        updatePolicy.minimumSupportedVersion &&
        compareVersions(validated.version, updatePolicy.minimumSupportedVersion) < 0
      ) {
        throw new Error("The available release is below the Central supported update floor.");
      }
      availableManifest = validated;
      let stagedAgain = false;
      if (
        previousStage?.manifest?.version === validated.version &&
        previousStage.manifest.artifactSha256 === validated.artifactSha256 &&
        previousStage.path &&
        fs.existsSync(previousStage.path)
      ) {
        const digest = await hashFile(previousStage.path);
        if (
          digest.size !== validated.artifactSize ||
          digest.sha256.toLowerCase() !== validated.artifactSha256.toLowerCase()
        ) {
          throw new Error("Staged update does not match the currently published release.");
        }
        await verifyAuthenticode(previousStage.path, trustedPublisherThumbprint || "");
        stagedInstallerPath = previousStage.path;
        stagedAgain = true;
      }
      return saveState({
        state: stagedAgain ? "STAGED" : "UPDATE_AVAILABLE",
        version: currentVersion,
        availableVersion: validated.version,
        error: null,
      });
    })().catch(async (error) => {
      availableManifest = null;
      await saveState({ state: "FAILED", error: updateErrorCode(error) });
      throw error;
    }).finally(() => { operation = null; abortController = null; });
    return operation;
  }

  async function stage() {
    if (operation) throw new Error("An update operation is already running.");
    const manifest = availableManifest;
    if (!manifest || state.state !== "UPDATE_AVAILABLE") {
      throw new Error("Check for updates before downloading.");
    }
    operation = (async () => {
      await saveState({ state: "DOWNLOADING", error: null });
      downloadProgress = { receivedBytes: 0, totalBytes: manifest.artifactSize, percent: 0 };
      onProgress({ ...downloadProgress });
      await fsp.mkdir(stagingRoot, { recursive: true });
      await cleanupAbandonedParts();
      if (!await checkAvailableSpace(stagingRoot, manifest.artifactSize)) {
        throw new Error("Insufficient disk space for update staging.");
      }
      abortController = new AbortController();
      const partialPath = path.join(stagingRoot, `AeroGuard-update-${crypto.randomUUID()}.part`);
      const target = path.join(stagingRoot, `AeroGuard-${manifest.version}-Setup.exe`);
      try {
        await fsp.rm(target, { force: true });
        const response = await fetchArtifact(manifest.artifactUrl, {
          maxBytes: manifest.artifactSize,
          signal: abortController.signal,
        });
        let bytes = 0;
        const limiter = new Transform({
          transform(chunk, encoding, callback) {
            bytes += chunk.length;
            if (bytes > manifest.artifactSize) {
              callback(new Error("Update artifact exceeds the declared size."));
              return;
            }
            downloadProgress = {
              receivedBytes: bytes,
              totalBytes: manifest.artifactSize,
              percent: Math.floor((bytes / manifest.artifactSize) * 100),
            };
            onProgress({ ...downloadProgress });
            callback(null, chunk);
          },
        });
        await pipeline(
          response,
          limiter,
          fs.createWriteStream(partialPath, { flags: "wx" }),
        );
        if (bytes !== manifest.artifactSize) {
          throw new Error("Downloaded update size does not match the manifest.");
        }
        await saveState({ state: "VERIFYING" });
        const digest = await hashFile(partialPath);
        if (digest.size !== manifest.artifactSize ||
            digest.sha256.toLowerCase() !== manifest.artifactSha256.toLowerCase()) {
          throw new Error("Downloaded update does not match the signed artifact.");
        }
        await verifyAuthenticode(partialPath, trustedPublisherThumbprint || "");
        await fsp.rename(partialPath, target);
        stagedInstallerPath = target;
        return saveState({ state: "STAGED", error: null });
      } catch (error) {
        await fsp.rm(partialPath, { force: true });
        await fsp.rm(target, { force: true });
        throw error;
      }
    })().catch(async (error) => {
      await saveState({ state: "FAILED", error: updateErrorCode(error) });
      throw error;
    }).finally(() => { operation = null; abortController = null; });
    return operation;
  }

  async function install() {
    if (operation) throw new Error("An update operation is already running.");
    if (
      state.state !== "STAGED" ||
      !availableManifest ||
      !stagedInstallerPath ||
      !trustedPublisherThumbprint
    ) {
      throw new Error("A publisher-verified staged update is required before installation.");
    }
    const stagedManifest = availableManifest;
    const stagedInstaller = stagedInstallerPath;
    const currentPolicy = await check();
    if (
      !["UPDATE_AVAILABLE", "STAGED"].includes(currentPolicy.state) ||
      currentPolicy.availableVersion !== stagedManifest.version ||
      !availableManifest ||
      availableManifest.artifactSha256 !== stagedManifest.artifactSha256
    ) {
      stagedInstallerPath = null;
      await fsp.rm(stagedInstaller, { force: true });
      await saveState({ state: "FAILED", error: "UPDATE_RELEASE_WITHDRAWN" });
      throw new Error("The staged release is no longer the active Central release.");
    }
    try {
      await saveState({ state: "VERIFYING", error: null });
      const digest = await hashFile(stagedInstaller);
      if (
        digest.size !== availableManifest.artifactSize ||
        digest.sha256.toLowerCase() !== availableManifest.artifactSha256.toLowerCase()
      ) {
        throw new Error("Staged update does not match the currently published release.");
      }
      await verifyAuthenticode(stagedInstaller, trustedPublisherThumbprint);
      await saveState({ state: "STAGED", error: null });
    } catch (error) {
      await fsp.rm(stagedInstaller, { force: true });
      stagedInstallerPath = null;
      await saveState({ state: "FAILED", error: updateErrorCode(error) });
      throw error;
    }
    const installRoot = path.dirname(app.getPath("exe"));
    const appDataRoot = path.resolve(app.getPath("userData"));
    if (
      !path.isAbsolute(installRoot) ||
      path.resolve(installRoot) === path.parse(path.resolve(installRoot)).root ||
      path.resolve(installRoot) === appDataRoot ||
      appDataRoot.startsWith(`${path.resolve(installRoot)}${path.sep}`)
    ) {
      throw new Error("The installation path is unsafe for a rollback backup.");
    }
    const backupBytes = await directorySize(installRoot);
    if (!await checkAvailableSpace(installRoot, backupBytes)) {
      throw new Error("Insufficient disk space for update rollback protection.");
    }
    const token = crypto.randomBytes(32).toString("hex");
    const recoveryRoot = path.join(appDataRoot, "updates", "recovery");
    const backupRoot = path.join(
      path.dirname(installRoot),
      `.AeroGuard-rollback-${crypto.randomUUID()}`,
    );
    const markerPath = path.join(recoveryRoot, `health-${token}.marker`);
    const executablePath = app.getPath("exe");
    const scriptPath = path.join(recoveryRoot, `install-${token}.ps1`);
    await fsp.mkdir(recoveryRoot, { recursive: true });
    await fsp.writeFile(scriptPath, rollbackInstallerScript({
      installRoot,
      backupRoot,
      installerPath: stagedInstallerPath,
      executablePath,
      markerPath,
      healthToken: token,
      expectedVersion: availableManifest.version,
    }), { flag: "wx" });
    try {
      if (launchInstaller) {
        await launchInstaller({ scriptPath, installerPath: stagedInstallerPath });
      } else {
        const child = spawn("powershell.exe", [
          "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
          "-File", scriptPath,
        ], { detached: true, windowsHide: true, stdio: "ignore" });
        child.once("error", () => {});
        await once(child, "spawn");
        child.unref();
      }
    } catch (error) {
      await fsp.rm(scriptPath, { force: true });
      await saveState({ state: "FAILED", error: "UPDATE_INSTALL_LAUNCH_FAILED" });
      throw new Error("Could not start the rollback-protected update installer.", { cause: error });
    }
    await saveState({ state: "INSTALLING", error: null });
    app.quit();
    return getStatus();
  }

  async function cancel() {
    abortController?.abort();
    if (operation) {
      try {
        await operation;
      } catch {
        return;
      }
    }
  }

  async function cleanup() {
    if (operation) throw new Error("Cannot clean update staging while an operation is running.");
    await fsp.rm(stagingRoot, { recursive: true, force: true });
    availableManifest = null;
    stagedInstallerPath = null;
    return saveState({
      state: "IDLE",
      availableVersion: null,
      error: null,
    });
  }

  async function cleanupAbandonedParts() {
    const entries = await fsp.readdir(stagingRoot, { withFileTypes: true });
    const cutoff = now() - 24 * 60 * 60 * 1000;
    for (const entry of entries) {
      if (!entry.isFile() ||
          !/^AeroGuard-update-[0-9a-f-]{36}\.part$/i.test(entry.name)) {
        continue;
      }
      const partialPath = path.join(stagingRoot, entry.name);
      const stats = await fsp.stat(partialPath);
      if (stats.mtimeMs < cutoff) {
        await fsp.rm(partialPath, { force: true });
      }
    }
  }

  return {
    getStatus,
    check,
    stage,
    install,
    cancel,
    cleanup,
    validateManifest: (manifest) => validateManifest(manifest, {
      currentVersion, trustedKeys, platform, arch, channel,
      trustedArtifactOrigins,
      trustedOrigin: trustedArtifactOrigins.length ? null : origin,
      now: now(),
    }),
    compareVersions,
  };
}

module.exports = {
  PRODUCT_ID,
  STATES,
  canonicalize,
  compareVersions,
  createUpdateManager,
  hashFile,
  requestStream,
  validateManifest,
  validatePolicy,
};
