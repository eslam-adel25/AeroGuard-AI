"use strict";

const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const {
  POSTGRES_ARCHIVE_SHA256,
  REQUIRED_TOOLS,
  loadPinnedManifest,
  validateManifest,
  verifyPostgresRuntime,
} = require("./postgres-runtime.cjs");

function createPeX64() {
  const image = Buffer.alloc(128);
  image.write("MZ", 0, "ascii");
  image.writeUInt32LE(64, 0x3c);
  image.write("PE\u0000\u0000", 64, "binary");
  image.writeUInt16LE(0x8664, 68);
  return image;
}

function withRuntime(run) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "aeroguard-postgres-"));
  try {
    fs.mkdirSync(path.join(root, "bin"));
    fs.mkdirSync(path.join(root, "lib"));
    fs.mkdirSync(path.join(root, "share"));
    const bytes = createPeX64();
    const tools = {};
    for (const tool of REQUIRED_TOOLS) {
      const file = `${tool}.exe`;
      fs.writeFileSync(path.join(root, "bin", file), bytes);
      tools[tool] = {
        file,
        sha256: crypto.createHash("sha256").update(bytes).digest("hex"),
      };
    }
    return run(root, {
      formatVersion: 1,
      version: "17.11",
      architecture: "x64",
      archiveSha256: POSTGRES_ARCHIVE_SHA256,
      tools,
    });
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
}

test("runtime manifest requires a source-pinned SHA-256", () => {
  withRuntime((root) => {
    const file = path.join(root, "runtime-manifest.json");
    fs.writeFileSync(file, JSON.stringify({ formatVersion: 1 }));
    assert.throws(
      () => loadPinnedManifest(file, null),
      (error) => error.code === "postgres_manifest_unpinned"
    );
    assert.throws(
      () => loadPinnedManifest(file, "0".repeat(64)),
      (error) => error.code === "postgres_manifest_hash_mismatch"
    );
  });
});

test("pinned runtime validates every executable hash, PE architecture, and version", () => {
  withRuntime((root, manifest) => {
    const verified = verifyPostgresRuntime({
      runtimeRoot: root,
      manifest,
      expectedVersion: "17.11",
      runVersion: () => "postgres (PostgreSQL) 17.11",
    });
    assert.deepEqual(Object.keys(verified).sort(), [...REQUIRED_TOOLS].sort());
    assert.equal(path.dirname(verified.postgres), path.join(root, "bin"));
  });
});

test("runtime rejects an altered binary before invoking it", () => {
  withRuntime((root, manifest) => {
    fs.appendFileSync(path.join(root, "bin", "postgres.exe"), Buffer.from([1]));
    let invoked = false;
    assert.throws(
      () =>
        verifyPostgresRuntime({
          runtimeRoot: root,
          manifest,
          expectedVersion: "17.11",
          runVersion: () => {
            invoked = true;
            return "postgres (PostgreSQL) 17.11";
          },
        }),
      (error) => error.code === "postgres_tool_hash_mismatch"
    );
    assert.equal(invoked, false);
  });
});

test("runtime rejects unsupported architecture and version mismatch", () => {
  withRuntime((root, manifest) => {
    const x86Image = createPeX64();
    x86Image.writeUInt16LE(0x014c, 68);
    for (const tool of REQUIRED_TOOLS) {
      fs.writeFileSync(path.join(root, "bin", manifest.tools[tool].file), x86Image);
      manifest.tools[tool].sha256 = crypto
        .createHash("sha256")
        .update(x86Image)
        .digest("hex");
    }
    assert.throws(
      () =>
        verifyPostgresRuntime({
          runtimeRoot: root,
          manifest,
          expectedVersion: "17.11",
          runVersion: () => "postgres (PostgreSQL) 17.11",
        }),
      (error) => error.code === "postgres_tool_architecture_unsupported"
    );

    assert.throws(
      () => validateManifest(manifest, "17.10"),
      (error) => error.code === "postgres_manifest_invalid"
    );
  });
});

test("runtime manifest must pin the expected complete tool set", () => {
  withRuntime((_root, manifest) => {
    delete manifest.tools.pg_isready;
    assert.throws(
      () => validateManifest(manifest, "17.11"),
      (error) => error.code === "postgres_manifest_tool_invalid"
    );
  });
});
