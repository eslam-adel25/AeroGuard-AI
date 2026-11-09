"use strict";

module.exports = {
  appId: "com.aeroguard.ai.desktop",
  productName: "AeroGuard AI",
  electronDist: require('node:path').resolve(__dirname, 'node_modules/electron/dist'),
  directories: {
    output: "release",
  },
  files: [
    "dist/**/*",
    "electron/**/*",
    "portal-config.json",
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
  artifactName: "AeroGuard-AI-${version}-Windows-${arch}-Setup.${ext}",
};
