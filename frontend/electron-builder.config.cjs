"use strict";

const path = require("node:path");
const rendererOutputDirectory =
  process.env.AEROGUARD_RENDERER_OUTPUT_DIR || "dist-desktop";
const oneClick = process.env.AEROGUARD_NSIS_ONE_CLICK === "true";

module.exports = {
  appId: "com.aeroguard.ai.desktop",
  productName: "AeroGuard AI",
  electronDist: path.resolve(__dirname, "node_modules/electron/dist"),
  directories: {
    output: process.env.AEROGUARD_ELECTRON_OUTPUT_DIR
      ? path.resolve(process.env.AEROGUARD_ELECTRON_OUTPUT_DIR)
      : "release",
  },
  files: [
    {
      from: path.resolve(rendererOutputDirectory),
      to: "dist",
      filter: ["**/*"],
    },
    "electron/**/*",
    "!electron/**/*.bak",
    "!electron/**/*.test.cjs",
    "!electron/dev.cjs",
    "portal-config.json",
    "package.json",
  ],
  asar: true,
  extraResources: [
    {
      from: process.env.AEROGUARD_ELECTRON_BACKEND_RESOURCE_DIR
        ? path.resolve(process.env.AEROGUARD_ELECTRON_BACKEND_RESOURCE_DIR)
        : "installer-resources/AeroGuardBackend",
      to: "AeroGuardBackend",
      filter: ["**/*"],
    },
    {
      from: process.env.AEROGUARD_ELECTRON_POSTGRES_RESOURCE_DIR
        ? path.resolve(process.env.AEROGUARD_ELECTRON_POSTGRES_RESOURCE_DIR)
        : "installer-resources/PostgreSQL",
      to: "PostgreSQL",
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
    oneClick,
    perMachine: false,
    allowToChangeInstallationDirectory: !oneClick,
    createDesktopShortcut: true,
    createStartMenuShortcut: true,
    shortcutName: "AeroGuard AI",
    deleteAppDataOnUninstall: false,
  },
  artifactName: "AeroGuard-AI-${version}-Windows-${arch}-Setup.${ext}",
};
