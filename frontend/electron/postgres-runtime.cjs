"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");
const { execFileSync } = require("node:child_process");

const POSTGRES_VERSION = "17.11";
const POSTGRES_MAJOR_VERSION = 17;
const POSTGRES_ARCHIVE_SHA256 =
  "80379b2c04d51c30225532e0ae04509899141e9957ed096fe749d7fd9df8f82f";
const POSTGRES_MANIFEST_SHA256 =
  "ae42bed0323799818d20c0bc8aa0ba33d2f713811de7eb3de17f93a69b53978d";
const DATABASE_NAME = "aeroguard_local";
const APPLICATION_ROLE = "aeroguard_app";
const BOOTSTRAP_ROLE = "aeroguard_bootstrap";
const REQUIRED_TOOLS = ["postgres", "initdb", "pg_ctl", "pg_isready", "psql"];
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
  } catch {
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
    manifest.archiveSha256 !== POSTGRES_ARCHIVE_SHA256 ||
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
  const binRoot = path.join(root, "bin");
  for (const requiredDirectory of ["bin", "lib", "share"]) {
    const directory = path.join(root, requiredDirectory);
    try {
      const details = fsApi.lstatSync(directory);
      if (!details.isDirectory() || details.isSymbolicLink()) throw new Error();
    } catch {
      fail(
        "postgres_runtime_directory_missing",
        `The PostgreSQL runtime directory ${requiredDirectory} is unavailable.`
      );
    }
  }

  const verified = {};
  for (const tool of REQUIRED_TOOLS) {
    const entry = manifest.tools[tool];
    const executable = path.resolve(binRoot, entry.file);
    if (path.dirname(executable) !== path.resolve(binRoot)) {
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

function compareVersions(left, right) {
  const a = left.split(".").map(Number);
  const b = right.split(".").map(Number);
  return a[0] - b[0] || a[1] - b[1];
}

function allocateLoopbackPort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      server.close((error) => (error ? reject(error) : resolve(port)));
    });
  });
}

