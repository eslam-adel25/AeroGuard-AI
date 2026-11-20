"use strict";

const fs = require("node:fs");
const path = require("node:path");

const projectRoot = process.cwd();
const mainPath = path.join(projectRoot, "frontend", "electron", "main.cjs");
if (!fs.existsSync(mainPath)) {
  console.error("Run this script from the AeroGuard repository root (D:\\GP1).");
  process.exit(1);
}

let source = fs.readFileSync(mainPath, "utf8");
if (source.includes("AEROGUARD_PACKAGED_RUNTIME_START")) {
  console.error("The packaged runtime patch is already applied. No files were changed.");
  process.exit(1);
}

const backupPath = `${mainPath}.before-packaged-runtime-${new Date()
  .toISOString()
  .replace(/[:.]/g, "-")}.bak`;

function replaceExactly(oldValue, newValue, label) {
  const count = source.split(oldValue).length - 1;
  if (count !== 1) {
    throw new Error(`${label}: expected exactly one match, found ${count}.`);
  }
  source = source.replace(oldValue, newValue);
}

try {
  replaceExactly(
    'const http = require("node:http");',
    'const http = require("node:http");\nconst net = require("node:net");',
    "Node net import"
  );

  replaceExactly(
    'const API_BASE_URL = `http://127.0.0.1:${API_PORT}`;',
    'const API_BASE_URL = `http://127.0.0.1:${API_PORT}`;\n' +
      '\n' +
      '// AEROGUARD_PACKAGED_RUNTIME_START\n' +
      'const PACKAGED_BACKEND_RELATIVE_PATH = path.join("AeroGuardBackend", "AeroGuardBackend.exe");\n' +
      'let productionUiServer = null;\n' +
      'let productionUiUrl = null;\n' +
      '// AEROGUARD_PACKAGED_RUNTIME_END',
    "Packaged runtime state"
  );

  const ensureStart = source.indexOf("async function ensureBackendReady() {");
  const stopStart = source.indexOf("function stopOwnedBackend()", ensureStart);
  if (ensureStart < 0 || stopStart < 0) {
    throw new Error("Could not locate ensureBackendReady()/stopOwnedBackend() boundaries.");
  }

  const ensureReplacement = String.raw`async function ensureBackendReady() {
  const current = await inspectApi();
  if (current.kind === "ready") {
    console.log("[AeroGuard] Reusing existing FastAPI process.");
    return;
  }
  if (current.kind === "occupied") {
    throw new Error(
      ` + "`Port ${API_PORT} is occupied by a service that is not AeroGuard API.`" + String.raw`
    );
  }
  if (current.kind === "error") {
    throw current.error;
  }

  const usePackagedBackend =
    app.isPackaged || process.env.AEROGUARD_USE_PACKAGED_BACKEND === "1";
  let backendCommand;
  let backendArgs;
  let backendCwd;
  let logName;

  if (usePackagedBackend) {
    backendCommand = process.env.AEROGUARD_BACKEND_EXE?.trim()
      ? path.resolve(process.env.AEROGUARD_BACKEND_EXE.trim())
      : path.join(process.resourcesPath, PACKAGED_BACKEND_RELATIVE_PATH);
    if (!fs.existsSync(backendCommand)) {
      throw new Error(
        ` + "`Packaged AeroGuard backend not found: ${backendCommand}`" + String.raw`
      );
    }
    backendArgs = [];
    backendCwd = path.dirname(backendCommand);
    logName = "backend-runtime.log";
  } else {
    if (!fs.existsSync(BACKEND_PYTHON)) {
      throw new Error(` + "`Backend Python runtime not found: ${BACKEND_PYTHON}`" + String.raw`);
    }
    backendCommand = BACKEND_PYTHON;
    backendArgs = [
      "-m",
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(API_PORT),
      "--log-level",
      "info",
    ];
    backendCwd = BACKEND_ROOT;
    logName = "backend-dev.log";
  }

  const logPath = path.join(LOG_ROOT, logName);
  let backendLogFd = fs.openSync(logPath, "a");
  const closeBackendLogFd = () => {
    if (backendLogFd === null) {
      return;
    }
    const fd = backendLogFd;
    backendLogFd = null;
    try {
      fs.closeSync(fd);
    } catch (error) {
      console.error("[AeroGuard] Could not close backend log:", error);
    }
  };

  backendSpawnError = null;
  console.log(
    usePackagedBackend
      ? "[AeroGuard] Starting packaged local backend..."
      : "[AeroGuard] Starting local FastAPI from Python..."
  );
  try {
    backendChild = spawn(backendCommand, backendArgs, {
      cwd: backendCwd,
      env: getBackendEnvironment(
        process.env,
        BACKEND_ROOT,
        DATA_ROOT,
        API_PORT
      ),
      windowsHide: true,
      stdio: ["ignore", backendLogFd, backendLogFd],
    });
  } catch (error) {
    closeBackendLogFd();
    throw error;
  }
  backendChild.on("error", (error) => {
    backendSpawnError = error;
  });
  backendChild.on("close", closeBackendLogFd);

  const deadline = Date.now() + 90000;
  while (Date.now() < deadline) {
    if (backendSpawnError) {
      throw backendSpawnError;
    }
    if (backendChild.exitCode !== null) {
      throw new Error(
        ` + "`FastAPI exited with code ${backendChild.exitCode}. Log: ${logPath}`" + String.raw`
      );
    }
    const status = await inspectApi();
    if (status.kind === "ready") {
      console.log("[AeroGuard] FastAPI is ready.");
      return;
    }
    if (status.kind === "occupied" || status.kind === "error") {
      throw new Error(
        "FastAPI startup verification failed. Check backend log: " + logPath
      );
    }
    await delay(500);
  }
  throw new Error(` + "`FastAPI startup timed out. Check: ${logPath}`" + String.raw`);
}
`;
  source = source.slice(0, ensureStart) + ensureReplacement + source.slice(stopStart);

  const productionServerFunctions = "// AEROGUARD_PACKAGED_UI_SERVER_START\nfunction isPathPrefix(pathname, prefix) {\n  return pathname === prefix || pathname.startsWith(`${prefix}/`);\n}\n\nfunction proxyHttpRequest(request, response, targetPort, stripGo2rtcPrefix = false) {\n  const parsedUrl = new URL(request.url || \"/\", \"http://127.0.0.1\");\n  const targetPath = stripGo2rtcPrefix\n    ? `${parsedUrl.pathname.replace(/^\\/go2rtc/, \"\") || \"/\"}${parsedUrl.search}`\n    : `${parsedUrl.pathname}${parsedUrl.search}`;\n  const proxyRequest = http.request(\n    {\n      hostname: \"127.0.0.1\",\n      port: targetPort,\n      method: request.method,\n      path: targetPath,\n      headers: {\n        ...request.headers,\n        host: `127.0.0.1:${targetPort}`,\n      },\n    },\n    (proxyResponse) => {\n      response.writeHead(proxyResponse.statusCode || 502, proxyResponse.headers);\n      proxyResponse.pipe(response);\n    }\n  );\n  proxyRequest.on(\"error\", (error) => {\n    console.error(\"[AeroGuard] Local service proxy failed:\", error.message);\n    if (!response.headersSent) {\n      response.writeHead(502, { \"content-type\": \"text/plain; charset=utf-8\" });\n    }\n    response.end(\"AeroGuard local service is unavailable.\");\n  });\n  request.pipe(proxyRequest);\n}\n\nfunction proxyWebSocket(request, socket, head, targetPort, stripGo2rtcPrefix = false) {\n  const parsedUrl = new URL(request.url || \"/\", \"http://127.0.0.1\");\n  const targetPath = stripGo2rtcPrefix\n    ? `${parsedUrl.pathname.replace(/^\\/go2rtc/, \"\") || \"/\"}${parsedUrl.search}`\n    : `${parsedUrl.pathname}${parsedUrl.search}`;\n  const upstream = net.connect(targetPort, \"127.0.0.1\");\n  upstream.setTimeout(0);\n  socket.setTimeout(0);\n\n  upstream.once(\"connect\", () => {\n    const headers = request.rawHeaders.slice();\n    let hostHeaderFound = false;\n    for (let index = 0; index < headers.length; index += 2) {\n      if (headers[index].toLowerCase() === \"host\") {\n        headers[index + 1] = `127.0.0.1:${targetPort}`;\n        hostHeaderFound = true;\n      }\n    }\n    if (!hostHeaderFound) {\n      headers.push(\"Host\", `127.0.0.1:${targetPort}`);\n    }\n    let rawRequest = `${request.method} ${targetPath} HTTP/${request.httpVersion}\\r\\n`;\n    for (let index = 0; index < headers.length; index += 2) {\n      rawRequest += `${headers[index]}: ${headers[index + 1]}\\r\\n`;\n    }\n    rawRequest += \"\\r\\n\";\n    upstream.write(rawRequest);\n    if (head && head.length) {\n      upstream.write(head);\n    }\n    socket.pipe(upstream);\n    upstream.pipe(socket);\n  });\n\n  upstream.on(\"error\", (error) => {\n    console.error(\"[AeroGuard] WebSocket proxy failed:\", error.message);\n    socket.destroy();\n  });\n  socket.on(\"error\", () => upstream.destroy());\n  socket.on(\"close\", () => upstream.destroy());\n}\n\nasync function startProductionUiServer() {\n  const distRoot = path.resolve(app.getAppPath(), \"dist\");\n  const indexPath = path.join(distRoot, \"index.html\");\n  if (!fs.existsSync(indexPath)) {\n    throw new Error(`Built frontend was not found: ${indexPath}. Run npm run build first.`);\n  }\n\n  const mimeTypes = {\n    \".html\": \"text/html; charset=utf-8\",\n    \".js\": \"text/javascript; charset=utf-8\",\n    \".mjs\": \"text/javascript; charset=utf-8\",\n    \".css\": \"text/css; charset=utf-8\",\n    \".json\": \"application/json; charset=utf-8\",\n    \".svg\": \"image/svg+xml\",\n    \".png\": \"image/png\",\n    \".jpg\": \"image/jpeg\",\n    \".jpeg\": \"image/jpeg\",\n    \".webp\": \"image/webp\",\n    \".gif\": \"image/gif\",\n    \".ico\": \"image/x-icon\",\n    \".woff\": \"font/woff\",\n    \".woff2\": \"font/woff2\",\n    \".ttf\": \"font/ttf\",\n    \".map\": \"application/json; charset=utf-8\",\n  };\n\n  productionUiServer = http.createServer((request, response) => {\n    let pathname;\n    try {\n      pathname = new URL(request.url || \"/\", \"http://127.0.0.1\").pathname;\n    } catch {\n      response.writeHead(400).end(\"Invalid request URL.\");\n      return;\n    }\n\n    if (isPathPrefix(pathname, \"/api\") || isPathPrefix(pathname, \"/uploads\")) {\n      proxyHttpRequest(request, response, API_PORT);\n      return;\n    }\n    if (isPathPrefix(pathname, \"/go2rtc\")) {\n      proxyHttpRequest(request, response, 1984, true);\n      return;\n    }\n    if (isPathPrefix(pathname, \"/ws\")) {\n      proxyHttpRequest(request, response, API_PORT);\n      return;\n    }\n    if (request.method !== \"GET\" && request.method !== \"HEAD\") {\n      response.writeHead(405, { Allow: \"GET, HEAD\" }).end();\n      return;\n    }\n\n    let decodedPath;\n    try {\n      decodedPath = decodeURIComponent(pathname);\n    } catch {\n      response.writeHead(400).end(\"Invalid path.\");\n      return;\n    }\n    const relativePath = decodedPath === \"/\" ? \"index.html\" : decodedPath.replace(/^\\/+/, \"\");\n    const candidate = path.resolve(distRoot, relativePath);\n    if (candidate !== distRoot && !candidate.startsWith(distRoot + path.sep)) {\n      response.writeHead(403).end(\"Forbidden.\");\n      return;\n    }\n\n    fs.stat(candidate, (statError, stats) => {\n      const filePath = !statError && stats.isFile() ? candidate : indexPath;\n      fs.stat(filePath, (fileError, fileStats) => {\n        if (fileError || !fileStats.isFile()) {\n          response.writeHead(404).end(\"Not found.\");\n          return;\n        }\n        const extension = path.extname(filePath).toLowerCase();\n        response.writeHead(200, {\n          \"content-type\": mimeTypes[extension] || \"application/octet-stream\",\n          \"content-length\": fileStats.size,\n          \"cache-control\": path.basename(filePath) === \"index.html\"\n            ? \"no-cache\"\n            : \"public, max-age=31536000, immutable\",\n          \"x-content-type-options\": \"nosniff\",\n        });\n        if (request.method === \"HEAD\") {\n          response.end();\n          return;\n        }\n        const stream = fs.createReadStream(filePath);\n        stream.on(\"error\", () => {\n          if (!response.headersSent) response.writeHead(500);\n          response.end();\n        });\n        stream.pipe(response);\n      });\n    });\n  });\n\n  productionUiServer.on(\"upgrade\", (request, socket, head) => {\n    let pathname;\n    try {\n      pathname = new URL(request.url || \"/\", \"http://127.0.0.1\").pathname;\n    } catch {\n      socket.destroy();\n      return;\n    }\n    if (isPathPrefix(pathname, \"/ws\")) {\n      proxyWebSocket(request, socket, head, API_PORT);\n      return;\n    }\n    if (isPathPrefix(pathname, \"/go2rtc\")) {\n      proxyWebSocket(request, socket, head, 1984, true);\n      return;\n    }\n    socket.destroy();\n  });\n\n  await new Promise((resolve, reject) => {\n    productionUiServer.once(\"error\", reject);\n    productionUiServer.listen(0, \"127.0.0.1\", () => {\n      productionUiServer.removeListener(\"error\", reject);\n      const address = productionUiServer.address();\n      if (!address || typeof address === \"string\") {\n        reject(new Error(\"Could not determine local UI server address.\"));\n        return;\n      }\n      productionUiUrl = `http://127.0.0.1:${address.port}`;\n      console.log(\"[AeroGuard] Packaged UI server ready:\", productionUiUrl);\n      resolve();\n    });\n  });\n}\n// AEROGUARD_PACKAGED_UI_SERVER_END\n\n";
  replaceExactly(
    "function createMainWindow() {",
    productionServerFunctions + "function createMainWindow() {",
    "Production UI server insertion point"
  );

  replaceExactly(
    'if (nextOrigin !== new URL(DEV_SERVER_URL).origin) {',
    'const allowedOrigin = productionUiUrl\n' +
      '      ? new URL(productionUiUrl).origin\n' +
      '      : new URL(DEV_SERVER_URL).origin;\n' +
      '    if (nextOrigin !== allowedOrigin) {',
    "Electron navigation origin"
  );

  replaceExactly(
    '  window.loadURL(DEV_SERVER_URL).catch((error) => {',
    '  const uiUrl = app.isPackaged ? productionUiUrl : DEV_SERVER_URL;\n' +
      '  window.loadURL(uiUrl).catch((error) => {',
    "Electron UI entry URL"
  );

  replaceExactly(
    'app.on("before-quit", stopOwnedBackend);',
    'app.on("before-quit", () => {\n' +
      '  if (productionUiServer) {\n' +
      '    productionUiServer.close();\n' +
      '    productionUiServer = null;\n' +
      '  }\n' +
      '  stopOwnedBackend();\n' +
      '});',
    "Owned process shutdown handler"
  );

  replaceExactly(
    '    await ensureBackendReady();\n    createMainWindow();',
    '    await ensureBackendReady();\n' +
      '    if (app.isPackaged) {\n' +
      '      await startProductionUiServer();\n' +
      '    }\n' +
      '    createMainWindow();',
    "Packaged startup sequence"
  );

  // Parse-check the patched main process before replacing the user's source.
  const vm = require("node:vm");
  new vm.Script(source, { filename: "frontend/electron/main.cjs" });
  fs.copyFileSync(mainPath, backupPath);
  fs.writeFileSync(mainPath, source, "utf8");

  console.log("PATCH APPLIED: frontend/electron/main.cjs");
  console.log(`Backup: ${backupPath}`);
  console.log("Development behavior remains Vite + Python unless AEROGUARD_USE_PACKAGED_BACKEND=1 is set.");
  console.log("Packaged behavior: AeroGuardBackend.exe + local UI server + /api, /uploads, /ws, /go2rtc proxy.");
} catch (error) {
  console.error("PATCH NOT APPLIED:", error.message);
  process.exitCode = 1;
}
