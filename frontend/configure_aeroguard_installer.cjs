"use strict";

const fs = require("node:fs");
const path = require("node:path");

const projectRoot = process.cwd();
const packagePath = path.join(projectRoot, "package.json");
const mainPath = path.join(projectRoot, "electron", "main.cjs");
const configPath = path.join(projectRoot, "electron-builder.config.cjs");
const stagingRoot = path.join(projectRoot, "installer-resources");
const backendStagePath = path.join(stagingRoot, "AeroGuardBackend");

function fail(message) {
  console.error(`SETUP NOT APPLIED: ${message}`);
  process.exit(1);
}

if (!fs.existsSync(packagePath) || !fs.existsSync(mainPath)) {
  fail("Run this script from D:\\GP1\\frontend.");
}

const mainSource = fs.readFileSync(mainPath, "utf8");
if (
  !mainSource.includes("AEROGUARD_PACKAGED_RUNTIME_START") ||
  !mainSource.includes("AEROGUARD_PACKAGED_UI_SERVER_START")
) {
  fail("The packaged Electron runtime patch is not present in electron/main.cjs.");
}

const packageJson = JSON.parse(fs.readFileSync(packagePath, "utf8"));
if (packageJson.main !== "electron/main.cjs") {
  fail(`Unexpected Electron entry point: ${packageJson.main || "(missing)"}`);
}

const requiredScripts = {
  "dist:win:dir": "npm run build && electron-builder --config electron-builder.config.cjs --dir --win --x64",
  "dist:win": "npm run build && electron-builder --config electron-builder.config.cjs --win nsis --x64",
};
packageJson.scripts = packageJson.scripts || {};
for (const [name, command] of Object.entries(requiredScripts)) {
  packageJson.scripts[name] = command;
}

const timestamp = new Date().toISOString().replace(/[:.]/g, "-");
const packageBackup = `${packagePath}.before-installer-${timestamp}.bak`;
fs.copyFileSync(packagePath, packageBackup);
fs.mkdirSync(stagingRoot, { recursive: true });
fs.mkdirSync(backendStagePath, { recursive: true });

const ignorePath = path.join(stagingRoot, ".gitignore");
if (!fs.existsSync(ignorePath)) {
  fs.writeFileSync(ignorePath, "AeroGuardBackend/\n", "utf8");
}

const configSource = String.raw`"use strict";

module.exports = {
  appId: "com.aeroguard.ai.desktop",
  productName: "AeroGuard AI",
  directories: {
    output: "release",
  },
  files: [
    "dist/**/*",
    "electron/**/*",
    "package.json",
  ],
  asar: true,
  extraResources: [
    {
      from: "installer-resources/AeroGuardBackend",
      to: "AeroGuardBackend",
      filter: ["**/*"],
    },
  ],
  win: {
    target: [
      {
        target: "nsis",
        arch: ["x64"],
      },
    ],
  },
  nsis: {
    oneClick: false,
    perMachine: false,
    allowToChangeInstallationDirectory: true,
    createDesktopShortcut: true,
    createStartMenuShortcut: true,
    shortcutName: "AeroGuard AI",
    deleteAppDataOnUninstall: false,
  },
  artifactName: "AeroGuard-AI-${"${version}"}-Windows-${"${arch}"}-Setup.${"${ext}"}",
};
`;

if (fs.existsSync(configPath)) {
  fs.copyFileSync(configPath, `${configPath}.before-installer-${timestamp}.bak`);
}
fs.writeFileSync(packagePath, `${JSON.stringify(packageJson, null, 2)}\n`, "utf8");
fs.writeFileSync(configPath, configSource, "utf8");

console.log("INSTALLER CONFIGURATION READY");
console.log(`Package backup: ${packageBackup}`);
console.log(`Builder config: ${configPath}`);
console.log(`Backend staging folder: ${backendStagePath}`);
console.log("Added scripts: npm run dist:win:dir, npm run dist:win");
console.log("Next: stage the PyInstaller folder into installer-resources\\AeroGuardBackend.");