function sleep(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

function sqlLiteral(value) {
  return `'${String(value).replace(/'/g, "''")}'`;
}

function isWithin(parentPath, candidatePath) {
  const normalizedParent = path.resolve(parentPath).replace(/[\\/]+/g, "\\").toLowerCase();
  const normalizedCandidate = path.resolve(candidatePath).replace(/[\\/]+/g, "\\").toLowerCase();
  return (
    normalizedCandidate === normalizedParent ||
    normalizedCandidate.startsWith(`${normalizedParent}${path.sep}`)
  );
}

function createPostgresRuntime({
  runtimeRoot,
  dataRoot,
  installRoot,
  credentialStore,
  enforceDataDirectoryIsolation = true,
  fsApi = fs,
  execFile = execFileSync,
}) {
  const root = path.resolve(runtimeRoot);
  const dataDirectory = path.resolve(dataRoot);
  const statePath = path.join(path.dirname(dataDirectory), "postgres-runtime.json");
  const binRoot = path.join(root, "bin");
  const logPath = path.join(path.dirname(dataDirectory), "logs", "postgres.log");
  let tools;
  let state;
  let credentials;
  let ownsRunningServer = false;

  const runtimeEnvironment = () => {
    const environment = { ...process.env };
    for (const key of Object.keys(environment)) {
      if (/^PG(?:HOST|PORT|USER|PASSWORD|DATABASE|SERVICE|SERVICEFILE|OPTIONS|PASSFILE|SSLMODE)$/i.test(key)) {
        delete environment[key];
      }
    }
    environment.PATH = `${binRoot}${path.delimiter}${environment.PATH || ""}`;
    environment.PGDATA = dataDirectory;
    environment.PGSHARE = path.join(root, "share");
    environment.PGLIB = path.join(root, "lib");
    return environment;
  };

  const run = (tool, args, options = {}) =>
    execFile(tools[tool], args, {
      cwd: binRoot,
      windowsHide: true,
      encoding: "utf8",
      timeout: 120000,
      maxBuffer: 8 * 1024 * 1024,
      env: runtimeEnvironment(),
      ...options,
    });

  function readState() {
    if (!fsApi.existsSync(statePath)) return null;
    let parsed;
    try {
      parsed = JSON.parse(fsApi.readFileSync(statePath, "utf8"));
    } catch {
      fail("postgres_state_invalid", "The saved PostgreSQL runtime state is invalid.");
    }
    if (
      !parsed ||
      parsed.formatVersion !== 1 ||
      parsed.majorVersion !== POSTGRES_MAJOR_VERSION ||
      typeof parsed.version !== "string" ||
      !/^\d+\.\d+$/.test(parsed.version) ||
      Number(parsed.version.split(".")[0]) !== parsed.majorVersion ||
      parsed.databaseName !== DATABASE_NAME ||
      !Number.isInteger(parsed.port) ||
      parsed.port < 1 ||
      parsed.port > 65535 ||
      typeof parsed.databaseReady !== "boolean" ||
      typeof parsed.schemaInitialized !== "boolean"
    ) {
      fail("postgres_state_invalid", "The saved PostgreSQL runtime state is invalid.");
    }
    return parsed;
  }

  function writeState(nextState) {
    const temporaryPath = `${statePath}.${crypto.randomUUID()}.tmp`;
    fsApi.mkdirSync(path.dirname(statePath), { recursive: true });
    try {
      fsApi.writeFileSync(temporaryPath, `${JSON.stringify(nextState, null, 2)}\n`, {
        flag: "wx",
        mode: 0o600,
      });
      fsApi.renameSync(temporaryPath, statePath);
    } catch (error) {
      try {
        fsApi.unlinkSync(temporaryPath);
      } catch {
        // Preserve the original state-write error.
      }
      throw error;
    }
    state = nextState;
  }

  function loadCredentials() {
    const stored = credentialStore.read();
    if (
      !stored ||
      stored.role !== APPLICATION_ROLE ||
      typeof stored.password !== "string" ||
      stored.password.length < 32 ||
      (stored.bootstrapPassword !== undefined &&
        (typeof stored.bootstrapPassword !== "string" ||
          stored.bootstrapPassword.length < 32))
    ) {
      fail("postgres_credentials_unavailable", "Protected PostgreSQL credentials are unavailable.");
    }
    return stored;
  }

  function createCredentials() {
    if (!credentialStore) {
      fail("postgres_credentials_unavailable", "Protected PostgreSQL storage is unavailable.");
    }
    if (typeof credentialStore.read !== "function" || typeof credentialStore.write !== "function") {
      fail("postgres_credentials_unavailable", "Protected PostgreSQL storage is unavailable.");
    }
    if (credentialStore.read() !== null) {
      fail(
        "postgres_partial_initialization",
        "PostgreSQL credentials exist without a matching initialized database."
      );
    }
    const generated = {
      role: APPLICATION_ROLE,
      password: crypto.randomBytes(48).toString("base64url"),
      bootstrapPassword: crypto.randomBytes(48).toString("base64url"),
    };
    credentialStore.write(generated);
    return generated;
  }

  function checkDataDirectory() {
    if (enforceDataDirectoryIsolation && installRoot && isWithin(path.resolve(installRoot), dataDirectory)) {
      fail("postgres_data_inside_install", "PostgreSQL customer data must be outside the install directory.");
    }
    if (!fsApi.existsSync(dataDirectory)) {
      fsApi.mkdirSync(dataDirectory, { recursive: true });
    }
    const details = fsApi.lstatSync(dataDirectory);
    if (!details.isDirectory() || details.isSymbolicLink()) {
      fail("postgres_data_path_invalid", "The PostgreSQL data path is not a regular directory.");
    }
  }

  function writePostgresConfiguration() {
    fsApi.appendFileSync(
      path.join(dataDirectory, "postgresql.conf"),
      [
        "",
        "listen_addresses = '127.0.0.1'",
        `port = ${state.port}`,
        "password_encryption = 'scram-sha-256'",
        "",
      ].join("\r\n"),
      "utf8"
    );
    fsApi.writeFileSync(
      path.join(dataDirectory, "pg_hba.conf"),
      [
        "# AeroGuard Local PostgreSQL: loopback-only SCRAM authentication.",
        "host all all 127.0.0.1/32 scram-sha-256",
        "",
      ].join("\r\n"),
      "utf8"
    );
  }

  function initializeDataDirectory(port) {
    const passwordFile = path.join(path.dirname(dataDirectory), `postgres-init-${process.pid}.pw`);
    fsApi.writeFileSync(passwordFile, `${credentials.bootstrapPassword}\r\n`, {
      flag: "wx",
      mode: 0o600,
    });
    try {
      run("initdb", [
        "--pgdata",
        dataDirectory,
        "--username",
        BOOTSTRAP_ROLE,
        "--pwfile",
        passwordFile,
        "--auth-local=scram-sha-256",
        "--auth-host=scram-sha-256",
        "--encoding=UTF8",
        "--locale=C",
        "--no-instructions",
      ]);
    } finally {
      try {
        fsApi.unlinkSync(passwordFile);
      } catch (error) {
        if (error.code !== "ENOENT") throw error;
      }
    }
    const pgVersion = fsApi.readFileSync(path.join(dataDirectory, "PG_VERSION"), "utf8").trim();
    if (pgVersion !== String(POSTGRES_MAJOR_VERSION)) {
      fail("postgres_major_version_mismatch", "New PostgreSQL cluster has an unexpected major version.");
    }
    state = {
      formatVersion: 1,
      version: POSTGRES_VERSION,
      majorVersion: POSTGRES_MAJOR_VERSION,
      port,
      databaseName: DATABASE_NAME,
      databaseReady: false,
      schemaInitialized: false,
    };
    writePostgresConfiguration();
    writeState(state);
  }

  function getRunningServerPid() {
    try {
      const output = run("pg_ctl", ["status", "-D", dataDirectory]);
      const match = /server is running \(PID:\s*(\d+)\)/i.exec(output);
      if (!match) {
        fail(
          "postgres_process_status_invalid",
          "pg_ctl reported a running server without a valid process ID."
        );
      }
      return Number(match[1]);
    } catch (error) {
      if (error.status === 3) return null;
      throw error;
    }
  }

  function isServerRunning() {
    return getRunningServerPid() !== null;
  }

  function verifyPostgresProcessOwnership() {
    const pid = getRunningServerPid();
    if (!pid) {
      fail("postgres_process_missing", "pg_ctl does not report the expected PostgreSQL server as running.");
    }

    const pidFilePath = path.join(dataDirectory, "postmaster.pid");
    let pidFile;
    try {
      pidFile = fsApi.readFileSync(pidFilePath, "utf8").split(/\r?\n/);
    } catch {
      fail("postgres_pid_file_missing", "The running PostgreSQL server has no readable postmaster.pid.");
    }
    const pidFilePid = Number(pidFile[0]);
    const pidFileDataDirectory = path.resolve((pidFile[1] || "").trim());
    const pidFilePort = Number(pidFile[3]);
    const listenAddresses = (pidFile[5] || "")
      .split(",")
      .map((address) => address.trim());
    if (
      pidFilePid !== pid ||
      pidFileDataDirectory.toLowerCase() !== fsApi.realpathSync(dataDirectory).toLowerCase() ||
      pidFilePort !== state.port ||
      listenAddresses.length !== 1 ||
      listenAddresses[0] !== "127.0.0.1"
    ) {
      fail(
        "postgres_pid_file_mismatch",
        "The PostgreSQL PID file does not match the expected process, data directory, port, and loopback address."
      );
    }

    const powershellCommand = [
      `$process = Get-CimInstance -ClassName Win32_Process -Filter 'ProcessId = ${pid}'`,
      "if ($null -eq $process) { exit 3 }",
      "[Console]::Out.WriteLine($process.ProcessId)",
      "[Console]::Out.WriteLine($process.ExecutablePath)",
      "[Console]::Out.WriteLine($process.CommandLine)",
    ].join("; ");
    let processDetails;
    try {
      processDetails = execFileSync(
        "powershell.exe",
        ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", powershellCommand],
        {
          encoding: "utf8",
          windowsHide: true,
          timeout: 10000,
        }
      )
        .trim()
        .split(/\r?\n/);
    } catch {
      fail(
        "postgres_process_details_unavailable",
        "Windows could not verify the PostgreSQL process ID and command line."
      );
    }

    const [reportedPid, executablePath, commandLine] = processDetails;
    const normalizeWindowsPath = (value) =>
      path.resolve(value).replace(/[\\/]+/g, "\\").toLowerCase();
    const expectedExecutable = normalizeWindowsPath(tools.postgres);
    const normalizedCommandLine = (commandLine || "")
      .replace(/[\\/]+/g, "\\")
      .toLowerCase();
    if (
      Number(reportedPid) !== pid ||
      normalizeWindowsPath(executablePath || "") !== expectedExecutable ||
      !normalizedCommandLine.includes(expectedExecutable) ||
      !normalizedCommandLine.includes(normalizeWindowsPath(dataDirectory)) ||
      !normalizedCommandLine.includes("127.0.0.1") ||
      !normalizedCommandLine.includes(String(state.port))
    ) {
      fail(
        "postgres_process_command_line_mismatch",
        "The Windows PostgreSQL process does not match the expected executable, data directory, port, and loopback address."
      );
    }
  }

  async function waitForReady(databaseName, timeoutMs = 60000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      try {
        run(
          "pg_isready",
          ["--quiet", "--host", "127.0.0.1", "--port", String(state.port), "--dbname", databaseName],
          { timeout: 2000 }
        );
        return;
      } catch (error) {
        if (!Number.isInteger(error.status)) throw error;
      }
      await sleep(250);
    }
    fail("postgres_start_timeout", "Bundled PostgreSQL did not become ready in time.");
  }

  function runPsql(username, password, databaseName, sql) {
    return run(
      "psql",
      [
        "--no-psqlrc",
        "--quiet",
        "--no-align",
        "--tuples-only",
        "--field-separator",
        "\t",
        "--set",
        "ON_ERROR_STOP=1",
        "--host",
        "127.0.0.1",
        "--port",
        String(state.port),
        "--username",
        username,
        "--dbname",
        databaseName,
      ],
      {
        env: {
          ...runtimeEnvironment(),
          PGPASSWORD: password,
        },
        input: sql,
      }
    );
  }

  function provisionDatabase() {
    const password = sqlLiteral(credentials.password);
    const sql = [
      `SELECT format('CREATE ROLE ${APPLICATION_ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD %L', ${password})`,
      `WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${APPLICATION_ROLE}')`,
      "\\gexec",
      `ALTER ROLE ${APPLICATION_ROLE} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD ${password};`,
      `SELECT 'CREATE DATABASE ${DATABASE_NAME} OWNER ${APPLICATION_ROLE}'`,
      `WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = '${DATABASE_NAME}')`,
      "\\gexec",
      `ALTER DATABASE ${DATABASE_NAME} OWNER TO ${APPLICATION_ROLE};`,
      `ALTER ROLE ${BOOTSTRAP_ROLE} NOLOGIN;`,
      "",
    ].join("\n");
    runPsql(BOOTSTRAP_ROLE, credentials.bootstrapPassword, "postgres", sql);
  }

  function verifyDatabaseConnection(username, password, databaseName, expectedSuperuser) {
    const query =
      "SELECT 1, current_database(), current_user, inet_server_addr(), inet_server_port(), r.rolsuper::text FROM pg_roles r WHERE r.rolname = current_user;";
    const result = runPsql(
      username,
      password,
      databaseName,
      query
    ).trim();
    const [
      selectResult,
      connectedDatabaseName,
      role,
      serverAddress,
      serverPort,
      isSuperuser,
    ] = result.split("\t");
    if (
      selectResult !== "1" ||
      connectedDatabaseName !== databaseName ||
      role !== username ||
      serverAddress !== "127.0.0.1" ||
      Number(serverPort) !== state.port ||
      isSuperuser !== String(expectedSuperuser)
    ) {
      fail("postgres_database_identity_invalid", "The PostgreSQL database identity is invalid.");
    }
  }

  function verifyApplicationDatabase() {
    verifyDatabaseConnection(
      APPLICATION_ROLE,
      credentials.password,
      DATABASE_NAME,
      false
    );
  }

  function verifyBootstrapConnection() {
    verifyDatabaseConnection(
      BOOTSTRAP_ROLE,
      credentials.bootstrapPassword,
      "postgres",
      true
    );
  }

  function stopServer() {
    if (!ownsRunningServer) return;
    if (isServerRunning()) {
      run("pg_ctl", [
        "stop",
        "--pgdata",
        dataDirectory,
        "--mode",
        "fast",
        "--wait",
        "--timeout",
        "60",
      ]);
    }
    ownsRunningServer = false;
  }

  async function start() {
    const manifest = loadPinnedManifest(
      path.join(root, "runtime-manifest.json"),
      POSTGRES_MANIFEST_SHA256,
      fsApi
    );
    tools = verifyPostgresRuntime({
      runtimeRoot: root,
      manifest,
      expectedVersion: POSTGRES_VERSION,
      fsApi,
    });
    checkDataDirectory();
    const pgVersionPath = path.join(dataDirectory, "PG_VERSION");
    const hasCluster = fsApi.existsSync(pgVersionPath);
    let startAttempted = false;

    try {
      if (!hasCluster) {
        const files = fsApi.readdirSync(dataDirectory);
        if (files.length > 0 || fsApi.existsSync(statePath)) {
          fail(
            "postgres_data_unrecognized",
            "The PostgreSQL data directory is non-empty but has no valid cluster; it was not modified."
          );
        }
        credentials = createCredentials();
        const port = await allocateLoopbackPort();
        state = {
          formatVersion: 1,
          version: POSTGRES_VERSION,
          majorVersion: POSTGRES_MAJOR_VERSION,
          port,
          databaseName: DATABASE_NAME,
          databaseReady: false,
          schemaInitialized: false,
        };
        initializeDataDirectory(port);
      } else {
        const majorVersion = fsApi.readFileSync(pgVersionPath, "utf8").trim();
        if (majorVersion !== String(POSTGRES_MAJOR_VERSION)) {
          fail(
            "postgres_major_version_mismatch",
            `Existing PostgreSQL data uses major version ${majorVersion}; it was not started or changed.`
          );
        }
        state = readState();
        if (!state || state.majorVersion !== POSTGRES_MAJOR_VERSION) {
          fail(
            "postgres_state_missing",
            "Existing PostgreSQL data has no AeroGuard runtime metadata; it was not modified."
          );
        }
        if (compareVersions(state.version, POSTGRES_VERSION) > 0) {
          fail(
            "postgres_version_downgrade",
            `Existing PostgreSQL data was last opened by ${state.version}; the bundled ${POSTGRES_VERSION} runtime will not downgrade it.`
          );
        }
        credentials = loadCredentials();
      }

      if (!isServerRunning()) {
        startAttempted = true;
        fsApi.mkdirSync(path.dirname(logPath), { recursive: true });
        run("pg_ctl", [
          "start",
          "--pgdata",
          dataDirectory,
          "--log",
          logPath,
          "--options",
          `-h 127.0.0.1 -p ${state.port} -c listen_addresses=127.0.0.1 -c password_encryption=scram-sha-256`,
          "--no-wait",
        ], {
          stdio: "ignore",
        });
      }
      await waitForReady("postgres");
      verifyPostgresProcessOwnership();

      let applicationDatabaseVerified = false;
      try {
        verifyApplicationDatabase();
        applicationDatabaseVerified = true;
      } catch (error) {
        if (state.databaseReady || !credentials.bootstrapPassword) throw error;
        verifyBootstrapConnection();
        ownsRunningServer = true;
      }

      if (!applicationDatabaseVerified) {
        provisionDatabase();
        verifyApplicationDatabase();
        applicationDatabaseVerified = true;
      }
      ownsRunningServer = true;

      if (credentials.bootstrapPassword) {
        credentials = {
          role: APPLICATION_ROLE,
          password: credentials.password,
        };
        credentialStore.write(credentials);
      }
      state = {
        ...state,
        version: POSTGRES_VERSION,
        databaseReady: true,
      };
      writeState(state);
      return {
        connectionString: `postgresql://${encodeURIComponent(APPLICATION_ROLE)}:${encodeURIComponent(credentials.password)}@127.0.0.1:${state.port}/${DATABASE_NAME}`,
        schemaInitialized: state.schemaInitialized,
      };
    } catch (error) {
      if (ownsRunningServer || startAttempted) {
        ownsRunningServer = true;
        try {
          stopServer();
        } catch (stopError) {
          error.postgresShutdownError = stopError;
        }
      }
      throw error;
    }
  }

  function markSchemaInitialized() {
    if (!state || !state.databaseReady) {
      fail("postgres_state_invalid", "The PostgreSQL database is not ready for schema initialization.");
    }
    if (!state.schemaInitialized) {
      writeState({ ...state, schemaInitialized: true });
    }
  }

  return {
    start,
    stop: stopServer,
    markSchemaInitialized,
  };
}

module.exports = {
  DATABASE_NAME,
  POSTGRES_ARCHIVE_SHA256,
  POSTGRES_MAJOR_VERSION,
  POSTGRES_VERSION,
  REQUIRED_TOOLS,
  createPostgresRuntime,
  loadPinnedManifest,
  readPeArchitecture,
  validateManifest,
  verifyPostgresRuntime,
};
